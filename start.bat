@echo off
REM ===================================================================
REM  CDCI-ST Simulation Lab - one-click launcher (Windows)
REM  Training simulation only. Nothing here touches real infrastructure.
REM ===================================================================
setlocal
set ANANKOS_HOST=0.0.0.0
set ANANKOS_PORT=47811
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

REM --- create the virtual environment if it is missing ---
if exist ".venv\Scripts\activate.bat" goto haveenv
echo  [setup] Creating virtual environment (first run only)...
%PY% -m venv .venv
if errorlevel 1 goto venvfail

:haveenv
call ".venv\Scripts\activate.bat"

REM --- make sure dependencies are installed and importable ---
python -c "import fastapi, uvicorn, websockets" >nul 2>nul
if not errorlevel 1 goto run
echo  [setup] Installing dependencies (needs internet, about 1 minute)...
python -m pip install --quiet --upgrade pip
python -m pip install --quiet -r requirements.txt
if errorlevel 1 goto pipfail
python -c "import fastapi, uvicorn, websockets" >nul 2>nul
if errorlevel 1 goto pipfail

:run
echo(
echo  Starting the simulation server...
echo  The dashboard will open in your browser at http://127.0.0.1:%ANANKOS_PORT%
echo(
echo  KEEP THIS WINDOW OPEN while you use the lab. Closing it stops the server.
echo(
start "" /b powershell -NoProfile -WindowStyle Hidden -Command "$u='http://127.0.0.1:%ANANKOS_PORT%/'; for($i=0;$i -lt 90;$i++){ try{ $r=Invoke-WebRequest -UseBasicParsing $u -TimeoutSec 2; Start-Process $u; break } catch { Start-Sleep -Milliseconds 500 } }"
python -m simlab
echo(
echo  [server stopped]
pause
goto end

:nopython
echo  [ERROR] Python 3 was not found.
echo(
echo  Install Python 3.10 or newer from https://www.python.org/downloads/
echo  During setup, TICK "Add python.exe to PATH", then run this file again.
echo(
pause
goto end

:venvfail
echo(
echo  [ERROR] Could not create the virtual environment.
pause
goto end

:pipfail
echo(
echo  [ERROR] Dependency install failed. Check your internet connection and
echo          run this file again. If it keeps failing, copy the text above
echo          and send it over.
pause
goto end

:end
endlocal
