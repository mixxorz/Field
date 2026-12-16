@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.txt
if errorlevel 1 goto fail
.venv\Scripts\python.exe field.py %*
if errorlevel 1 goto fail
exit /b 0
:fail
echo Check that Python 3.12 and its launcher are installed and this folder is writable.
pause
exit /b 1
