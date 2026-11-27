@echo off
setlocal
set "DIR=%~dp0"

if exist "%DIR%.venv\Scripts\python.exe" (
    set "PYTHON_BIN=%DIR%.venv\Scripts\python.exe"
) else (
    set "PYTHON_BIN=python"
)

"%PYTHON_BIN%" "%DIR%teleprompter_hud.py" %*
