@echo off
cd /d %~dp0
where ollama >nul 2>nul || (echo Install Ollama from https://ollama.com/download, then run setup.bat again. & pause & exit /b 1)
for /f "usebackq delims=" %%m in (`python -c "import json;print(json.load(open('config.json'))['model'])"`) do set MODEL=%%m
echo Downloading the model %MODEL% (one time, about 2 GB)...
ollama pull %MODEL%
python -m venv .venv
.venv\Scripts\python -m pip install --upgrade pip -q
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\pip install -r requirements-voice.txt
echo.
echo All set. Start Clyde by double-clicking clyde.bat
pause
