@echo off
rem Double-click to chat with Job Hunt Assistant in the terminal.
cd /d "%~dp0"
if not exist ".venv\Scripts\jobhunt.exe" (
  echo Please run setup.bat first.
  pause
  exit /b 1
)
".venv\Scripts\jobhunt.exe" chat
pause
