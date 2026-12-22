@echo off
rem The model downloader: models.bat plan, models.bat get klein --size Q4_K_M, models.bat status, models.bat verify
if not exist "%~dp0native\venv\Scripts\python.exe" (
  echo Not installed yet: run install.bat first.
  exit /b 1
)
"%~dp0native\venv\Scripts\python.exe" "%~dp0scripts\native.py" models %*
