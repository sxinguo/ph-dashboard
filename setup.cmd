@echo off
setlocal
pushd "%~dp0"

echo ============================================================
echo  PH Dashboard 首次配置
echo ============================================================

if not exist ".env" (
  copy ".env.example" ".env" >nul
  echo [提示] 已创建 .env，请用编辑器填入 PRODUCTHUNT_TOKEN。
) else (
  echo [ok] .env 已存在
)

if not exist "config.json" (
  copy "config.example.json" "config.json" >nul
  echo [ok] 已创建 config.json
) else (
  echo [ok] config.json 已存在
)

echo.
echo 初始化数据库并导入历史 JSON...
call "%~dp0python.cmd" "%~dp0db.py" --init --import-history --stats
if errorlevel 1 (
  echo [ERROR] 数据库初始化失败
  pause
  exit /b 1
)

echo.
echo 生成 data.js...
call "%~dp0python.cmd" "%~dp0build_data.py"
if errorlevel 1 (
  echo [ERROR] data.js 生成失败
  pause
  exit /b 1
)

echo.
echo ============================================================
echo 下一步：
echo  1. 编辑 .env，填入 PRODUCTHUNT_TOKEN
echo  2. 打开 Chrome，确认 BrowserSkill 扩展已连接
echo  3. 另开一个终端运行 start_bsk_daemon.cmd（保持窗口）
echo  4. 运行 start_server.cmd，打开 http://127.0.0.1:8787
echo  5. 需要每日定时：右键 install_task.ps1 - 使用 PowerShell 运行
echo ============================================================
pause
popd
