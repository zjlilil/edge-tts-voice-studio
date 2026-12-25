@echo off
setlocal
cd /d "%~dp0"
if not defined PORT set "PORT=8000"

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "import sys" >nul 2>nul
    if not errorlevel 1 (
        set "PY=.venv\Scripts\python.exe"
        goto :check_deps
    )
)

python -c "import sys" >nul 2>nul
if not errorlevel 1 (
    set "PY=python"
    goto :check_deps
)

py -3 -c "import sys" >nul 2>nul
if not errorlevel 1 (
    set "PY=py -3"
    goto :check_deps
)

echo [ERROR] Python not found. Please install Python 3.10+ first.
pause
exit /b 1

:check_deps
%PY% -c "import fastapi, uvicorn, dashscope, edge_tts, dotenv, requests" >nul 2>nul
if not errorlevel 1 goto :run

echo [1/2] Installing dependencies into .venv ...
if not exist ".venv\Scripts\python.exe" (
    %PY% -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment .venv.
        pause
        exit /b 1
    )
)
set "PY=.venv\Scripts\python.exe"
"%PY%" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Failed to install dependencies. Please check your network.
    pause
    exit /b 1
)

:run
echo [2/2] Starting Bailian Voice Studio ...
echo Open in browser: http://127.0.0.1:%PORT%
%PY% -m uvicorn app:app --host 127.0.0.1 --port %PORT%
pause
