@echo off
setlocal
set ROOT=%~dp0..
pushd "%ROOT%" >nul
python -m s7sim %*
set RC=%ERRORLEVEL%
popd >nul
endlocal & exit /b %RC%
