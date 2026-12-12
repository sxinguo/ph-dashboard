@echo off
setlocal
pushd "%~dp0"
echo Starting AITDK fetch queue worker...
call "%~dp0python.cmd" "%~dp0traffic_worker.py" %*
set "RC=%ERRORLEVEL%"
popd
if not "%RC%"=="0" (
  echo.
  echo Worker exited with code %RC%.
  pause
)
exit /b %RC%
