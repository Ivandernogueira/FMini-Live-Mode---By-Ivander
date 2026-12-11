@echo off
setlocal
set "PYTHONUTF8=1"
cd /d "%~dp0"
py -3.12 -c "import PySide6, rtmidi"
if errorlevel 1 goto falha
py -3.12 -m unittest -v test_protocol test_worker test_panel test_manager07 test_manager072
if errorlevel 1 goto falha
py -3.12 manager.py
if errorlevel 1 goto falha
exit /b 0
:falha
echo Falha. Envie o erro exibido no terminal.
pause
exit /b 1
