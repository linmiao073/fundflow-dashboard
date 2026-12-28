#!/usr/bin/env bash
# run_cloud.sh — 云端无人值守链（GitHub Actions / Linux runner）。
# 与本地 update_site.ps1 同一套采集→构建→发布口径；采集失败不阻断，
# 行业资金流拿不到时沿用上一次快照并在页面标降级。
#
# 目录约定（仓库内）：
#   collectors/scripts/  采集器与本地构建器
#   collectors/data/      原始/历史数据（含入库的连续性资产）
#   仓库根目录            站点产物 data.js / data.json / themes3.* 等
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPTS="$ROOT/collectors/scripts"
DATA="$ROOT/collectors/data"
export FLOW_DATA_DIR="$DATA"
export SITE_DIR="$ROOT"
export PYTHONIOENCODING=utf-8
export PYTHONWARNINGS=ignore

PY="${PYTHON:-python3}"
NODE="${NODE:-node}"

log() { echo "[$(date '+%F %T')] $*"; }
run() { log "→ $*"; "$@" || log "WARN step failed (continue): $*"; }

mkdir -p "$DATA"
log "=== cloud start ==="

# ---------- A. 同花顺链（题材 / 涨停池 / 风险 / 概念） ----------
run "$NODE" "$SCRIPTS/fetch_ths_zt.js"
run "$NODE" "$SCRIPTS/fetch_risk.js"
run "$NODE" "$SCRIPTS/fetch_ths_concepts.js"

# 交易日：取最新 zt_ths_*.json 的文件名日期（basename 避免路径里的数字被误匹配）
latest="$(ls -1 "$DATA"/zt_ths_*.json 2>/dev/null | sort | tail -1 || true)"
YMD="$(basename "$latest" 2>/dev/null | grep -oE '[0-9]{8}' || true)"
[ -z "${YMD:-}" ] && YMD="$(date +%Y%m%d)"
log "trade date = $YMD"

# 连板梯队历史回补（已有文件自动跳过，只补缺口）
run "$NODE" "$SCRIPTS/fetch_ths_zt.js" "$YMD" 26

# ---------- B. 备用链（广度 / 指数 / 题材榜 / 情绪；失败不阻断） ----------
run "$PY" "$SCRIPTS/collect_breadth.py"
run "$PY" "$SCRIPTS/emit_em_index.py"
run "$PY" "$SCRIPTS/collect_ths.py"
run "$NODE" "$SCRIPTS/build_pool_local.js" "$YMD"
run "$NODE" "$SCRIPTS/build_sentiment_local.js" "$YMD"

# 行业资金流：flowCount >= 400 才做强度/日K，否则沿用上一次快照
flowOK=false
run "$NODE" "$SCRIPTS/collect_node2.js"
if [ -f "$DATA/daily_flow_raw.json" ]; then
  fc="$("$PY" -c "import json,os;p=os.path.join(os.environ['FLOW_DATA_DIR'],'daily_flow_raw.json');print(json.load(open(p,encoding='utf-8')).get('flowCount',0))" 2>/dev/null || echo 0)"
  log "flowCount=${fc:-0}"
  [ "${fc:-0}" -ge 400 ] && flowOK=true
fi
# 板块强度（题材+涨停池口径，不依赖东财资金）与板块日K（push2his 价格源）各自独立采集；
# flowOK 仅用于标注资金快照是否沿用上次。
run "$PY" "$SCRIPTS/build_board_strength.py"
# 重活一律加时间预算：CI 上没有本地缓存，取数一旦限流会无限重试，
# 拖到 job 被杀会导致整轮不提交（连已经算好的页面也发不出去）。
run timeout 720 "$NODE" "$SCRIPTS/fetch_board_kline.js" --refresh
if ! $flowOK; then
  log "WARN 行业资金流不可用，本轮沿用上次资金快照"
fi

# ETF 申赎（交易所口径）
run "$NODE" "$SCRIPTS/collect_etf_share.js"
d0="$(date -d '-12 days' +%F)"
d1="$(date +%F)"
run "$PY" "$SCRIPTS/collect_etf_share_hist.py" "$d0" "$d1"
run "$PY" "$SCRIPTS/build_etf_subflow.py"

# ---------- C. 站点构建 ----------
cd "$ROOT"
run "$PY" build_themes3.py
run "$PY" build_ladder.py
run "$PY" build_fishpond.py
run "$PY" build_bottom.py
run "$PY" export_data.py
run timeout 420 "$PY" build_gene.py   # 涨停基因：复盘候选二次筛（依赖 data.json / ladder.json / fishpond.json）
run timeout 240 "$PY" pick_system.py  # 接力选股：先择时后选股（依赖涨停池 + kline_cache）

log "=== cloud done (flowOK=$flowOK, date=$YMD) ==="
