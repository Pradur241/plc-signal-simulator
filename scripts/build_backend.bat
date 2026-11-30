@echo off
setlocal
cd /d "%~dp0.."
python -m pip install --disable-pip-version-check -r requirements.txt pyinstaller || goto :fail
python scripts\build_backend.py %* || goto :fail
echo [build] backend ready: dist\signal-forge-backend\
echo [build] next: cd electron ^&^& npm install ^&^& npm run dist
exit /b 0
:fail
echo [build] FAILED
exit /b 1
