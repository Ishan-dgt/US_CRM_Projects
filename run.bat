@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe py -3 -m venv .venv || goto :fail
.venv\Scripts\python.exe -m pip install -q -r requirements.txt || goto :fail
.venv\Scripts\python.exe run.py
goto :eof
:fail
echo Setup failed. See README.md, section "Troubleshooting".
pause
