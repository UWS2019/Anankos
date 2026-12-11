@echo off
REM ===================================================================
REM  CDCI-ST Simulation Lab - one-click launcher (Windows)
REM  Training simulation only. Nothing here touches real infrastructure.
REM  No dependencies, no setup - runs on the Python standard library.
REM ===================================================================
setlocal
set ANANKOS_PORT=47811
set ANANKOS_OPEN=1
REM --- OPTIONAL: cloud AI scenario parsing (the strong offline engine is the
REM     default and needs none of this). To enable richer free-form parsing,
REM     remove "REM " below and paste your Anthropic API key:
REM set ANANKOS_API_KEY=sk-ant-...
cd /d "%~dp0"

echo(
echo  ============================================
echo   CDCI-ST SIMULATION LAB   (training simulation only)
echo  ============================================
echo(

REM --- find a Python 3 interpreter ---
set "PY="
where py >nul 2>nul && set "PY=py"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY goto nopython

echo  Starting the simulation server...
echo  Your browser will open at http://127.0.0.1:%ANANKOS_PORT%
echo(
echo  KEEP THIS WINDOW OPEN while you use the lab. Closing it stops the server.
echo(

%PY% -m simlab

echo(
echo  [server stopped]
pause
goto end

:nopython
echo  [ERROR] Python 3 was not found.
echo(
echo  Install Python 3.8 or newer from https://www.python.org/downloads/
echo  During setup, TICK "Add python.exe to PATH", then run this file again.
echo(
pause
goto end

:end
endlocal
