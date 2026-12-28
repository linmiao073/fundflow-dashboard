# -*- coding: utf-8 -*-
"""
build_bottom.py —— "底部抬升"甄别系统（严格版 v1）

目标：在市场还没发现的时候，找出【位置足够低】+【刚从底部一点点抬起来】+【资金小幅回流】
的板块，给出可执行的买入信号（含买点/止损/目标），而不是追已经启动的热门板块。

数据：
  data/board_kline.json   496 个东财板块日线（开高低收/成交额/涨跌幅，约 2.7 年）
  data/flow_history.json  板块主力净流入（元，按日，2026-07 起）

输出：
  bottom_watch.json / bottom_watch.js  今日信号 + 观察池 + 历史触发验证 + 回测统计

用法：
  python build_bottom.py             # 日常
  python build_bottom.py --backtest  # 附带回测统计（耗时约 1-2 分钟）
"""
import io
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

# A 股按北京时间收市；GitHub runner 是 UTC，直接用 datetime.now() 会把 13:24 UTC
# 当成 08:24 而误剥当天已收完的 K 线（实测导致 date 倒退 1 个交易日）。
BJT = timezone(timedelta(hours=8))


def now_bjt():
    return datetime.now(BJT).replace(tzinfo=None)

DATA = os.environ.get("FLOW_DATA_DIR") or os.path.join(
    os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..",
                                 "AppData", "Roaming", "LobsterAI", "openclaw",
                                 "state", "workspace-stockexpert")), "data")
SITE = os.path.dirname(os.path.abspath(__file__))
KLINE = os.path.join(DATA, "board_kline.json")
FLOW = os.path.join(DATA, "flow_history.json")

# ---------------- 参数（改这里等于改口径，改了要跑 --backtest 复核） ----------------
P = dict(
    min_bars=250,
    min_amt20=15e8,      # 20 日均成交额 ≥ 15 亿
    dd_min=0.25,         # 距 250 日高点回撤 ≥ 25%
    p250_max=0.35,       # 250 日价格分位 ≤ 35%
    p60_max=0.45,
    p250_veto=0.45,
    lift_min=0.02,       # 距 250 日低点抬升 ≥ 2%
    lift_max=0.20,       # ≤ 20%
    r10_min=0.02, r10_max=0.15,
    r20_veto=0.35,
    day_drop_veto=-0.06,
    max_risk=0.08,       # 止损最宽 -8%（再宽盈亏比就没意义）
    min_rr=1.5,          # 盈亏比 <1.5 不算买点
    buy_score=75, watch_score=65, note_score=55,
)

OUT_JSON = os.path.join(SITE, "bottom_watch.json")
OUT_JS = os.path.join(SITE, "bottom_watch.js")


def all_trade_days():
    """以涨停池快照的文件名日期作为交易日历（采集链每日落一份，比系统日期可靠）。"""
    days = set()
    try:
        for fn in os.listdir(DATA):
            m = re.fullmatch(r"zt_(?:ths|em)_(\d{8})\.json", fn)
            if m:
                s = m.group(1)
                days.add(f"{s[:4]}-{s[4:6]}-{s[6:]}")
    except OSError:
        pass
    return sorted(days)


def latest_trade_day():
    days = all_trade_days()
    return days[-1] if days else ""


# ---------------- 指标 ----------------
def sma(a, n, i):
    if i < n - 1:
        return None
    return sum(a[i - n + 1:i + 1]) / n


def atr(high, low, close, n, i):
    if i < n:
        return None
    s = 0.0
    for k in range(i - n + 1, i + 1):
        tr = max(high[k] - low[k], abs(high[k] - close[k - 1]), abs(low[k] - close[k - 1]))
        s += tr
    return s / n


def pct_rank(a, v):
    if not a:
        return None
    return sum(1 for x in a if x <= v) / len(a)


def linreg(y):
    n = len(y)
    if n < 5:
        return None, 0.0
    xs = list(range(n))
    mx = sum(xs) / n
    my = sum(y) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0 or my == 0:
        return None, 0.0
    sxy = sum((x - mx) * (yy - my) for x, yy in zip(xs, y))
    slope = sxy / sxx
    ss_tot = sum((yy - my) ** 2 for yy in y)
    pred = [my + slope * (x - mx) for x in xs]
    ss_res = sum((yy - pp) ** 2 for yy, pp in zip(y, pred))
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0.0
    return slope / my, r2


# ---------------- 单板块评估 ----------------
def evaluate(b, flows, i=None):
    c, h, l, amt, dt, pc = b["close"], b["high"], b["low"], b["amount"], b["date"], b["pct"]
    n = len(c)
    if i is None:
        i = n - 1
    if i < P["min_bars"] - 1 or i >= n:
        return None

    close = c[i]
    w250 = slice(i - 249, i + 1)
    hi250, lo250 = max(h[w250]), min(l[w250])
    dd = 1 - close / hi250
    p250 = pct_rank(c[w250], close)
    w60 = slice(max(0, i - 59), i + 1)
    p60 = pct_rank(c[w60], close)
    lift = close / lo250 - 1

    ma5 = sma(c, 5, i)
    ma20 = sma(c, 20, i)
    ma20_6 = sma(c, 20, i - 5)
    ma20_11 = sma(c, 20, i - 10)
    ma60 = sma(c, 60, i)
    ma60_6 = sma(c, 60, i - 6) if i >= 66 else None

    amt20 = sum(amt[i - 19:i + 1]) / 20
    r10 = close / c[i - 10] - 1
    r20 = close / c[i - 20] - 1
    r3 = close / c[i - 3] - 1
    seg = c[i - 9:i + 1]
    up_days = sum(1 for k in range(1, len(seg)) if seg[k] > seg[k - 1])
    max_day = max(pc[i - 9:i + 1])
    min_day3 = min(pc[i - 2:i + 1])
    slope, r2 = linreg(seg)
    vol_ratio = max(amt[i - 9:i + 1]) / (amt20 if amt20 else 1)
    atr20, atr60 = atr(h, l, c, 20, i), atr(h, l, c, 60, i)
    vol_compress = bool(atr20 and atr60 and atr20 / atr60 < 1.0)
    atr_ratio = round(atr20 / atr60, 2) if (atr20 and atr60) else 1.0
    ma120 = sma(c, 120, i)
    ma120_6 = sma(c, 120, i - 6) if i >= 126 else None
    ma120_up = bool(ma120 and ma120_6 and ma120 > ma120_6)
    # 量价配合：近 10 日上涨日的成交额 / 下跌日的成交额
    up_amt = sum(amt[k] for k in range(i - 9, i + 1) if pc[k] > 0)
    dn_amt = sum(amt[k] for k in range(i - 9, i + 1) if pc[k] < 0)
    vr10 = round(up_amt / dn_amt, 2) if dn_amt else 3.0
    brk20 = bool(close >= max(h[i - 20:i]))
    brk60 = bool(close >= max(h[i - 60:i]))
    min60 = min(l[w60])
    max60 = max(h[w60])
    higher_low = min(l[i - 9:i + 1]) > min(l[i - 19:i - 9])

    # ---- 否决项 ----
    veto = []
    if amt20 < P["min_amt20"]:
        veto.append("成交额不足")
    if dd < P["dd_min"]:
        veto.append("离高点太近")
    if p250 > P["p250_veto"]:
        veto.append("不在低位")
    if lift < P["lift_min"]:
        veto.append("仍在探底")
    if lift > P["lift_max"]:
        veto.append("已离开底部")
    if r20 > P["r20_veto"]:
        veto.append("20日已大涨")
    if min_day3 <= P["day_drop_veto"] * 100:
        veto.append("近3日破位")
    if ma60 and ma60_6 and close < ma60 and (ma60 / ma60_6 - 1) < -0.015:
        veto.append("中期仍下行")

    # ---- A 位置 40 ----
    A = 0
    A += 14 if dd >= 0.40 else 12 if dd >= 0.35 else 10 if dd >= 0.30 else 8 if dd >= P["dd_min"] else 0
    A += 13 if p250 <= 0.12 else 11 if p250 <= 0.20 else 8 if p250 <= 0.28 else 5 if p250 <= P["p250_max"] else 0
    A += 7 if p60 <= 0.25 else 5 if p60 <= 0.35 else 3 if p60 <= P["p60_max"] else 0
    A += 6 if 0.02 <= lift <= 0.08 else 5 if lift <= 0.14 else 3 if lift <= P["lift_max"] else 0

    # ---- B 结构 25 ----
    B = 0
    ma20_up = bool(ma20 and ma20_6 and ma20_11 and ma20 >= ma20_6 and ma20_6 >= ma20_11 * 0.998)
    if ma20_up:
        B += 6
    if higher_low:
        B += 5
    if ma20 and ma5 and close > ma20 and ma5 >= ma20:
        B += 5
    if vol_compress:
        B += 3
    if close > min60 * 1.02:
        B += 2
    if brk20:
        B += 4

    # ---- C 抬升质量 25 ----
    C = 0
    if P["r10_min"] <= r10 <= 0.08:
        C += 8
    elif 0.08 < r10 <= P["r10_max"]:
        C += 6
    C += 4 if up_days >= 6 else 2 if up_days == 5 else 0
    C += 4 if max_day <= 4.5 else 2 if max_day <= 6.0 else 0
    if slope and r2 >= 0.55 and 0 < slope * 250 <= 1.2:
        C += 5
    elif slope and r2 >= 0.40 and 0 < slope * 250 <= 1.5:
        C += 3
    C += 2 if vol_ratio <= 2.2 else 0
    C += 2 if r3 <= 0.06 else 0

    # ---- D 资金 15 ----
    D, flow_info = 0, None
    if flows:
        idxs = [j for j in range(max(0, i - 4), i + 1) if dt[j] in flows]
        if len(idxs) >= 4:
            nets = [flows[dt[j]] for j in idxs]
            net5 = sum(nets)
            in_days = sum(1 for x in nets if x > 0)
            amt5 = sum(amt[j] for j in idxs)
            ratio5 = net5 / amt5 if amt5 else 0
            hist = [flows[dt[j]] for j in range(max(0, i - 59), i + 1) if dt[j] in flows]
            pctile = pct_rank(hist, net5) if len(hist) >= 20 else None
            D = (5 if net5 > 0 else 0) + (3 if in_days >= 3 else 0) + \
                (4 if ratio5 >= 0.005 else 0) + (3 if pctile and pctile >= 0.6 else 0)
            flow_info = dict(net5=round(net5 / 1e8, 2), inDays=in_days,
                             ratio=round(ratio5 * 100, 2),
                             pctile=round((pctile or 0) * 100))

    core_ok = (A >= 24 and B >= 12 and C >= 14 and not veto)
    score = A + B + C + D
    buy_ok = bool(not veto and brk20 and score >= P["buy_score"])
    # 止损：近 20 日最低 ×0.97 与"现价 -8%"取更近的一个（60 日低点往往太远，盈亏比会被拉坏）
    stop = round(max(min(l[i - 19:i + 1]) * 0.97, close * (1 - P["max_risk"])), 1)
    target = round(lo250 + (hi250 - lo250) * 0.382, 1)
    risk = (close - stop) / close if close else 0
    reward = (target - close) / close if close else 0
    rr = (reward / risk) if risk > 0.001 else 0
    # 盈亏比不够就不算买点，只进观察池
    if buy_ok and rr < P["min_rr"]:
        buy_ok = False

    return dict(code=b["code"], name=b.get("name", ""), i=i, date=dt[i], close=round(close, 1),
                score=score, A=A, B=B, C=C, D=D, veto=veto, core=core_ok,
                dd=round(dd * 100, 1), p250=round(p250 * 100), p60=round(p60 * 100),
                lift=round(lift * 100, 1), r10=round(r10 * 100, 1), r20=round(r20 * 100, 1),
                upDays=up_days, maxDay=round(max_day, 1), r2=round(r2, 2),
                slopeAnn=round((slope or 0) * 250 * 100), volRatio=round(vol_ratio, 2),
                amt20=round(amt20 / 1e8, 1), ma20=round(ma20, 1) if ma20 else None,
                ma60=round(ma60, 1) if ma60 else None, min60=round(min60, 1),
                max60=round(max60, 1), stop=stop, target=target,
                risk=round(risk * 100, 1), reward=round(reward * 100, 1), rr=round(rr, 2),
                volCompress=vol_compress, higherLow=higher_low, flow=flow_info,
                ma20up=ma20_up, aboveMa20=bool(ma20 and ma5 and close > ma20 and ma5 >= ma20),
                offLow=bool(close > min60 * 1.02), minDay3=round(min_day3, 2),
                ma60down=bool("中期仍下行" in veto),
                vr10=vr10, ma120up=ma120_up, atrRatio=atr_ratio,
                r5=round((close / c[i - 5] - 1) * 100, 1), brk20=brk20, brk60=brk60,
                buy=buy_ok)


def grade_of(s):
    return "buy" if s >= P["buy_score"] else "watch" if s >= P["watch_score"] else \
        "note" if s >= P["note_score"] else "out"


def reasons(r):
    out = []
    out.append(f"距 250 日高点 -{r['dd']:.0f}%，处在近一年 {r['p250']:.0f}% 分位，离最低点只抬了 {r['lift']:.1f}%")
    if r["higherLow"]:
        out.append("近期低点高于前一段低点，底部在往上抬")
    if r["ma20"]:
        out.append(f"收盘 {r['close']} 站上 MA20（{r['ma20']}），20 日线由走平转上翘" if r["close"] > r["ma20"]
                   else f"正贴近 MA20（{r['ma20']}），均线走平")
    out.append(f"近 10 日涨 {r['r10']:.1f}%、{r['upDays']} 天收阳，最大单日 {r['maxDay']:.1f}%（没有急拉）")
    if r["r2"] >= 0.5:
        out.append(f"10 日斜率年化 {r['slopeAnn']}%，拟合度 R²={r['r2']:.2f}，是稳步上行不是锯齿")
    if r["flow"]:
        f = r["flow"]
        out.append(f"5 日主力净流入 {f['net5']:+.2f} 亿（{f['inDays']}/5 天为正，占成交 {f['ratio']:.2f}%），资金刚开始回流")
    if r.get("brk20"):
        out.append("今日收盘站上近 20 个交易日最高价，底部抬升得到确认（右侧信号）")
    out.append(f"止损 {r['stop']}（-{r['risk']:.1f}%），第一目标 {r['target']}（+{r['reward']:.1f}%），盈亏比 {r['rr']:.1f}")
    return out


def dedup(items):
    """去掉「电视广播Ⅱ / Ⅲ」这类同源分级板块，同名只留评分更高、成交更大的那个"""
    import re
    suf = re.compile(r"[ⅡⅢⅣ]+$")
    best = {}
    for r in items:
        k = suf.sub("", r["name"])
        if k not in best or (r["score"], r["amt20"]) > (best[k]["score"], best[k]["amt20"]):
            best[k] = r
    return sorted(best.values(), key=lambda x: (-x["score"], -x["rr"]))


def spark(closes, k=30):
    s = closes[-k:]
    lo, hi = min(s), max(s)
    rng = (hi - lo) or 1
    return [round((x - lo) / rng * 100, 1) for x in s]


def slim(r):
    keys = ("code", "name", "score", "A", "B", "C", "D", "dd", "p250", "p60", "lift", "r10",
            "upDays", "maxDay", "r2", "slopeAnn", "volRatio", "amt20", "close", "stop",
            "target", "risk", "reward", "rr", "spark", "flow", "streak")
    return {k: r[k] for k in keys if k in r}


# ---------------- 主流程 ----------------
def main(backtest=False):
    kl = json.load(io.open(KLINE, encoding="utf-8"))
    flows_all = json.load(io.open(FLOW, encoding="utf-8"))
    boards = kl["boards"]
    for name, b in boards.items():
        b["name"] = name
    if not boards:
        print("bottom: 无板块日K数据，跳过底部启动信号（降级，沿用上次 bottom_watch.json）")
        return
    # 盘中保护：15:05 前当日 K 线未收完，丢掉最后一根，避免用未完成日线出信号
    now = now_bjt()
    if now.strftime("%H:%M") < "15:05":
        today = now.strftime("%Y-%m-%d")
        for b in boards.values():
            if b["date"] and b["date"][-1] == today:
                for k in ("close", "high", "low", "amount", "pct", "date"):
                    b[k] = b[k][:-1]
    # 本页口径日 = 多数板块最后一根 K 线的日期（平局取最新）。
    # 限流会让部分板块拉不到当日 bar（实测 95 个到 12-28、72 个停在 12-24/25），
    # 用"最新一根"当口径日会让少数板块决定全页日期；用众数则未对齐板块被明确剔除，而不是拿旧 K 线出信号。
    last_cnt = {}
    for b in boards.values():
        if b["date"]:
            d = b["date"][-1]
            last_cnt[d] = last_cnt.get(d, 0) + 1
    day = max(last_cnt, key=lambda d: (last_cnt[d], d)) if last_cnt else ""
    stale_boards = {n for n, b in boards.items() if not b["date"] or b["date"][-1] != day}

    # 数据新鲜度自检：板块日K是本页唯一输入，它滞后本页就滞后。
    # 旧版静默沿用旧K线，页面照常显示旧日期，看不出"没更新"——这里显式算出滞后并写进产物。
    trade_day = latest_trade_day()
    lag_days = 0
    if trade_day and trade_day > day:
        try:
            lag_days = sum(1 for d in all_trade_days() if day < d <= trade_day)
        except Exception:
            lag_days = 1
    lag_boards = len(stale_boards)
    fresh = dict(dataDate=day, tradeDate=trade_day, lagDays=lag_days,
                 lagBoards=lag_boards, universe=len(boards),
                 klineUpdated=kl.get("updated", ""))
    if lag_days:
        print(f"bottom: WARN 板块日K停在 {day}，最新交易日 {trade_day}，滞后 {lag_days} 个交易日"
              f"（{lag_boards}/{len(boards)} 个板块未对齐）——先跑 fetch_board_kline.js --refresh")
    elif lag_boards:
        print(f"bottom: WARN {lag_boards}/{len(boards)} 个板块日线未对齐到 {day}（限流/缺 bar），"
              f"已剔除、不参与今日甄别")

    picks, watch, notes, rejected = [], [], [], []
    for name, b in boards.items():
        if name in stale_boards:
            continue  # 日线未对齐口径日的板块不评估：旧 K 线出的买点/止损都不可信
        r = evaluate(b, flows_all.get(name) or {})
        if not r:
            continue
        g = grade_of(r["score"])
        if r["veto"]:
            rejected.append(dict(name=name, score=r["score"], veto=r["veto"],
                                 p250=r["p250"], dd=r["dd"]))
            continue
        if r["buy"]:
            picks.append(r)
        elif g == "watch":
            watch.append(r)
        elif g == "note":
            notes.append(r)

    # 连续性：回看 15 个交易日，统计"连续达标天数"，用于区分首次触发 / 已经在池里
    hist_scores = {}
    for name, b in boards.items():
        n = len(b["close"])
        seq = []
        for k in range(0, 16):
            i = n - 1 - k
            r = evaluate(b, flows_all.get(name) or {}, i)
            seq.append(bool(r and r["buy"]))
        streak = 0
        for hit in seq:
            if not hit:
                break
            streak += 1
        hist_scores[name] = streak

    for r in picks:
        r["streak"] = hist_scores.get(r["name"], 1)
        r["spark"] = spark(boards[r["name"]]["close"])
        r["why"] = reasons(r)

    picks.sort(key=lambda x: (-x["score"], -x["rr"]))
    watch.sort(key=lambda x: -x["score"])
    notes.sort(key=lambda x: -x["score"])
    picks, watch, notes = dedup(picks), dedup(watch), dedup(notes)

    out = dict(
        date=day, generated=now_bjt().strftime("%Y-%m-%d %H:%M"),
        fresh=fresh,
        params={k: v for k, v in P.items()},
        stats=dict(universe=len(boards), evaluated=len(boards) - lag_boards, rejected=len(rejected), buy=len(picks),
                   watch=len(watch), note=len(notes), today=sum(1 for r in boards.values() if False)),
        picks=[dict(slim(r), why=r["why"]) for r in picks[:10]],
        watch=[slim(r) for r in watch[:14]],
        notes=[slim(r) for r in notes[:8]],
        rejectedSample=[dict(name=x["name"], score=x["score"], veto=x["veto"]) for x in rejected[:12]],
    )
    if backtest:
        out["backtest"] = run_backtest(boards, flows_all)

    for f in (OUT_JSON, OUT_JS):
        with io.open(f, "w", encoding="utf-8") as fh:
            if f.endswith(".js"):
                fh.write("window.BOTTOM=" + json.dumps(out, ensure_ascii=False, separators=(",", ":")) + ";")
            else:
                json.dump(out, fh, ensure_ascii=False, indent=1)

    print(f"date={day} buy={len(picks)} watch={len(watch)} note={len(notes)} rejected={len(rejected)}")
    for r in picks[:10]:
        print(f"  BUY {r['name']:<8} {r['score']:>3} dd{r['dd']:>5.1f} p250{r['p250']:>3} "
              f"r10{r['r10']:>5.1f} lift{r['lift']:>4.1f} 连续{r['streak']}")
    for r in watch[:6]:
        print(f"  WATCH {r['name']:<8} {r['score']:>3} p250{r['p250']:>3}")


# ---------------- 回测 ----------------
def run_backtest(boards, flows_all, horizons=(5, 10, 20), use_flow=False):
    dates_ref = max(boards.values(), key=lambda b: len(b["date"]))["date"]
    max_len = len(dates_ref)
    triggers = []
    last_seen = {}
    base_pool = {h: [] for h in horizons}

    for name, b in boards.items():
        n = len(b["date"])
        if n < P["min_bars"] + 30:
            continue
        flows = flows_all.get(name) or {} if use_flow else {}
        prev = False
        for i in range(n - 300, n - max(horizons)):
            if i < P["min_bars"]:
                continue
            r = evaluate(b, flows, i)
            if not r:
                continue
            ps = (r["A"] + r["B"] + r["C"]) / 90 * 100
            hit = (not r["veto"]) and r["brk20"] and ps >= P["buy_score"]
            if hit and not prev:
                base_nm = re.sub(r"[ⅡⅢⅣ]+$", "", name)
                if base_nm not in last_seen or i - last_seen[base_nm] >= 20:
                    last_seen[base_nm] = i
                    row = dict(name=name, date=b["date"][i], score=round(ps, 1))
                    for h in horizons:
                        row[f"r{h}"] = round((b["close"][i + h] / b["close"][i] - 1) * 100, 2)
                    triggers.append(row)
            prev = hit
        # 基准池：同一板块全期远期收益
        for i in range(n - 300, n - max(horizons)):
            if i < P["min_bars"]:
                continue
            for h in horizons:
                base_pool[h].append(b["close"][i + h] / b["close"][i] - 1)

    base = {}
    for h in horizons:
        arr = sorted(base_pool[h])
        base[h] = arr[len(arr) // 2] if arr else 0

    by_h = []
    for h in horizons:
        vals = [t[f"r{h}"] / 100 for t in triggers]
        if not vals:
            by_h.append(dict(h=h, n=0)); continue
        by_h.append(dict(h=h, n=len(vals),
                         avg=round(sum(vals) / len(vals) * 100, 2),
                         med=round(sorted(vals)[len(vals) // 2] * 100, 2),
                         win=round(sum(1 for v in vals if v > 0) / len(vals) * 100, 1),
                         beat=round(sum(1 for v in vals if v > base[h]) / len(vals) * 100, 1),
                         base=round(base[h] * 100, 2)))

    triggers.sort(key=lambda t: t["date"], reverse=True)
    return dict(period=dict(frm=dates_ref[-300] if max_len > 300 else dates_ref[0], to=dates_ref[-1]),
                triggers=len(triggers), by_h=by_h,
                recent=[dict(name=t["name"], date=t["date"], score=t["score"],
                             r5=t.get("r5"), r10=t.get("r10"), r20=t.get("r20"))
                        for t in triggers[:40]])


if __name__ == "__main__":
    main(backtest="--backtest" in sys.argv)
