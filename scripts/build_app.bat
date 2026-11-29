@echo off
setlocal
cd /d "%~dp0..\electron"
call npm install || goto :fail
call npm run dist || goto :fail
echo [build] installers ready: dist-electron\
exit /b 0
:fail
echo [build] FAILED
exit /b 1
