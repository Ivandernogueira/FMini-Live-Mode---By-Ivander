@echo off
setlocal
set "PYTHONUTF8=1"
cd /d "%~dp0"
py -3.12 -m unittest -v test_protocol test_worker test_panel test_manager07 test_manager072
if errorlevel 1 goto falha
py -3.12 -m PyInstaller --noconfirm --clean --onefile --windowed --icon "assets\LiveMode.ico" --add-data "assets;assets" --name FMini-LiveMode-Editor-1.0 --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtWebEngineWidgets --exclude-module PySide6.QtPdf --exclude-module PySide6.QtPdfWidgets manager.py
if errorlevel 1 goto falha
if not exist "dist\FMini-LiveMode-Editor-1.0.exe" goto falha
echo EXE gerado na pasta dist.
pause
exit /b 0
:falha
echo Falha. Envie o erro exibido no terminal.
pause
exit /b 1
