# Reliable first-time setup for Potato AI Desktop on Windows 10/11.
# Installs only inside this project directory, except for prerequisites the user
# installs themselves (Python and Node.js). Does not download multi-GB model weights.
[CmdletBinding()]
param(
    [switch]$Cpu,
    [switch]$SkipRuntime,
    [switch]$SkipFrontend
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$env:PYTHONPATH = (Join-Path $root 'backend') + ';' + $root

function Step([string]$message) {
    Write-Host ''
    Write-Host "=====================================================" -ForegroundColor DarkGray
    Write-Host " $message" -ForegroundColor Cyan
    Write-Host "=====================================================" -ForegroundColor DarkGray
}
function Assert-LastExit([string]$name) {
    if ($LASTEXITCODE -ne 0) { throw "$name failed with exit code $LASTEXITCODE." }
}
function Invoke-Native([string]$file, [string[]]$nativeArgs, [string]$name) {
    & $file @nativeArgs
    Assert-LastExit $name
}
function Get-PythonLauncher {
    if (Test-Path '.venv\Scripts\python.exe') {
        $candidate = Join-Path $root '.venv\Scripts\python.exe'
        & $candidate -c 'import sys, pip; raise SystemExit(0 if sys.version_info >= (3,11) else 1)' 2>$null
        if ($LASTEXITCODE -eq 0) {
            # Keep pip's version output out of this function's return pipeline.
            $null = & $candidate -m pip --version 2>$null
            if ($LASTEXITCODE -eq 0) { return $candidate }
        }
        Write-Host 'The existing .venv is not usable; recreating only this environment.' -ForegroundColor Yellow
        Remove-Item '.venv' -Recurse -Force
    }
    if (Get-Command py -ErrorAction SilentlyContinue) {
        foreach ($version in @('3.13','3.12','3.11')) {
            & py "-$version" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3,11) else 1)' 2>$null
            if ($LASTEXITCODE -eq 0) {
                Invoke-Native 'py' @("-$version", '-m', 'venv', '.venv') "Python $version virtual environment creation"
                return (Join-Path $root '.venv\Scripts\python.exe')
            }
        }
    }
    if (Get-Command python -ErrorAction SilentlyContinue) {
        & python -c 'import sys; raise SystemExit(0 if sys.version_info >= (3,11) else 1)' 2>$null
        if ($LASTEXITCODE -eq 0) {
            Invoke-Native 'python' @('-m','venv','.venv') 'Python virtual environment creation'
            return (Join-Path $root '.venv\Scripts\python.exe')
        }
    }
    throw 'Python 3.11 or newer is required. Install Python 3.13 from https://www.python.org/downloads/ and try again.'
}

try {
    Step '1/4 - Check Windows build tools'
    if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
        throw 'Node.js 20 or newer is required. Install the LTS version from https://nodejs.org/.'
    }
    $nodeVersion = (node -p 'process.versions.node').Trim()
    $nodeMajor = [int]($nodeVersion.Split('.')[0])
    Write-Host "Node.js $nodeVersion"
    if ($nodeMajor -lt 20) { throw 'Node.js 20 or newer is required.' }
    $npmCommand = Get-Command npm.cmd -ErrorAction SilentlyContinue
    if (-not $npmCommand) { throw 'npm.cmd was not found. Reinstall Node.js with npm included.' }
    $npm = $npmCommand.Source
    Invoke-Native $npm @('--version') 'npm version check'

    Step '2/4 - Prepare Python backend'
    $python = Get-PythonLauncher
    & $python --version
    Assert-LastExit 'Python version check'
    Invoke-Native $python @('-m','ensurepip','--upgrade') 'pip bootstrap'
    Invoke-Native $python @('-m','pip','install','--upgrade','pip','setuptools','wheel') 'pip upgrade'
    Invoke-Native $python @('-m','pip','install','-r','backend\requirements.txt') 'Backend dependency installation'

    # Avoid nested quotes in the python -c argument. Windows PowerShell 5.1 can
    # otherwise strip embedded quotes while preparing native command arguments.
    $importCheck = 'import fastapi, uvicorn, potato_ai; import potato_ai.main; import brain.reasoning.engine'
    & $python -c $importCheck
    $importExitCode = $LASTEXITCODE
    if ($importExitCode -ne 0) {
        throw "Backend import verification failed with exit code $importExitCode."
    }
    Write-Host 'Backend and brain imports OK' -ForegroundColor Green

    Step '3/4 - Build React user interface'
    if (-not $SkipFrontend) {
        Push-Location (Join-Path $root 'frontend')
        try {
            if (-not (Test-Path 'package-lock.json')) { throw 'frontend/package-lock.json is missing.' }
            Invoke-Native $npm @('ci','--no-audit','--no-fund') 'Frontend dependency installation'
            Invoke-Native $npm @('run','build') 'Frontend production build'
        } finally { Pop-Location }
        if (-not (Test-Path 'frontend\dist\index.html')) { throw 'frontend/dist/index.html was not created.' }
    } elseif (-not (Test-Path 'frontend\dist\index.html')) {
        throw 'SkipFrontend was selected, but frontend/dist/index.html does not exist.'
    }

    Step '4/4 - Prepare local llama.cpp inference runtime'
    if (-not $SkipRuntime) {
        New-Item -ItemType Directory -Force 'runtime\llama.cpp' | Out-Null
        $server = Get-ChildItem 'runtime\llama.cpp' -Filter 'llama-server.exe' -File -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $server) {
            $build = 'b12289'
            $baseUrl = "https://github.com/ggml-org/llama.cpp/releases/download/$build"
            $downloadDir = Join-Path $root 'runtime\_download'
            $runtimeDir = Join-Path $root 'runtime\llama.cpp'
            New-Item -ItemType Directory -Force $downloadDir, $runtimeDir | Out-Null
            $hasNvidia = [bool](Get-Command nvidia-smi -ErrorAction SilentlyContinue)
            if ($Cpu -or -not $hasNvidia) {
                $archives = @("llama-$build-bin-win-cpu-x64.zip")
                Write-Host 'Using CPU inference runtime.' -ForegroundColor Yellow
            } else {
                $archives = @("llama-$build-bin-win-cuda-13.5-x64.zip", 'cudart-llama-bin-win-cuda-13.5-x64.zip')
                Write-Host 'NVIDIA GPU detected; using the CUDA 13.5 inference runtime.' -ForegroundColor Green
            }
            foreach ($archive in $archives) {
                $zipPath = Join-Path $downloadDir $archive
                Write-Host "Downloading $archive ..."
                Invoke-WebRequest -Uri "$baseUrl/$archive" -OutFile $zipPath -UseBasicParsing
                if (-not (Test-Path $zipPath) -or (Get-Item $zipPath).Length -lt 1MB) {
                    throw "Runtime download looks incomplete: $archive"
                }
                Expand-Archive -LiteralPath $zipPath -DestinationPath $runtimeDir -Force
                Remove-Item $zipPath -Force
            }
            $server = Get-ChildItem $runtimeDir -Filter 'llama-server.exe' -File -Recurse | Select-Object -First 1
            if (-not $server) { throw 'The llama.cpp archive downloaded, but llama-server.exe was not found.' }
        } else {
            Write-Host "Existing runtime found: $($server.FullName)" -ForegroundColor Green
        }
        & $server.FullName --version
        Assert-LastExit 'llama.cpp runtime verification'
    } else {
        Write-Host 'Runtime download skipped by request.' -ForegroundColor Yellow
    }

    Step 'Setup complete'
    Write-Host 'Python backend, brain source, interface and local inference runtime are ready.' -ForegroundColor Green
    Write-Host 'No API key is required for local inference.' -ForegroundColor Green
    Write-Host 'Download Qwen3.5 4B separately in Settings > Models (~3.01 GB). Adapter 0.2 GGUF weights are not included; see brain/training/DATA_ASSETS_STATUS.md.' -ForegroundColor Yellow
    exit 0
}
catch {
    Write-Host "INSTALLATION ERROR: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}