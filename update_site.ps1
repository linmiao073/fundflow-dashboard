# update_site.ps1 - refresh fund-flow dashboard and publish to GitHub Pages
# steps: collect board flow -> collect sentiment -> build data.js -> commit & push main + gh-pages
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

Log "=== start ==="

Set-Location $WS
& node "scripts\collect_node2.js" 2>&1 | ForEach-Object { Log "flow: $_" }

$rawPath = Join-Path $WS "data\daily_flow_raw.json"
if (-not (Test-Path $rawPath)) { Log "ERROR missing daily_flow_raw.json"; exit 1 }

$flowCount = (& python -c "import json,io;print(json.load(io.open(r'$rawPath',encoding='utf-8')).get('flowCount',0))") 2>$null
Log "flowCount=$flowCount"
if ([int]$flowCount -lt 400) { Log "ERROR incomplete collection ($flowCount/496), skip publish"; exit 2 }

& node "$WS\scripts\collect_sentiment.js" 2>&1 | ForEach-Object { Log "sent: $_" }

# 同花顺题材（真实主线概念 / 玄学 / 跌停板块）+ 东财行业板块映射
& python "$WS\scripts\collect_ths.py" 2>&1 | ForEach-Object { Log "ths: $_" }

# 板块强度与龙头（题材 x 东财涨停池：龙头、梯队、强度指数）
& python "$WS\scripts\build_board_strength.py" 2>&1 | ForEach-Object { Log "strength: $_" }

# 全市涨跌家数（按板块，同花顺行业页）
& python "$WS\scripts\collect_breadth.py" 2>&1 | ForEach-Object { Log "breadth: $_" }

# ETF 份额快照 + 交易所申赎历史 + 净申购聚合（一级市场口径）
& node "$WS\scripts\collect_etf_share.js" 2>&1 | ForEach-Object { Log "share: $_" }
$d0 = (Get-Date).AddDays(-12).ToString("yyyy-MM-dd")
$d1 = (Get-Date).ToString("yyyy-MM-dd")
& python "$WS\scripts\collect_etf_share_hist.py" $d0 $d1 2>&1 | ForEach-Object { Log "shhist: $_" }
& python "$WS\scripts\build_etf_subflow.py" 2>&1 | ForEach-Object { Log "subflow: $_" }

# 板块日线（增量刷新，供底部甄别使用）
& node "$WS\scripts\fetch_board_kline.js" --refresh 2>&1 | ForEach-Object { Log "kline: $_" }

Set-Location $SITE
& python "build_fishpond.py" 2>&1 | ForEach-Object { Log "fish: $_" }
& python "build_bottom.py" 2>&1 | ForEach-Object { Log "bottom: $_" }
& python "export_data.py" 2>&1 | ForEach-Object { Log "export: $_" }

$today = Get-Date -Format "yyyy-MM-dd"
git add -A 2>&1 | Out-Null
git -c core.quotepath=false commit -m "data: $today fund flow update" 2>&1 | ForEach-Object { Log "git: $_" }
git push origin main 2>&1 | ForEach-Object { Log "push main: $_" }
git push -f origin "main:gh-pages" 2>&1 | ForEach-Object { Log "push gh-pages: $_" }

Log "=== done ==="
