# refresh_risk.ps1
# 晚间二次刷新：16:00 例行管线跑在盘前/收盘初，抓不到 18:00 之后发的 ST/处罚/退市公告。
# 盘后（建议 20:30 后）手动或再挂一个定时任务跑本脚本：只重扫当日涨停池风险，重建页面并发布。
# 不重采涨停池/板块行情，失败不影响既有题材数据。
$ErrorActionPreference = "Continue"
$env:PYTHONIOENCODING = "utf-8"

$WS   = "C:\Users\game-netease\AppData\Roaming\LobsterAI\openclaw\state\workspace-stockexpert"
$SITE = "C:\Users\game-netease\lobsterai\project\fundflow"
$LOG  = Join-Path $SITE "update.log"

function Log($msg) {
  $line = "[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $msg
  Write-Output $line
  Add-Content -Path $LOG -Value $line -Encoding UTF8
}

Log "=== risk refresh start ==="

Set-Location $WS
& node "scripts\fetch_risk.js" 2>&1 | ForEach-Object { Log "risk: $_" }

Set-Location $SITE
& python "build_themes3.py" 2>&1 | ForEach-Object { Log "themes3: $_" }
& python "build_fishpond.py" 2>&1 | ForEach-Object { Log "fish: $_" }
& python "build_bottom.py" 2>&1 | ForEach-Object { Log "bottom: $_" }
& python "export_data.py" 2>&1 | ForEach-Object { Log "export: $_" }

$today = Get-Date -Format "yyyy-MM-dd"
git add -A 2>&1 | Out-Null
git -c core.quotepath=false commit -m "data: $today evening risk refresh" 2>&1 | ForEach-Object { Log "git: $_" }
git push origin main 2>&1 | ForEach-Object { Log "push main: $_" }
git push -f origin "main:gh-pages" 2>&1 | ForEach-Object { Log "push gh-pages: $_" }

Log "=== risk refresh done ==="
