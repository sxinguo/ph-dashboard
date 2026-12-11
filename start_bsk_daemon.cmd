@echo off
setlocal
set "BSK=%USERPROFILE%\.local\bin\bsk.exe"
if not exist "%BSK%" set "BSK=bsk"
set "BSK_AUTO_START=0"

echo ============================================================
echo  bsk daemon（BrowserSkill）
echo  1. 先打开 Chrome，确认右上角 BrowserSkill 扩展已连接
echo  2. 本窗口保持打开；关闭后 bsk 域名解析不可用
echo ============================================================
echo.

"%BSK%" --version >nul 2>&1
if errorlevel 1 (
  echo [ERROR] 找不到 bsk.exe。请先安装 BrowserSkill，或修改本脚本里的路径。
  pause
  exit /b 1
)

"%BSK%" status --json >nul 2>&1
if errorlevel 1 (
  echo 启动守护进程...
  "%BSK%" daemon start --foreground
) else (
  echo 守护进程已在运行：
  "%BSK%" status --json
  echo.
  echo 可以关闭本窗口；解析任务会复用已运行的守护进程。
  pause
)
