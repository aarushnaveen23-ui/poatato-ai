@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title POTATO AI - DEPENDENCY INSTALLER

set "SCRIPT=%~dp0scripts\install_dependencies.ps1"
set "SCRIPT_URL=https://raw.githubusercontent.com/aarushnaveen23-ui/potato-ai/main/PotatoAI-Studio/scripts/install_dependencies.ps1"

echo ======================================================
echo       POTATO AI - INSTALL DEPENDENCIES
echo ======================================================
echo.
echo This installs the local Python backend, the React interface,
echo and the llama.cpp Windows inference runtime.
echo No API key is required.
echo.
echo The multi-gigabyte AI model files are downloaded separately
echo from Settings ^> Models after the application is built.
echo.

if not exist "%SCRIPT%" (
    echo The PowerShell installer is missing. Repairing it from GitHub...
    if not exist "%~dp0scripts" mkdir "%~dp0scripts"
    if errorlevel 1 goto :repair_failed

    set "POTATO_INSTALL_SCRIPT=%SCRIPT%"
    powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing -Uri '%SCRIPT_URL%' -OutFile $env:POTATO_INSTALL_SCRIPT"
    if errorlevel 1 goto :repair_failed
)

if not exist "%SCRIPT%" goto :repair_failed
for %%F in ("%SCRIPT%") do if %%~zF LSS 1000 goto :repair_failed

echo Found installer: "%SCRIPT%"
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT%" %*
set "RESULT=%ERRORLEVEL%"

echo.
if "%RESULT%"=="0" (
  echo ======================================================
  echo          DEPENDENCIES INSTALLED SUCCESSFULLY
  echo ======================================================
  echo Next: double-click BUILD_EXE.bat
) else (
  echo ======================================================
  echo           DEPENDENCY INSTALL FAILED
  echo ======================================================
  echo Read the error above. No success is reported if a step failed.
)
echo.
pause
exit /b %RESULT%

:repair_failed
echo.
echo ERROR: Could not download the installer from GitHub.
echo Check your internet connection and open this URL in a browser:
echo %SCRIPT_URL%
echo.
echo ======================================================
echo           DEPENDENCY INSTALL FAILED
echo ======================================================
pause
exit /b 1
