@echo off
rem Rebuilds GGST-Slim.exe from the scripts (needs: python -m pip install --user pyinstaller pycryptodome)
cd /d "%~dp0"
python -m PyInstaller --noconfirm --onefile --console --name GGST-Slim --distpath . --workpath "%TEMP%\ggst-slim-build" --specpath "%TEMP%\ggst-slim-build" --add-data "%~dp0stub\stub.mp4;stub" --hidden-import ggst_pak --hidden-import ggst_slim --hidden-import texlib --exclude-module tkinter wizard.py
pause
