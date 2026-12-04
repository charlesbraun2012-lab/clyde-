@echo off
setlocal
cd /d "%~dp0"
echo.
echo ==== Clyde setup ====
echo.

rem --- 0. Make sure this is the Clyde folder ---
if not exist "agent.py" (
  echo [X] This folder doesn't have Clyde's files ^(agent.py is missing^).
  echo     Put setup.bat in the folder that has agent.py, clyde.bat and config.json, and run it there.
  echo.
  pause
  exit /b 1
)

rem --- 1. Find a real Python 3.10+ (not the Microsoft Store shortcut) ---
set "PY="
python -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul && set "PY=python"
if not defined PY (
  py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul && set "PY=py -3"
)
if not defined PY (
  echo [X] Python 3.10 or newer isn't installed, or Windows can't find it.
  echo.
  echo     1. Install it from https://www.python.org/downloads/windows/
  echo        Pick "Windows installer ^(64-bit^)" and TICK "Add python.exe to PATH".
  echo     2. Settings ^> Apps ^> App execution aliases: turn OFF both "python.exe" and "python3.exe".
  echo     3. Close this window, open a new one, and run setup.bat again.
  echo.
  pause
  exit /b 1
)
for /f "delims=" %%v in ('%PY% --version') do echo [OK] Found %%v

rem --- 2. Ollama ---
where ollama >nul 2>nul
if errorlevel 1 (
  echo [X] Ollama isn't installed, or Windows can't find it yet.
  echo     Install it from https://ollama.com/download, RESTART the laptop, then run setup.bat again.
  echo.
  pause
  exit /b 1
)
echo [OK] Found Ollama

rem --- 3. Download the AI model named in config.json ---
for /f "usebackq delims=" %%m in (`%PY% -c "import json;print(json.load(open('config.json',encoding='utf-8-sig'))['model'])"`) do set "MODEL=%%m"
if not defined MODEL (
  echo [X] Couldn't read "model" from config.json. Check it for a missing quote or comma.
  pause
  exit /b 1
)
echo.
echo Downloading the AI model %MODEL% ^(one time, a few GB, can take a while^)...
ollama pull %MODEL%
if errorlevel 1 (
  echo [X] The model download failed. Check the internet connection and that Ollama is running
  echo     ^(its icon by the clock^), then run setup.bat again. It picks up where it left off.
  pause
  exit /b 1
)
echo [OK] Model ready

rem --- 4. Python packages ---
echo.
echo Installing Clyde's Python packages...
if not exist ".venv\Scripts\python.exe" %PY% -m venv .venv
if not exist ".venv\Scripts\python.exe" (
  echo [X] Couldn't create the .venv folder. Try moving Clyde to a short path like C:\clyde.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m pip install --upgrade pip -q
".venv\Scripts\python.exe" -m pip install "requests>=2.28" "ddgs>=9.0" "instaloader>=4.13"
if errorlevel 1 (
  echo [X] Installing packages failed. Check the internet connection and run setup.bat again.
  pause
  exit /b 1
)
echo [OK] Packages installed
".venv\Scripts\python.exe" -m pip install "vosk>=0.3.45" "sounddevice>=0.4.6" "pynput>=1.7" -q
if errorlevel 1 (echo [!] Voice packages didn't install. Everything else works; voice mode will be off.) else (echo [OK] Voice packages installed)

echo.
echo ==== All set! Start Clyde by double-clicking clyde.bat ====
echo.
pause
