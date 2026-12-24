# -*- coding: utf-8 -*-
"""回补沪深两市 ETF 每日份额（一级市场申赎口径）

数据源：
  上交所 ETF规模  query.sse.com.cn  sqlId=COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L  (TOT_VOL 单位：万份)
  深交所 ETF规模  szse.cn/api/report/ShowReport  CATALOGID=scsj_fund_jjgm  (基金规模(份)，xlsx 一次取区间)

输出：data/etf_share_hist.json
  { "dates": ["2026-09-01", ...],
    "meta": { "510300": {"name": "300ETF", "mkt": "sh"} },
    "shares": { "510300": {"2026-09-01": 2411958.77, ...} }   # 单位：万份（沪）/万份（深，已换算）
"""
import json
import os
import re
import io
import sys
import time
import urllib.request
import zipfile

DATA = os.environ.get("FLOW_DATA_DIR") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
OUT = os.path.join(DATA, "etf_share_hist.json")

H_SSE = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.sse.com.cn/market/funddata/volumn/etfvolumn/"}
H_SZSE = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.szse.cn/market/fund/volume/etf/index.html"}

START = sys.argv[1] if len(sys.argv) > 1 else "2026-09-01"
END = sys.argv[2] if len(sys.argv) > 2 else time.strftime("%Y-%m-%d")


def get(url, headers, timeout=40):
    req = urllib.request.Request(url, headers=headers)
    return urllib.request.urlopen(req, timeout=timeout).read()


def trading_days(start, end):
    """用腾讯上证指数日线取交易日（可靠、不被墙）；失败返回空列表，由主流程降级跳过"""
    u = ("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh000001,day,"
         f"{start},{end},320,qfq")
    try:
        j = json.loads(get(u, {"User-Agent": "Mozilla/5.0"}, 20).decode("utf-8"))
        d = j["data"]["sh000001"]
        k = d.get("qfqday") or d.get("day") or []
        return [row[0] for row in k if start <= row[0] <= end]
    except Exception as e:
        print("trading_days fail:", repr(e)[:120])
        return []


def fetch_sse(date):
    u = ("https://query.sse.com.cn/commonQuery.do?isPagination=true&pageHelp.pageSize=1000"
         "&pageHelp.pageNo=1&pageHelp.beginPage=1&pageHelp.cacheSize=1&pageHelp.endPage=1"
         "&sqlId=COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L&STAT_DATE=" + date)
    j = json.loads(get(u, H_SSE, 30).decode("utf-8", "ignore"))
    rows = ((j.get("pageHelp") or {}).get("data")) or []
    out = {}
    for r in rows:
        code = str(r.get("SEC_CODE") or "").strip()
        if not code:
            continue
        try:
            vol = float(str(r.get("TOT_VOL") or "0").replace(",", ""))
        except ValueError:
            continue
        if vol > 0:
            out[code] = vol  # 万份
    return out


def fetch_szse(start, end):
    u = ("https://www.szse.cn/api/report/ShowReport?SHOWTYPE=xlsx&CATALOGID=scsj_fund_jjgm"
         f"&jjlb=ETF&txtStart={start}&txtEnd={end}")
    b = get(u, H_SZSE, 120)
    z = zipfile.ZipFile(io.BytesIO(b))
    sh = z.read("xl/worksheets/sheet1.xml").decode("utf-8", "ignore")
    rows = {}
    for m in re.finditer(r"<row[^>]*>(.*?)</row>", sh, re.S):
        cells = re.findall(r"<c [^>]*>(.*?)</c>", m.group(1), re.S)
        vals = []
        for c in cells:
            t = re.search(r"<t[^>]*>(.*?)</t>", c, re.S)
            vals.append(t.group(1).strip() if t else "")
        if len(vals) < 4 or not re.match(r"^\d{4}-\d{2}-\d{2}$", vals[0]):
            continue
        date, code, name, size = vals[0], vals[1], vals[2], vals[3]
        try:
            shares = float(size.replace(",", ""))
        except ValueError:
            continue
        if shares <= 0:
            continue
        rows.setdefault(code, {})["__name__"] = name
        rows[code][date] = shares / 1e4  # 份 -> 万份
    return rows


def main():
    days = trading_days(START, END)
    if not days:
        print("no trading days")
        return
    print(f"trading days {len(days)}: {days[0]} .. {days[-1]}")

    meta, shares = {}, {}

    # 深交所：一次拿区间
    try:
        sz = fetch_szse(days[0], days[-1])
        for code, rec in sz.items():
            nm = rec.pop("__name__", "")
            meta[code] = {"name": nm, "mkt": "sz"}
            shares[code] = {d: v for d, v in rec.items() if d in days}
        print(f"szse codes={len(sz)}")
    except Exception as e:
        print("szse FAIL", repr(e)[:120])

    # 上交所：按日循环
    ok = 0
    for i, d in enumerate(days):
        try:
            r = fetch_sse(d)
            for code, v in r.items():
                meta.setdefault(code, {"name": "", "mkt": "sh"})
                shares.setdefault(code, {})[d] = v
            ok += 1
        except Exception as e:
            print(f"sse {d} FAIL {repr(e)[:80]}")
        if i % 10 == 9:
            print(f"  sse {i+1}/{len(days)}")
        time.sleep(0.35)

    if os.path.exists(OUT):
        try:
            old = json.load(open(OUT, encoding="utf-8"))
            for code, series in (old.get("shares") or {}).items():
                shares.setdefault(code, {})
                for d, v in series.items():
                    shares[code].setdefault(d, v)
            for code, m in (old.get("meta") or {}).items():
                meta.setdefault(code, m)
        except Exception:
            pass

    dates = sorted({d for s in shares.values() for d in s})
    json.dump({"dates": dates, "meta": meta, "shares": shares}, open(OUT, "w", encoding="utf-8"),
              ensure_ascii=False)
    print(f"done sse_days={ok} codes={len(shares)} dates={len(dates)} -> {OUT}")
    for c in ("510300", "159919", "518880"):
        s = shares.get(c, {})
        ks = sorted(s)[-2:]
        print(" ", c, meta.get(c, {}).get("name"), [(k, round(s[k] / 1e4, 2)) for k in ks])


if __name__ == "__main__":
    main()
