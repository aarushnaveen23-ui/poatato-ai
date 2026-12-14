@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title POTATO AI STUDIO - IMPORT SOURCE TO GITHUB

set "REPO_DIR=%CD%"
set "ZIP_FILE=%REPO_DIR%\PotatoAI-Studio-Source.zip"
set "TARGET_DIR=%REPO_DIR%\PotatoAI-Studio"

echo ==========================================
echo     POTATO AI STUDIO - GITHUB IMPORT
echo ==========================================
echo.

if not exist "%REPO_DIR%\.git" (
  echo ERROR: This is not a local Git clone.
  echo Clone https://github.com/aarushnaveen23-ui/poatato-ai first.
  pause
  exit /b 1
)

if not exist "%ZIP_FILE%" (
  echo ERROR: Source ZIP not found.
  echo Download PotatoAI-Studio-Source.zip from ChatGPT
  echo and place it in this repository folder.
  pause
  exit /b 1
)

where git >nul 2>nul
if errorlevel 1 (
  echo ERROR: Git for Windows was not found.
  pause
  exit /b 1
)

echo Extracting source files...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference='Stop'; $tmp=Join-Path $env:TEMP ('potato-studio-'+[guid]::NewGuid().ToString('N')); New-Item -ItemType Directory -Path $tmp | Out-Null; try { Expand-Archive -LiteralPath '%ZIP_FILE%' -DestinationPath $tmp -Force; $src=Join-Path $tmp 'PotatoAI-Studio'; if (-not (Test-Path (Join-Path $src 'README.md'))) { throw 'The ZIP does not contain PotatoAI-Studio/README.md.' }; & robocopy $src '%TARGET_DIR%' /E /NFL /NDL /NJH /NJS /NP; if ($LASTEXITCODE -ge 8) { throw 'Copy failed.' } } finally { Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue }"
if errorlevel 1 goto FAILED

if not exist "%TARGET_DIR%\INSTALL_DEPENDENCIES.bat" goto FAILED
if not exist "%TARGET_DIR%\BUILD_EXE.bat" goto FAILED

echo.
echo Staging PotatoAI-Studio source...
git add -- PotatoAI-Studio
if errorlevel 1 goto FAILED

git diff --cached --quiet
if not errorlevel 1 (
  echo The source is already committed.
  pause
  exit /b 0
)

git commit -m "Add complete Potato AI Studio source"
if errorlevel 1 goto FAILED

echo.
echo Pushing files to GitHub...
git push origin main
if errorlevel 1 (
  echo Push failed. Check GitHub sign-in, then run this BAT again.
  pause
  exit /b 1
)

echo.
echo ==========================================
echo POTATO AI STUDIO SOURCE PUSHED SUCCESSFULLY
echo ==========================================
echo Repository folder: PotatoAI-Studio
echo Setup: PotatoAI-Studio\INSTALL_DEPENDENCIES.bat
echo EXE builder: PotatoAI-Studio\BUILD_EXE.bat
pause
exit /b 0

:FAILED
echo.
echo IMPORT FAILED. Read the error above.
echo Your original source ZIP has not been deleted.
pause
exit /b 1
