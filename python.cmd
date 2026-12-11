@echo off
rem Resolve a runnable Python 3 interpreter and forward all arguments.
rem The Windows Store "python" alias exists but fails; verify before using it.
setlocal
set "PY=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not exist "%PY%" set "PY=C:\Users\zoesoft\.workbuddy\binaries\python\versions\3.13.12\python.exe"
if not exist "%PY%" set "PY=python"

"%PY%" -c "import sys" >nul 2>&1
if errorlevel 1 (
  echo [ERROR] Python not runnable: "%PY%"
  echo Edit python.cmd and point PY to a Python 3.11+ interpreter.
  exit /b 9009
)

set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
"%PY%" %*
exit /b %ERRORLEVEL%
