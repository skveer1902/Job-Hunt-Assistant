@echo off
rem Double-click to open Job Hunt Assistant in your browser.
cd /d "%~dp0"
if not exist ".venv\Scripts\jobhunt.exe" (
  echo Please run setup.bat first.
  pause
  exit /b 1
)
rem Close a copy that is already running, so updates can be installed and loaded.
tasklist /FI "IMAGENAME eq jobhunt.exe" 2>nul | find /I "jobhunt.exe" >nul
if %errorlevel%==0 (
  echo Restarting Job Hunt Assistant...
  taskkill /IM jobhunt.exe /T /F >nul 2>&1
  timeout /t 2 >nul
)
echo Checking for updates to the app's packages...
".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -e .
echo Opening Job Hunt Assistant in your browser. Keep this window open while you use it.
".venv\Scripts\jobhunt.exe" ui
pause
