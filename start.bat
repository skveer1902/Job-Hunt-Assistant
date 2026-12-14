@echo off
rem Double-click to open Job Hunt Assistant in your browser.
cd /d "%~dp0"
if not exist ".venv\Scripts\jobhunt.exe" (
  echo Please run setup.bat first.
  pause
  exit /b 1
)
echo Checking for updates to the app's packages...
".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -e .
echo Opening Job Hunt Assistant in your browser. Keep this window open while you use it.
".venv\Scripts\jobhunt.exe" ui
pause
