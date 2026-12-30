# update_site.ps1
# 收盘后更新看板并发布到 GitHub Pages（无人值守版）。
#
# 分两条独立的链，互不阻塞：
#   A. 同花顺链  —— 涨停池 / 涨停原因 / 概念板块指数 / 题材引擎 v3（题材与赚钱效应用这条）
#   B. 东财链    —— 行业板块资金流 / 情绪 / 涨跌家数 / 板块日线（东财限流时会被跳过）
# 只要 A 成功，题材数据就是当日的；B 失败时保留上一次的行业资金数据，站点照常发布。
#
# 无人值守注意：
# - node / python / pwsh 位于飞书沙箱运行时 bases 目录（哈希名可能随版本变），
#   脚本启动时自动探测最新 base 并把其 node/python/pwsh 目录加进 PATH，不依赖系统 PATH。
# - 交易日以同花顺涨停池文件 zt_ths_<YYYYMMDD>.json 的实际日期为准（节假日不会造新文件）。
$ErrorActionPreference = "Continue"
$env:PYTHONIOENCODING = "utf-8"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}
$OutputEncoding = [System.Text.Encoding]::UTF8

$WS   = "C:\Users\game-netease\AppData\Roaming\LobsterAI\openclaw\state\workspace-stockexpert"
$SITE = "C:\Users\game-netease\lobsterai\project\fundflow"
$LOG  = Join-Path $SITE "update.log"

function Log($msg) {
  $line = "[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $msg
  Write-Output $line
  Add-Content -Path $LOG -Value $line -Encoding UTF8
}

# ---- 自动探测沙箱工具链（node / python / pwsh） ----
$baseRoot = Join-Path $env:APPDATA "LarkShell\sandbox_runtime\bases"
$foundBase = $null
if (Test-Path $baseRoot) {
  $foundBase = Get-ChildItem $baseRoot -Directory |
    Where-Object { Test-Path (Join-Path $_.FullName "node\node.exe") } |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
}
if ($foundBase) {
  foreach ($sub in @("node", "python", "pwsh")) {
    $bin = Join-Path $foundBase.FullName $sub
    if (Test-Path $bin) { $env:PATH = "$bin;$env:PATH" }
  }
  Log "sandbox base = $($foundBase.Name)"
} else {
  Log "WARN 未找到沙箱 base，node/python 将走系统 PATH（可能失败）"
}

Log "=== start ==="

# ---------------- A. 同花顺链（题材，必须成功） ----------------
Set-Location $WS
& node "scripts\fetch_ths_zt.js" 2>&1 | ForEach-Object { Log "zt: $_" }
& node "scripts\fetch_risk.js" 2>&1 | ForEach-Object { Log "risk: $_" }
& node "scripts\fetch_ths_concepts.js" 2>&1 | ForEach-Object { Log "concept: $_" }

# 以最新涨停池文件日期作为交易日（缺省回退今天）
$ztFile = Get-ChildItem (Join-Path $WS "data") -Filter "zt_ths_*.json" -ErrorAction SilentlyContinue |
  Sort-Object Name -Descending | Select-Object -First 1
if ($ztFile -and $ztFile.Name -match "zt_ths_(\d{8})") {
  $YMD = $Matches[1]
} else {
  $YMD = Get-Date -Format "yyyyMMdd"
}
Log "trade date = $YMD"

# 连板梯队历史回补：已有文件的日期会跳过，只补缺口（近 26 个交易日＝页面上 23 日矩阵的原料）
& node "scripts\fetch_ths_zt.js" $YMD 26 2>&1 | ForEach-Object { Log "zt-hist: $_" }

# ---------------- B. 备用链（东财 push2 直连被封，改用同花顺/本地口径；失败不阻塞） ----------------
# 1) 涨跌家数（同花顺行业页 HTML，可达）
& python "$WS\scripts\collect_breadth.py" 2>&1 | ForEach-Object { Log "breadth: $_" }
# 1b) 宽基/大小盘指数兜底（东财延时行情；Wind 连接器无法在计划任务里调用）
& python "$WS\scripts\emit_em_index.py" 2>&1 | ForEach-Object { Log "index(em): $_" }
# 2) 题材榜（同花顺 block_top，免 token）+ 池文件转换 + 本地情绪重建
& python "$WS\scripts\collect_ths.py" 2>&1 | ForEach-Object { Log "ths: $_" }
& node "$WS\scripts\build_pool_local.js" $YMD 2>&1 | ForEach-Object { Log "pool: $_" }
& node "$WS\scripts\build_sentiment_local.js" $YMD 2>&1 | ForEach-Object { Log "sent(local): $_" }

# 3) 东财行业资金快照（主机被限流，失败保留上一次数据，不阻塞）
$flowOK = $false
& node "scripts\collect_node2.js" 2>&1 | ForEach-Object { Log "flow: $_" }
$rawPath = Join-Path $WS "data\daily_flow_raw.json"
if (Test-Path $rawPath) {
  $flowCount = (& python -c "import json,io;print(json.load(io.open(r'$rawPath',encoding='utf-8')).get('flowCount',0))") 2>$null
  Log "flowCount=$flowCount"
  if ([int]$flowCount -ge 400) { $flowOK = $true }
}

if ($flowOK) {
  & python "$WS\scripts\build_board_strength.py" 2>&1 | ForEach-Object { Log "strength: $_" }
  & node "$WS\scripts\fetch_board_kline.js" --refresh 2>&1 | ForEach-Object { Log "kline: $_" }
} else {
  Log "WARN 东财行业资金流不可用（限流/接口变更），本轮跳过，行业资金沿用上一次数据"
}

# ETF 申赎（交易所口径，与东财无关）
& node "$WS\scripts\collect_etf_share.js" 2>&1 | ForEach-Object { Log "share: $_" }
$d0 = (Get-Date).AddDays(-12).ToString("yyyy-MM-dd")
$d1 = (Get-Date).ToString("yyyy-MM-dd")
& python "$WS\scripts\collect_etf_share_hist.py" $d0 $d1 2>&1 | ForEach-Object { Log "shhist: $_" }
& python "$WS\scripts\build_etf_subflow.py" 2>&1 | ForEach-Object { Log "subflow: $_" }

# ---------------- C. 站点构建 ----------------
Set-Location $SITE
& python "build_themes3.py" 2>&1 | ForEach-Object { Log "themes3: $_" }
& python "build_ladder.py" 2>&1 | ForEach-Object { Log "ladder: $_" }
& python "build_fishpond.py" 2>&1 | ForEach-Object { Log "fish: $_" }
& python "build_bottom.py" 2>&1 | ForEach-Object { Log "bottom: $_" }
& python "export_data.py" 2>&1 | ForEach-Object { Log "export: $_" }
& python "build_gene.py" 2>&1 | ForEach-Object { Log "gene: $_" }
& python "pick_system.py" 2>&1 | ForEach-Object { Log "pick: $_" }

# ---------------- D. 发布（显式 -C 站点目录，不依赖当前工作目录） ----------------
$today = Get-Date -Format "yyyy-MM-dd"
git -C $SITE add -A 2>&1 | Out-Null
$commitOut = git -C $SITE -c core.quotepath=false commit -m "data: $today fund flow update" 2>&1
if ("$commitOut" -match "nothing to commit") { Log "git: no change to commit" } else { "$commitOut" | ForEach-Object { Log "git: $_" } }
$pushOut = git -C $SITE push origin main 2>&1
"$pushOut" | ForEach-Object { Log "push main: $_" }
if ("$pushOut" -match "rejected|fetch first") {
  # 云端 CI 可能已抢先提交：以本地为准 rebase 后重推一次
  Log "push main: retry after pull --rebase -X ours"
  git -C $SITE pull --rebase -X ours origin main 2>&1 | ForEach-Object { Log "pull: $_" }
  git -C $SITE push origin main 2>&1 | ForEach-Object { Log "push main retry: $_" }
}
git -C $SITE push -f origin "main:gh-pages" 2>&1 | ForEach-Object { Log "push gh-pages: $_" }

Log "=== done (flowOK=$flowOK, date=$YMD) ==="
