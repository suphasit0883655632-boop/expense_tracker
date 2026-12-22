@echo off
cd /d "%~dp0"
where py >nul 2>&1
if errorlevel 1 (
 echo Install Python 3.12 first from python.org.
 pause
 exit /b 1
)
if not exist ".venv\Scripts\python.exe" py -3.12 -m venv .venv
if errorlevel 1 (
 echo Cannot create venv. Check Python version.
 pause
 exit /b 1
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
 echo Cannot download packages. Connect to Internet during first installation.
 pause
 exit /b 1
)
if not exist ".env" copy ".env.example" ".env" >nul
".venv\Scripts\python.exe" setup_local.py
if errorlevel 1 (
 echo Setup failed.
 pause
 exit /b 1
)
echo Setup complete. Open start_windows.bat.
pause
