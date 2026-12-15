@echo off
rem Double-click to open Job Hunt Assistant in your browser.
cd /d "%~dp0"
if not exist ".venv\Scripts\jobhunt.exe" (
  echo Please run setup.bat first.
  pause
  exit /b 1
)
rem Already running (for example in the window setup.bat opened)? Then just open it.
powershell -NoProfile -Command "try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 http://127.0.0.1:8765/api/status | Out-Null; exit 0 } catch { exit 1 }"
if %errorlevel%==0 (
  echo Job Hunt Assistant is already running. Opening it in your browser.
  start "" http://127.0.0.1:8765
  timeout /t 3 >nul
  exit /b 0
)
echo Checking for updates to the app's packages...
".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -e .
echo Opening Job Hunt Assistant in your browser. Keep this window open while you use it.
".venv\Scripts\jobhunt.exe" ui
pause
