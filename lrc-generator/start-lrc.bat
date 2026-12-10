@echo off
setlocal EnableExtensions DisableDelayedExpansion
title LRC Generator
cd /d "%~dp0"
set "LRC_APP_PATH=%~dp0app.py"
set "LRC_URL=http://127.0.0.1:8501/"
set "LRC_HEADLESS=false"
if /i "%~1"=="--no-browser" set "LRC_HEADLESS=true"
set "PYTHONUTF8=1"

rem Reuse only the LRC app on this port; never stop an unrelated process.
powershell.exe -NoProfile -Command "$ErrorActionPreference = 'Stop'; try { $listener = @(Get-NetTCPConnection -State Listen -LocalPort 8501 -ErrorAction SilentlyContinue)[0]; if ($null -eq $listener) { exit 0 }; $owner = Get-CimInstance Win32_Process -Filter ('ProcessId = ' + $listener.OwningProcess); $expected = [IO.Path]::GetFullPath($env:LRC_APP_PATH); if ($owner.Name -eq 'python.exe' -and $owner.CommandLine -and $owner.CommandLine.IndexOf($expected, [StringComparison]::OrdinalIgnoreCase) -ge 0) { $health = Invoke-WebRequest -Uri ($env:LRC_URL + '_stcore/health') -UseBasicParsing -TimeoutSec 5; if ($health.StatusCode -eq 200) { exit 10 } }; Write-Host 'Port 8501 is in use by another app, or this app is still starting.'; exit 20 } catch { Write-Host $_.Exception.Message; exit 20 }"
set "LRC_PORT_STATUS=%ERRORLEVEL%"
if "%LRC_PORT_STATUS%"=="10" goto already_running
if not "%LRC_PORT_STATUS%"=="0" goto port_error

rem Prefer a local venv; the existing development venv is a fallback on this PC.
if not defined LRC_PYTHON if exist "%~dp0.venv\Scripts\python.exe" set "LRC_PYTHON=%~dp0.venv\Scripts\python.exe"
if not defined LRC_PYTHON if exist "%~dp0..\..\lrc-python-url-lrc-1-python\work\.venv\Scripts\python.exe" set "LRC_PYTHON=%~dp0..\..\lrc-python-url-lrc-1-python\work\.venv\Scripts\python.exe"
if not defined LRC_PYTHON goto missing_python
if not exist "%LRC_PYTHON%" goto missing_python
"%LRC_PYTHON%" -c "import streamlit" >nul 2>&1
if errorlevel 1 goto missing_streamlit

if not defined WHISPERX_PYTHON if exist "%~dp0.venv-whisperx\Scripts\python.exe" set "WHISPERX_PYTHON=%~dp0.venv-whisperx\Scripts\python.exe"
if not defined WHISPERX_PYTHON if exist "%~dp0..\..\lrc-python-url-lrc-1-python\work\.venv-whisperx\Scripts\python.exe" set "WHISPERX_PYTHON=%~dp0..\..\lrc-python-url-lrc-1-python\work\.venv-whisperx\Scripts\python.exe"

echo Starting LRC Generator: %LRC_URL%
echo Keep this window open. Press Ctrl+C here to stop the server.
"%LRC_PYTHON%" -m streamlit run "%LRC_APP_PATH%" --server.address 127.0.0.1 --server.port 8501 --server.headless %LRC_HEADLESS% --browser.gatherUsageStats false
set "LRC_EXIT_CODE=%ERRORLEVEL%"
if not "%LRC_EXIT_CODE%"=="0" (
    echo.
    echo LRC Generator exited with error %LRC_EXIT_CODE%. See the message above.
    if /i not "%~1"=="--no-browser" pause
)
exit /b %LRC_EXIT_CODE%

:already_running
echo LRC Generator is already running: %LRC_URL%
if /i not "%~1"=="--no-browser" start "" "%LRC_URL%"
exit /b 0

:port_error
echo Please use the existing server, or check which app uses port 8501.
if /i not "%~1"=="--no-browser" pause
exit /b 1

:missing_python
echo Python virtual environment not found.
echo Follow the Windows installation steps in README.md to create .venv here.
echo You can also set LRC_PYTHON to an existing venv's python.exe path.
if /i not "%~1"=="--no-browser" pause
exit /b 1

:missing_streamlit
echo Streamlit is not installed in the selected Python environment.
echo Install requirements.txt using that environment. See README.md.
if /i not "%~1"=="--no-browser" pause
exit /b 1
