@echo off
rem Daily pipeline: Product Hunt fetch -> bsk resolve -> RDAP -> data.js
setlocal
pushd "%~dp0"

set "LOGDIR=%~dp0logs"
if not exist "%LOGDIR%" mkdir "%LOGDIR%"
for /f %%i in ('powershell -NoProfile -Command Get-Date -Format yyyy-MM-dd') do set "TODAY=%%i"
set "LOG=%LOGDIR%\run_%TODAY%.log"

echo ===== %DATE% %TIME% start ===== >> "%LOG%"
call "%~dp0python.cmd" "%~dp0pipeline.py" daily --trigger task --log-path "%LOG%" >> "%LOG%" 2>&1
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo [ERROR] pipeline exit %RC% >> "%LOG%"
) else (
  echo ===== done ok ===== >> "%LOG%"
)

rem keep the last 30 days of logs
forfiles /p "%LOGDIR%" /m run_*.log /d -30 /c "cmd /c del @path" >nul 2>&1
popd
exit /b %RC%
