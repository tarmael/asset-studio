@echo off
rem Install Asset Studio without a container. Double-click it, or: install.bat --gpu nvidia --audio
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install-windows.ps1" %*
set RC=%ERRORLEVEL%
if not defined CI pause
exit /b %RC%
