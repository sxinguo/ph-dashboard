@echo off
setlocal
pushd "%~dp0"
echo Starting PH dashboard server...
call "%~dp0python.cmd" "%~dp0server.py" --open %*
set "RC=%ERRORLEVEL%"
popd
if not "%RC%"=="0" (
  echo.
  echo Server exited with code %RC%.
  pause
)
exit /b %RC%
