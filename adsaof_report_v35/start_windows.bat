@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo Run setup_windows.bat first.
 pause
 exit /b 1
)
echo Open http://127.0.0.1:8080
rem Browser will be opened by run.py after a short delay.
".venv\Scripts\python.exe" run.py
pause
