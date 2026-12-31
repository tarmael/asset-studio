@echo off
rem Start Asset Studio without a container. Options: --lan  --port N  --no-browser  --shortcut  --reset-password NAME
if not exist "%~dp0native\venv\Scripts\python.exe" (
  echo Not installed yet: run install.bat first.
  if not defined CI pause
  exit /b 1
)
"%~dp0native\venv\Scripts\python.exe" "%~dp0scripts\native.py" start %*
if errorlevel 1 if not defined CI pause
