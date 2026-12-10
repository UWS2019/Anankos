@echo off
REM ===================================================================
REM  CDCI-ST Simulation Lab - one-click launcher (Windows)
REM  Training simulation only. Nothing here touches real infrastructure.
REM  Starts the internal simulation server, waits until it is actually
REM  answering, THEN opens your browser.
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
if not defined PY ( where python >nul 2>nul && set "PY=python" )
if not defined PY (
    echo  [ERROR] Python 3 was not found.
    echo(
    echo  Install Python 3.10 or newer from https://www.python.org/downloads/
    echo  During setup, TICK the box "Add python.exe to PATH", then
    echo  double-click this file again.
    echo(
    pause
    exit /b 1
)

REM --- create the virtual environment if it is missing ---
if not exist ".venv\Scripts\activate.bat" (
    echo  [setup] Creating virtual environment ^(first run only^)...
    %PY% -m venv .venv
    if errorlevel 1 (
        echo  [ERROR] Could not create the virtual environment.
        pause
        exit /b 1
    )
)

call ".venv\Scripts\activate.bat"

REM --- make sure the dependencies are actually installed and importable ---
REM  (also recovers from a previous run where the install failed partway)
python -c "import fastapi, uvicorn, websockets" >nul 2>nul
if errorlevel 1 (
    echo  [setup] Installing dependencies ^(needs internet, ~1 minute^)...
    python -m pip install --quiet --upgrade pip
    python -m pip install --quiet -r requirements.txt
    if errorlevel 1 (
        echo(
        echo  [ERROR] Dependency install failed.
        echo          Check your internet connection and run this file again.
        echo          If it keeps failing, copy the red text above and send it over.
        echo(
        pause
        exit /b 1
    )
    python -c "import fastapi, uvicorn, websockets" >nul 2>nul
    if errorlevel 1 (
        echo  [ERROR] Dependencies installed but still will not import.
        pause
        exit /b 1
    )
)

echo(
echo  Starting the simulation server...
echo  Dashboard will open automatically at:  http://127.0.0.1:%ANANKOS_PORT%
echo(
echo  KEEP THIS WINDOW OPEN while you use the lab.
echo  Closing this window stops the server.
echo(

REM --- wait (in the background) for the server to answer, then open the browser ---
start /b "" powershell -NoProfile -WindowStyle Hidden -Command "$u='http://127.0.0.1:%ANANKOS_PORT%/'; for($i=0;$i -lt 90;$i++){ try{ $r=Invoke-WebRequest -UseBasicParsing $u -TimeoutSec 2; Start-Process $u; break } catch { Start-Sleep -Milliseconds 500 } }"

REM --- run the server in THIS window (foreground) ---
python -m simlab

echo(
echo  [server stopped]
pause
endlocal
