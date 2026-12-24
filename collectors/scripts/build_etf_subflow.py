# -*- coding: utf-8 -*-
"""由 ETF 每日份额 + 收盘价 计算「净申购」并按 全A/宽基/行业/黄金 分组输出

净申购(亿元) = (份额_t - 份额_{t-1}) × 收盘价_t / 1e8
数据：data/etf_share_hist.json（沪深两所份额，万份）+ 腾讯日线（收盘价）
输出：project/fundflow/data/sub_flow.json
"""
import json
import os
import re
import time
import urllib.request

WS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.environ.get("FLOW_DATA_DIR") or os.path.join(WS, "data")
SITE = os.environ.get("SITE_DIR") or os.path.dirname(WS)
OUT = os.path.join(SITE, "data", "sub_flow.json")

H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/144.0"}

GROUPS = {
    "hs300": ["510300", "510310", "159919", "510330", "510350", "159925"],
    "broad": ["510300", "510310", "159919", "510330", "510050", "510500", "512100",
              "588000", "588080", "159915", "159949", "159952", "512050", "159352",
              "510880", "563300"],
    "industry": ["512480", "159995", "159516", "512880", "512800", "512010", "512660",
                 "515790", "512690", "512720", "515880", "512170", "512580", "515030",
                 "512400", "512980", "159869", "512200"],
    "gold": ["518880", "159934", "159937", "518800", "159562", "518680", "518850"],
}


def get(url, timeout=25):
    return urllib.request.urlopen(urllib.request.Request(url, headers=H), timeout=timeout).read()


def tencent_closes(code, days=60):
    sym = ("sh" if code.startswith(("5", "6")) else "sz") + code
    u = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={sym},day,,,{days},"
    try:
        j = json.loads(get(u).decode("utf-8", "ignore"))
        d = j["data"][sym]
        k = d.get("qfqday") or d.get("day") or []
        if k:
            return {row[0]: float(row[2]) for row in k}
    except Exception:
        pass
    # 兑底：新浪日线（腾讯被 WAF 封时用）
    try:
        u2 = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData"
              f"?symbol={sym}&scale=240&ma=no&datalen={days}")
        t = get(u2, {**H, "Referer": "https://finance.sina.com.cn/"}).decode("utf-8", "ignore")
        rows = json.loads(t)
        return {r["day"]: float(r["close"]) for r in rows if r.get("day")}
    except Exception:
        return {}


def main():
    hist_path = os.path.join(DATA, "etf_share_hist.json")
    if not os.path.exists(hist_path):
        print("WARN etf_share_hist.json 缺失（交易所源不可用），跳过净申购，沿用上次 sub_flow.json")
        return
    hist = json.load(open(hist_path, encoding="utf-8"))
    dates = hist["dates"]
    shares = hist["shares"]
    meta = hist["meta"]

    # 今日东财快照补充：名称/规模，并用于「全A 规模前N」
    snap = {}
    p = os.path.join(DATA, "etf_share_history.json")
    if os.path.exists(p):
        s = json.load(open(p, encoding="utf-8"))
        lastday = sorted(s.get("days", {}))[-1] if s.get("days") else None
        if lastday:
            for code, rec in s["days"][lastday].items():
                snap[code] = {"aum": rec.get("aum") or 0, "name": (s.get("meta", {}).get(code) or {}).get("name", "")}

    # 全A：股票型 ETF，按当前规模取前 N
    stock_codes = [c for c, m in snap.items() if (m.get("aum") or 0) > 0 and c in shares]
    stock_codes.sort(key=lambda c: -(snap[c]["aum"] or 0))
    top_n = [c for c in stock_codes[:80]]

    groups = dict(GROUPS)
    groups["all"] = top_n

    # 需要价格的代码
    need = set()
    for lst in groups.values():
        need.update(lst)
    need = [c for c in need if c in shares]

    closes, miss = {}, []
    for i, c in enumerate(need):
        px = tencent_closes(c, 80)
        if px:
            closes[c] = px
        else:
            miss.append(c)
        time.sleep(0.06)
    print(f"price ok={len(closes)} miss={miss}")

    def series_for(codes):
        rows = []
        prev = {}
        for d in dates:
            tot, n = 0.0, 0
            for c in codes:
                s = shares.get(c, {})
                px = (closes.get(c) or {}).get(d)
                cur = s.get(d)
                if cur is None or px is None:
                    continue
                pv = prev.get(c)
                if pv is not None:
                    tot += (cur - pv) * 1e4 * px / 1e8
                    n += 1
                prev[c] = cur
            rows.append({"d": d, "v": round(tot, 2) if n else None})
        cum, out = 0.0, []
        for r in rows:
            if r["v"] is not None:
                cum += r["v"]
            out.append({"d": r["d"], "v": r["v"], "cum": round(cum, 1)})
        return out

    tabs = []
    labels = {"all": "全A", "broad": "宽基", "industry": "行业", "gold": "黄金", "hs300": "沪深300"}
    for key in ["all", "broad", "industry", "gold", "hs300"]:
        codes = [c for c in groups[key] if c in shares and c in closes]
        if not codes:
            continue
        ser = series_for(codes)
        vals = [r["v"] for r in ser if r["v"] is not None]
        members = []
        for c in codes:
            s = shares.get(c, {})
            if len(s) < 2:
                continue
            ds = sorted(s)
            d1, d0 = ds[-1], ds[-2]
            px = (closes.get(c) or {}).get(d1)
            if px is None:
                continue
            v = (s[d1] - s[d0]) * 1e4 * px / 1e8
            members.append({
                "code": c,
                "name": (meta.get(c, {}) or {}).get("name") or (snap.get(c, {}) or {}).get("name", ""),
                "v": round(v, 2),
                "share": round(s[d1] / 1e4, 2),
                "dshare": round((s[d1] - s[d0]) / 1e4, 2),
            })
        members.sort(key=lambda x: -x["v"])
        tabs.append({
            "key": key,
            "name": labels[key],
            "today": vals[-1] if vals else None,
            "d5": round(sum(vals[-5:]), 1) if vals else None,
            "d20": round(sum(vals[-20:]), 1) if vals else None,
            "since": round(sum(vals), 1) if vals else None,
            "series": ser,
            "members": members[:12],
            "n": len(codes),
        })

    payload = {
        "dates": dates,
        "note": "净申购=份额变化×收盘价；份额为交易所T日规模（T+1早间确认），单位亿元",
        "tabs": tabs,
    }
    if not tabs:
        print("WARN no tabs (prices unavailable?), keep previous sub_flow.json")
        return
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(payload, open(OUT, "w", encoding="utf-8"), ensure_ascii=False)
    for t in tabs:
        print(f"{t['name']:>4} n={t['n']:>2} today={t['today']} d5={t['d5']} d20={t['d20']}")
    print("->", OUT)


if __name__ == "__main__":
    main()
