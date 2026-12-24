# -*- coding: utf-8 -*-
"""把资金流数据导出为前端可直接加载的 data.js（window.DATA）

v2（2026-12-11）改动：
- 题材/主线换成 theme_logic.py 的新口径（重叠合并、区域筐剥离、行业族纯度、资金印证）
- 情绪评分改为六因子透明加权，信号强弱按阈值标注
- 新增一级行业资金榜（level1 / flowMain），把「资金主线」和「情绪主线」分开
"""
import json, os, datetime, sys, re, glob

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import theme_logic

DATA_DIR = os.environ.get("FLOW_DATA_DIR") or r"C:\Users\game-netease\AppData\Roaming\LobsterAI\openclaw\state\workspace-stockexpert\data"
OUT_DIR = os.environ.get("SITE_DIR") or os.path.dirname(os.path.abspath(__file__))

BLACK = {"电子","通信","计算机","医药生物","食品饮料","电力设备","机械设备","汽车","房地产","银行",
         "非银金融","国防军工","基础化工","有色金属","钢铁","煤炭","石油石化","公用事业","建筑材料",
         "家用电器","商贸零售","交通运输","传媒","纺织服饰","农林牧渔","环保","社会服务","建筑装饰",
         "美容护理","轻工制造","综合","电力"}

def load(name):
    p = os.path.join(DATA_DIR, name)
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)

flow = load("flow_history.json") or {}
raw = load("daily_flow_raw.json") or {}
etf_daily = load("etf_daily.json") or {}
etf_hist = load("etf_history.json") or {}
watch = load("mainline_watch.json") or {}
wind = load("wind_sector.json") or {}
wind_items = wind.get("items") or []
wind_by_name = {x["name"]: x for x in wind_items}
wind_ok = False

# Wind 宽基/大小盘指数快照（agent 会话内取数后由 emit_wind_index.py 落盘）
idx_snap = load("index_market.json") or {}

sent_path = os.path.join(OUT_DIR, "sentiment.json")
sentiment = None
if os.path.exists(sent_path):
    with open(sent_path, encoding="utf-8") as f:
        sentiment = json.load(f)

# 同花顺题材（概念 + 玄学 + 跌停板块），由 scripts/collect_ths.py 生成
ths = load("ths_sentiment.json") or {}
themes_raw = ths.get("themes") or []
dt_boards = ths.get("dtBoards") or []
ths_date = ths.get("date") or ""
ths_stale = False

dates = sorted({d for s in flow.values() for d in s})
today = dates[-1] if dates else ""
# 资金流源不可用时，用题材日期/最新涨停池日期兜底，避免主线被整段清空
_pool_dates = [os.path.basename(p)[8:16] for p in glob.glob(os.path.join(DATA_DIR, "zt_pool_*.json"))]
_cand = [today.replace("-", ""), ths_date] + _pool_dates
_cand = [c for c in _cand if c and re.match(r"^\d{8}$", c)]
if _cand:
    _t = max(_cand)
    today = "%s-%s-%s" % (_t[:4], _t[4:6], _t[6:8])
last30 = dates[-30:]
wind_ok = bool(wind_items) and str(wind.get("date", "")).replace("-", "") == today.replace("-", "")

# 情绪展示口径：炸板率取整、最高连板取整
if sentiment:
    if sentiment.get("zbCount") is None and sentiment.get("reopen") is not None:
        sentiment["zbCount"] = sentiment["reopen"]
    if not sentiment.get("zbr") and sentiment.get("zbCount") is not None:
        _zt = sentiment.get("ztCount") or 0
        _zb = sentiment.get("zbCount") or 0
        if _zt + _zb > 0:
            sentiment["zbr"] = round(_zb / (_zt + _zb) * 100, 1)
    if sentiment.get("zbr") is not None:
        sentiment["zbr"] = int(round(sentiment["zbr"])) if sentiment["zbr"] > 1 else int(round(sentiment["zbr"] * 100))
    if sentiment.get("maxLbc") is not None:
        sentiment["maxLbc"] = int(sentiment["maxLbc"])
    sentiment["dtBoards"] = dt_boards

# 同日校验：盘中重跑时资金流仍是上一交易日
if sentiment and sentiment.get("date") and str(sentiment["date"]) != today.replace("-", ""):
    sentiment = None

if ths_date and ths_date != today.replace("-", ""):
    ths_stale = True
    themes_raw, dt_boards = [], []

# 一级行业合计（市场总口径）
level1_names = [n for n in flow if n in BLACK and n != "电力"]
market = []
for d in last30:
    v = sum(flow[n].get(d, 0) for n in level1_names)
    market.append({"d": d, "v": round(v / 1e8, 1)})

# 今日 pct / 换手 / 市值（来自今日快照 meta）
meta = {}
for row in (raw.get("meta") or []):
    meta[row[0]] = {"pct": row[1], "turnover": row[2], "rate": row[3], "mktcap": row[4]}

uni = [n for n in flow if n not in BLACK]
today_vals = sorted(((n, flow[n].get(today, 0)) for n in uni), key=lambda x: -x[1])

ALIAS = {"玻纤制造": "玻璃玻纤", "玻璃纤维": "玻璃玻纤"}

def _base_name(n):
    if n in ALIAS:
        return ALIAS[n]
    return re.sub(r"[ⅡⅢⅣ]+$", "", n)

def _dedup(items):
    """去掉「白酒Ⅱ/白酒Ⅲ」这类同源分级板块；三级板块（Ⅲ/Ⅳ）不单独上榜；
    若某板块名被另一个更一般的板块名包含（如「银行」⊂「国有大型银行」）只留一般的那个"""
    norm = []
    for n, v in items:
        if n.endswith("Ⅲ") or n.endswith("Ⅳ"):
            continue
        norm.append((n, v, _base_name(n)))
    seen, out = set(), []
    for n, v, b in norm:
        if b in seen:
            continue
        if any(b2 != b and b2 in b for _n2, _v2, b2 in norm):
            continue
        seen.add(b)
        out.append((n, v))
    return out

top12 = _dedup(today_vals)[:12]
bot12 = _dedup(today_vals[::-1])[:12]

def pack(items):
    out = []
    for name, v in items:
        m = meta.get(name, {})
        out.append({
            "name": name,
            "v": round(v / 1e8, 2),
            "pct": m.get("pct"),
            "rate": m.get("rate"),
            "cap": round((m.get("mktcap") or 0) / 1e8, 0) if m.get("mktcap") else None,
        })
    return out

# 12日累计
last12 = dates[-12:]
cum = []
for n in uni:
    s = sum(flow[n].get(d, 0) for d in last12)
    posd = sum(1 for d in last12 if flow[n].get(d, 0) > 0)
    cum.append((n, s, posd))
def pack_cum(items):
    return [{"name": n, "v": round(s / 1e8, 1), "days": p} for n, s, p in items]

# 近10日大盘流向明细 + 近5/10日板块累计
def _dedup3(items):
    seen, out = set(), []
    for n, s, p in items:
        b = _base_name(n)
        if n.endswith("Ⅲ") or n.endswith("Ⅳ"):
            continue
        if b in seen:
            continue
        seen.add(b)
        out.append((n, s, p))
    return out

cum_up = _dedup3(sorted(cum, key=lambda x: -x[1]))[:12]
cum_dn = _dedup3(sorted(cum, key=lambda x: x[1]))[:12]

hist_dates = dates[-10:]
hist_days = []
for d in hist_dates:
    vals = sorted(((n, flow[n].get(d, 0)) for n in uni), key=lambda x: -x[1])
    tv = sum(flow[n].get(d, 0) for n in level1_names) / 1e8
    hist_days.append({
        "d": d,
        "total": round(tv, 1),
        "inCount": sum(1 for n in uni if flow[n].get(d, 0) > 0),
        "outCount": sum(1 for n in uni if flow[n].get(d, 0) < 0),
        "top": [{"name": n, "v": round(v / 1e8, 1)} for n, v in _dedup(vals)[:5]],
        "bottom": [{"name": n, "v": round(v / 1e8, 1)} for n, v in _dedup(vals[::-1])[:5]],
    })

def cum_pack(n_days):
    ds = dates[-n_days:]
    arr = []
    for n in uni:
        s = sum(flow[n].get(d, 0) for d in ds)
        posd = sum(1 for d in ds if flow[n].get(d, 0) > 0)
        arr.append((n, s, posd))
    up = _dedup3(sorted(arr, key=lambda x: -x[1]))[:12]
    dn = _dedup3(sorted(arr, key=lambda x: x[1]))[:12]
    return {"days": n_days, "up": pack_cum(up), "down": pack_cum(dn)}

history = {
    "days": hist_days,
    "cum5": cum_pack(5),
    "cum10": cum_pack(10),
}

# 资金面候选（旧口径，行业板块组；趋势页次要参考）
flow_candidates = []
for c in (watch.get("candidates") or []):
    boards = [b for b in c["boards"] if b in flow]
    if not boards:
        continue
    series = []
    for d in dates[-10:]:
        v = sum(flow[b].get(d, 0) for b in boards)
        series.append({"d": d, "v": round(v / 1e8, 1)})
    rep = max(boards, key=lambda b: sum(flow[b].get(d, 0) for d in dates[-5:]))
    s = flow[rep]
    d5 = sum(s.get(d, 0) for d in dates[-5:]) / 1e8
    d3 = sum(s.get(d, 0) for d in dates[-3:]) / 1e8
    dv = s.get(today, 0) / 1e8
    streak = 0
    for d in reversed(dates):
        if s.get(d, 0) > 0:
            streak += 1
        else:
            break
    flow_candidates.append({
        "rank": c.get("rank"), "line": c.get("line"), "rep": rep, "boards": boards,
        "d5": round(d5, 1), "d3": round(d3, 1), "today": round(dv, 1), "streak": streak,
        "pct": (meta.get(rep) or {}).get("pct"),
        "evidence": c.get("evidence"), "upgrade": c.get("upgrade_trigger"),
        "invalidate": c.get("invalidate"), "note": c.get("note"), "series": series,
    })
flow_candidates.sort(key=lambda x: x["rank"] or 99)


def board_to_flow(name):
    """东财涨停池的 hybk 是截断名（汽车零部），映射到完整板块名"""
    if not name:
        return None
    if name in flow:
        return name
    for k in flow:
        if k.startswith(name) or name.startswith(k):
            return k
    return None


# ---------------- 题材 / 主线（新口径） ----------------
zt_pool = load("zt_pool_%s.json" % today.replace("-", "")) or []
xu_codes = {x.get("code") for x in (ths.get("xuanxue") or [])}
mainline_raw, region_raw = theme_logic.build(
    themes_raw, zt_pool, flow, dates, today, board_to_flow, xu_codes)

def pack_theme(g):
    return {
        "rank": g["rank"], "theme": g["name"], "subs": g["subs"], "kind": g["kind"],
        "zt": g["zt"], "ztSum": g["ztSum"], "lb": g["lb"], "high": g["high"],
        "maxLbc": g["maxLbc"], "industries": g["industries"], "family": g["family"],
        "purity": g["purity"], "today": g["today"], "d5": g["d5"],
        "resonance": g["resonance"], "score": g["score"], "emotion": g["emotion"],
        "tag": g["tag"],
        "reps": g["reps"], "ladder": g["ladder"], "xu": g["xu"],
        "series": g["series"], "evidence": g["evidence"],
        # 兼容旧页面字段
        "boards": [i["name"] for i in g["industries"][:4]],
        "cover": g["purity"],
    }

mainline = [pack_theme(g) for g in mainline_raw]
region_themes = [pack_theme(g) for g in region_raw]
sub_themes = [{"theme": s, "parent": g["theme"], "zt": g["zt"], "lb": g["lb"], "high": g["high"]}
              for g in mainline for s in g["subs"]]

# 一级行业资金榜（资金主线，和情绪主线分开看）
d5 = dates[-5:]
if wind_ok:
    # Wind 申万一级快照：today/d5/d10 为 Wind 主力净额口径（元）；d12 暂缺，置空
    lvl_rows = []
    for x in wind_items:
        lvl_rows.append({
            "name": x["name"],
            "today": round(x["today"] / 1e8, 1),
            "d5": round(x["d5"] / 1e8, 1),
            "d10": round(x["d10"] / 1e8, 1),
            "d12": None,
            "pct": x.get("pct"),
            "amount": round(x.get("amount", 0) / 1e8, 1),
            "up": x.get("up"), "down": x.get("down"),
            "code": x.get("code"), "src": "wind",
        })
    lvl_rows.sort(key=lambda x: -x["today"])
else:
    lvl_rows = []
    for n in level1_names:
        row = flow[n]
        lvl_rows.append({
            "name": n,
            "today": round(row.get(today, 0) / 1e8, 1),
            "d5": round(sum(row.get(d, 0) for d in d5) / 1e8, 1),
            "d12": round(sum(row.get(d, 0) for d in last12) / 1e8, 1),
            "pct": (meta.get(n) or {}).get("pct"),
        })
    lvl_rows.sort(key=lambda x: -x["today"])
flow_main = {"up": lvl_rows[:5], "down": sorted(lvl_rows, key=lambda r: r["today"])[:5]}

# 已退潮
faded = []
for line, desc in ((watch.get("already_faded") or {}).items()):
    if line == "conclusion":
        continue
    parts = []
    for p in str(desc or "").split("/"):
        p = p.strip()
        if not p:
            continue
        p = re.sub(r"^(今日|3日|5日|10日|12日)([-+])", r"\1 \2", p)
        if not p.endswith("亿") and re.search(r"\d", p):
            p += " 亿"
        parts.append(p)
    faded.append({"line": line, "desc": " · ".join(parts)})

# ---------------- ETF ----------------
etfs = []
for e in (etf_daily.get("etfs") or []):
    code = e.get("code")
    h = etf_hist.get(code, {}).get("days", {})
    days = sorted(h.keys())
    cum5 = sum((h[d].get("flow") or 0) for d in days[-5:]) / 1e8
    amt_hist = [x for x in (e.get("amtHist") or []) if x.get("amt")]
    avg = sum(x["amt"] for x in amt_hist[-5:]) / len(amt_hist[-5:]) if amt_hist else None
    vr = round(e["amount"] / avg, 2) if (avg and e.get("amount")) else None
    etfs.append({
        "code": code, "name": e.get("name"), "pct": e.get("pct"),
        "amount": round((e.get("amount") or 0) / 1e8, 1),
        "flow": round((e.get("flow") or 0) / 1e8, 2),
        "cum5": round(cum5, 2), "vr": vr,
        "isIndex": code in ("000688", "399006", "000001"),
    })

# 轮动：相邻 TOP10 重合度
rot = []
prev = None
for d in dates[-16:]:
    cur = set(n for n, _ in sorted(((n, flow[n].get(d, 0)) for n in uni), key=lambda x: -x[1])[:10])
    if prev is not None:
        rot.append({"d": d, "j": round(len(prev & cur) / len(prev | cur), 2)})
    prev = cur

# 个股 TOP（今日）
stocks = []
for s in ((raw.get("stocks") or {}).get("marketTop") or [])[:10]:
    try:
        stocks.append({"code": s[0], "name": s[1], "price": s[2], "pct": s[3], "v": round((s[5] or 0) / 1e8, 1)})
    except Exception:
        pass

# ETF 逐日序列（每支 + 合计）
wf = load("etf_watch.json") or {}
tracked = [(i["secid"].split(".")[1], i["name"]) for i in (wf.get("items") or []) if not i.get("index")]
etf_dates = set()
for code, _ in tracked:
    etf_dates.update(etf_hist.get(code, {}).get("days", {}).keys())
etf_dates = sorted(etf_dates)[-20:]
etf_rows = []
for code, nm in tracked:
    days = etf_hist.get(code, {}).get("days", {})
    flows, amts = [], []
    for d in etf_dates:
        rec = days.get(d) or {}
        flows.append(round((rec.get("flow") or 0) / 1e8, 2) if d in days else None)
        amts.append(round((rec.get("amount") or 0) / 1e8, 1) if d in days else None)
    etf_rows.append({"code": code, "name": nm, "flows": flows, "amounts": amts})

etf_total = []
cum_v = 0.0
for i, d in enumerate(etf_dates):
    s = sum((r["flows"][i] or 0) for r in etf_rows if r["flows"][i] is not None)
    cum_v += s
    etf_total.append({"d": d, "v": round(s, 1), "cum": round(cum_v, 1)})

HS300_CODES = [("510300", "沪深300ETF(华泰柏瑞)")]
hs300_rows = []
cum300 = 0.0
for d in etf_dates:
    vals = []
    for code, _nm in HS300_CODES:
        rec = (etf_hist.get(code) or {}).get("days", {}).get(d) or {}
        if rec.get("flow") is not None:
            vals.append(rec["flow"] / 1e8)
    v = round(sum(vals), 2) if vals else None
    if v is not None:
        cum300 += v
    hs300_rows.append({"d": d, "v": v, "cum": round(cum300, 1)})

# ETF 净申购（申赎口径）
sub_path = os.path.join(OUT_DIR, "data", "sub_flow.json")
sub = None
if os.path.exists(sub_path):
    with open(sub_path, encoding="utf-8") as f:
        sub = json.load(f)

# ---------------- 板块强度（新口径，由涨停池 + 主线组生成） ----------------
bst = theme_logic.board_strength(mainline_raw, zt_pool) if zt_pool else {}
board_strength = None
if bst.get("groups"):
    board_strength = {
        "date": today, "ztTotal": bst.get("ztTotal"), "marketMax": bst.get("marketMax"),
        "summary": bst.get("summary"),
        "groups": bst["groups"], "hyBoards": bst.get("hyBoards") or [],
        "topLadder": bst.get("topLadder") or [],
    }

# 全市涨跌家数（同花顺行业板块）
brd = load("breadth.json") or {}
if brd.get("date") and str(brd.get("date")).replace("-", "") != str(today).replace("-", ""):
    brd = {}
breadth_stock = None
if brd.get("boards"):
    def _b(x):
        u, d = x.get("up") or 0, x.get("down") or 0
        return {"name": x["name"], "up": u, "down": d, "n": u + d,
                "upPct": round(u / (u + d) * 100, 0) if u + d else 0,
                "downPct": round(d / (u + d) * 100, 0) if u + d else 0,
                "pct": x.get("pct"), "leader": x.get("leader"), "leaderPct": x.get("leaderPct")}
    _ups = sorted([_b(x) for x in (brd.get("upBoards") or [])], key=lambda z: (-z["up"], z["name"]))[:10]
    _dns = sorted([_b(x) for x in (brd.get("downBoards") or [])], key=lambda z: (-z["down"], z["name"]))[:8]
    breadth_stock = {
        "date": brd.get("date"), "up": brd.get("up"), "down": brd.get("down"),
        "total": brd.get("total"), "upRatio": brd.get("upRatio"),
        "upBoards": _ups,
        "downBoards": _dns,
        "nBoards": len(brd.get("boards") or []),
    }


# ---------------- 情绪评分（六因子透明加权） ----------------
def _clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))


def _lv(v, hi, mid, invert=False):
    if invert:
        return "强" if v <= hi else ("中" if v <= mid else "弱")
    return "强" if v >= hi else ("中" if v >= mid else "弱")


def compute_sentiment(s, b):
    if not s:
        return None
    zt = s.get("ztCount") or 0
    dt = s.get("dtCount") or 0
    zb = s.get("zbCount") or 0
    zbr = s.get("zbr") or 0
    zbr = zbr * 100 if zbr <= 1 else zbr
    mx = s.get("maxLbc") or 0
    lbn = s.get("lianban") or 0
    upr = (b or {}).get("upRatio")

    sig = []
    def add(k, raw, pts, mxp, unit, lv, note):
        sig.append({"k": k, "v": raw, "pts": round(pts, 1), "max": mxp, "unit": unit, "s": lv, "note": note})

    p1 = 28 * _clamp(zt / 80)
    add("涨停家数", zt, p1, 28, "家", _lv(zt, 80, 50), "环比 %+d 家" % (zt - (s.get("prevZT") or zt)))
    p2 = 15 * _clamp(lbn / 22)
    add("连板家数", lbn, p2, 15, "只", _lv(lbn, 20, 10), "≥2 板")
    p3 = 12 * _clamp(mx / 6)
    add("最高连板", mx, p3, 12, "板", _lv(mx, 5, 3), "市场高度")
    p4 = 18 * (1 - _clamp(zbr / 60))
    add("封板质量", zbr, p4, 18, "%", _lv(zbr, 20, 32, invert=True), "炸板 %d 家 / 炸板率 %d%%" % (zb, round(zbr)))
    p5 = 11 * (1 - _clamp(dt / 15))
    add("跌停家数", dt, p5, 11, "家", _lv(dt, 5, 12, invert=True), "空头力量")
    if upr is None:
        p6 = 8.0
        add("上涨占比", None, p6, 16, "%", "中", "宽度数据缺失，按中性 8 分计")
    else:
        p6 = 16 * _clamp((upr - 30) / 40)
        add("上涨占比", upr, p6, 16, "%", _lv(upr, 55, 45), "全市场 %d 涨 / %d 跌" % ((b or {}).get("up") or 0, (b or {}).get("down") or 0))

    score = int(round(sum(x["pts"] for x in sig)))
    if zbr is not None and zbr >= 45 or dt >= 25:
        phase = "退潮"
    elif score >= 84:
        phase = "亢奋"
    elif score >= 70:
        phase = "主升"
    elif score >= 55:
        phase = "修复"
    elif score >= 40:
        phase = "分歧"
    else:
        phase = "冰点"

    weak = [x["k"] for x in sig if x["s"] == "弱"]
    strong = [x["k"] for x in sig if x["s"] == "强"]
    reason = ("涨停 %d 家、连板 %d 只、最高 %d 板；炸板率 %d%%、跌停 %d 家；全市场 %s 涨 / %s 跌。"
              "强项：%s；弱项：%s。" % (
                  zt, lbn, mx, round(zbr), dt,
                  (b or {}).get("up") or "-", (b or {}).get("down") or "-",
                  "、".join(strong) if strong else "无",
                  "、".join(weak) if weak else "无"))
    s = dict(s)
    s["score"] = score
    s["phase"] = phase
    s["phaseReason"] = reason
    s["signals"] = sig
    s["zbr"] = round(zbr)
    s["breadth"] = {"up": (b or {}).get("up"), "down": (b or {}).get("down"),
                    "upRatio": upr} if b else None
    return s


sentiment = compute_sentiment(sentiment, breadth_stock)

# ---------------- 普跌 / 指数失真 预警（收盘复盘版） ----------------
def compute_alert(today, s, b, flow_today, snap):
    """分级：L0 平稳 / L1 偏弱 / L2 普跌或失真 / L3 恐慌或失真恶化。
    两类轨道分开打标：普跌（情绪+资金+广度）、失真（大小盘剪刀差）。
    缺数据的信号进 degraded，不硬算。"""
    degraded = []
    sig = []  # {k, v, cls, track}

    # ---- 广度 ----
    breadth = None
    up = down = up_ratio = None
    if b and b.get("up") is not None:
        up, down, up_ratio = b.get("up"), b.get("down"), b.get("upRatio")
    elif snap.get("breadth"):
        br = snap["breadth"]
        up, down = br.get("up"), br.get("down")
        if up is not None and down is not None and up + down:
            up_ratio = round(up / (up + down) * 100, 1)
    if up is None:
        degraded.append("涨跌家数未采集，广度判定降级")
    else:
        breadth = {"up": up, "down": down, "upRatio": up_ratio}
    down_ratio = round(100 - up_ratio, 1) if up_ratio is not None else None

    # ---- 情绪 ----
    score = phase = zt = dt = lb = zbr = None
    if s:
        score, phase = s.get("score"), s.get("phase")
        zt, dt, lb, zbr = s.get("ztCount"), s.get("dtCount"), s.get("lianban"), s.get("zbr")
    else:
        degraded.append("情绪结构未采集，普跌判定降级")

    if flow_today is None:
        degraded.append("全市场资金未采集，资金阈值降级")

    # ---- 指数快照（日期不一致视为缺失，背离判定降级） ----
    idx_ok = bool(snap) and str(snap.get("date", "")).replace("-", "") == str(today).replace("-", "")
    if not idx_ok:
        degraded.append("指数行情未采集到当日，大小盘背离判定降级")
    pct = {}
    if idx_ok:
        for it in snap.get("indices") or []:
            pct[it["code"]] = it.get("pct")
    p50 = pct.get("000016.SH"); p300 = pct.get("000300.SH")
    p1000 = pct.get("000852.SH"); pcyb = pct.get("399006.SZ")
    spread_ls = round(p300 - p1000, 2) if (p300 is not None and p1000 is not None) else None
    spread_50cyb = round(p50 - pcyb, 2) if (p50 is not None and pcyb is not None) else None

    # ---- A. 普跌轨道（同指标只保留最高档位） ----
    fall_sig = {}  # key -> (tier, text)
    def fall_add(tier, key, text):
        if key not in fall_sig or tier > fall_sig[key][0]:
            fall_sig[key] = (tier, text)
    if score is not None and score < 35:
        fall_add(2, "score", "情绪分 %d（冰点区）" % score)
    if zt is not None and zt < 40:
        fall_add(1, "zt", "涨停 %d 家" % zt)
    if zbr is not None and zbr >= 35:
        fall_add(1, "zbr", "炸板率 %d%%" % zbr)
    if dt is not None and dt >= 40:
        fall_add(2, "dt", "跌停 %d 家" % dt)
    if zt is not None and score is not None and zt < 40 and score < 35:
        fall_add(2, "ztScore", "涨停不足且情绪低迷")
    if down_ratio is not None and down_ratio >= 75:
        fall_add(2, "breadth", "下跌占比 %.0f%%" % down_ratio)
    if flow_today is not None and flow_today < -500:
        fall_add(3, "flow", "全A主力 %.0f 亿（恐慌流出）" % flow_today)
    elif flow_today is not None and flow_today < -300:
        fall_add(2, "flow", "全A主力 %.0f 亿" % flow_today)
    if dt is not None and zt is not None and lb is not None and dt >= 40 and dt >= zt and lb < 8:
        fall_add(3, "dtOver", "跌停压涨停、连板断档")

    fall_level = max([t for t, _ in fall_sig.values()], default=0)
    for _k, (_tier, text) in sorted(fall_sig.items(), key=lambda kv: -kv[1][0]):
        sig.append({"text": text, "track": "普跌"})

    # ---- B. 失真轨道 ----
    div_level = 0
    struct = False
    if idx_ok:
        struct = (p50 is not None and p50 >= -0.3 and
                  ((p1000 is not None and p1000 <= -1.0) or (pcyb is not None and pcyb <= -1.5)) and
                  ((spread_50cyb is not None and spread_50cyb >= 2.0) or
                   (spread_ls is not None and spread_ls >= 1.0)))
        confirm = ((score is not None and score < 50) or
                   (dt is not None and zt is not None and dt >= zt) or
                   (flow_today is not None and flow_today < -300))
        if struct:
            div_level = 3 if confirm else 2
            idx_txt = []
            if p50 is not None: idx_txt.append("上证50 %.2f%%" % p50)
            if p1000 is not None: idx_txt.append("中证1000 %.2f%%" % p1000)
            if pcyb is not None: idx_txt.append("创业板 %.2f%%" % pcyb)
            if spread_50cyb is not None: idx_txt.append("50-创业板剪刀差 %+.2fpp" % spread_50cyb)
            sig.append({"text": " · ".join(idx_txt), "track": "失真"})
            if not confirm:
                degraded.append("背离暂未获情绪/资金确认，按结构背离提示")

    level = max(fall_level, div_level)
    tracks = []
    if fall_level > 0: tracks.append("普跌")
    if div_level > 0: tracks.append("失真")

    if level == 3:
        title = "普跌 + 指数失真" if tracks == ["普跌", "失真"] else ("失真护盘 · 盘面恶化" if "失真" in tracks else "恐慌普跌")
    elif level == 2:
        title = "普跌 + 指数失真" if len(tracks) == 2 else ("指数失真 · 权重护盘" if "失真" in tracks else "普跌转弱")
    elif level == 1:
        title = "结构偏弱"
    else:
        title = "盘面平稳"

    return {
        "level": level, "tracks": tracks, "title": title,
        "signals": sig, "degraded": degraded,
        "phase": phase, "score": score, "flow": flow_today,
        "breadth": breadth,
        "indices": [{"code": c, "name": next((i["name"] for i in snap.get("indices", []) if i["code"] == c), ""), "pct": v}
                    for c, v in pct.items()] if idx_ok else [],
        "spread": {"ls": spread_ls, "50cyb": spread_50cyb},
        "date": today,
        "src": snap.get("srcLabel") if idx_ok else None,
    }

alert = compute_alert(today, sentiment, breadth_stock,
                      market[-1]["v"] if market else None, idx_snap)

# ---------------- 输出 ----------------
if wind_ok:
    w_sorted = sorted(wind_items, key=lambda r: -r["today"])
    def _wpack(x):
        return {"name": x["name"], "v": round(x["today"] / 1e8, 2), "pct": x.get("pct"),
                "rate": None, "cap": round(x.get("amount", 0) / 1e8, 0)}
    top12_w = [_wpack(x) for x in w_sorted[:12]]
    bot12_w = [_wpack(x) for x in w_sorted[::-1][:12]]
    today_block = {
        "total": market[-1]["v"] if market else 0,
        "top": top12_w, "bottom": bot12_w,
        "inCount": sum(1 for x in wind_items if x["today"] > 0),
        "outCount": sum(1 for x in wind_items if x["today"] < 0),
        "detailSum": round(sum(x["today"] for x in wind_items) / 1e8, 1),
    }
else:
    today_block = {
        "total": market[-1]["v"] if market else 0,
        "top": pack(top12),
        "bottom": pack(bot12),
        "inCount": sum(1 for _, v in today_vals if v > 0),
        "outCount": sum(1 for _, v in today_vals if v < 0),
        "detailSum": round(sum(v for _, v in today_vals) / 1e8, 1),
    }

em_fresh = bool(market) and str(market[-1].get("d", "")).replace("-", "") == today.replace("-", "")
flow_source = {
    "src": wind.get("src") if wind_ok else "eastmoney",
    "label": wind.get("srcLabel") if wind_ok else "东财 clist",
    "date": wind.get("date") if wind_ok else today,
    "ok": wind_ok or em_fresh,
}

payload = {
    "schema": "v2",
    "generatedAt": datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M"),
    "date": today,
    "market": market,
    "today": today_block,
    "flowSource": flow_source,
    "cum": {"days": 12, "up": pack_cum(cum_up), "down": pack_cum(cum_dn)},
    "history": history,
    "mainline": mainline,
    "regionThemes": region_themes,
    "subThemes": sub_themes,
    "flowCandidates": flow_candidates,
    "themes": [{"rank": g["rank"], "name": g["theme"], "zt": g["zt"], "lb": g["lb"],
                "high": g["high"], "reps": g["reps"][:4], "xuanxue": g["xu"] > 0,
                "purity": g["purity"], "resonance": g["resonance"], "today": g["today"],
                "family": g["family"], "subs": g["subs"]} for g in mainline],
    "xuanxue": [{"code": x.get("code"), "name": x.get("name"), "themes": x.get("themes"),
                 "text": x.get("text")} for x in (ths.get("xuanxue") or [])],
    "dtBoards": dt_boards,
    "themesDate": ths_date,
    "themesStale": ths_stale,
    "breadthStock": breadth_stock,
    "boardStrength": board_strength,
    "stockConcepts": ths.get("stockConcepts") or {},
    "faded": faded,
    "etf": etfs,
    "etfSeries": {"dates": etf_dates, "rows": etf_rows, "total": etf_total, "hs300": hs300_rows,
                  "hs300Codes": [c for c, _ in HS300_CODES], "hs300Names": [n for _, n in HS300_CODES]},
    "sentiment": sentiment,
    "sub": sub,
    "rotation": rot,
    "stocks": stocks,
    "regime": (watch.get("regime") or {}),
    "level1": lvl_rows,
    "flowMain": flow_main,
    "alert": alert,
}

os.makedirs(OUT_DIR, exist_ok=True)
with open(os.path.join(OUT_DIR, "data.js"), "w", encoding="utf-8") as f:
    f.write("window.DATA = ")
    f.write(json.dumps(payload, ensure_ascii=False, indent=1))
    f.write(";\n")

with open(os.path.join(OUT_DIR, "data.json"), "w", encoding="utf-8") as f:
    json.dump(payload, f, ensure_ascii=False, indent=1)

print("date=", today, "market points=", len(market), "mainline=", len(mainline),
      "region=", len(region_themes), "etf=", len(etfs))
print("bytes=", os.path.getsize(os.path.join(OUT_DIR, "data.js")))
