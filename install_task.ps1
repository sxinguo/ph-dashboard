# Register the daily Windows scheduled task.
# Re-run this file any time to re-install/update the task.
# The task runs only when this user is logged on (bsk needs the browser profile).

$ErrorActionPreference = 'Stop'
$taskName = 'PH Dashboard Daily Update'
$cmd = Join-Path $PSScriptRoot 'run_daily.cmd'

if (-not (Test-Path -LiteralPath $cmd)) {
    Write-Error "run_daily.cmd not found: $cmd"
    exit 1
}

# Direct /Create avoids task.xml's UTF-16 encoding pitfalls.
$tr = '"' + $cmd + '"'
& schtasks.exe /Create /TN $taskName /TR $tr /SC DAILY /ST 08:05 /F
if ($LASTEXITCODE -ne 0) {
    Write-Error "schtasks failed with exit code $LASTEXITCODE"
    exit $LASTEXITCODE
}

Write-Host ""
Write-Host "Registered task: $taskName (daily 08:05, interactive logon)"
Write-Host "Command: $cmd"
Write-Host ""
schtasks.exe /Query /TN $taskName /V /FO LIST
Write-Host ""
Write-Host "提醒：每日默认只抓产品，不需要 bsk；需要批量/自动解析时再运行 start_bsk_daemon.cmd。"
