@echo off
setlocal
cd /d "%~dp0\.."

python -m pip install --upgrade pip
python -m pip install -r requirements.txt pyinstaller
python -m PyInstaller --noconfirm --noconsole --onefile --paths . --collect-all vosk --name TeleprompterLegenda teleprompter_hud.py

echo.
echo Executavel gerado em: dist\TeleprompterLegenda.exe
