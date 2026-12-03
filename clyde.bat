@echo off
cd /d %~dp0
.venv\Scripts\python agent.py %*
if "%~1"=="" pause
