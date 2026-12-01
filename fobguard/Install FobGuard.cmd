@echo off
rem Anankos FobGuard installer for Windows. Double-click to install (asks for administrator rights).
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0deploy\windows\install.ps1" %*
