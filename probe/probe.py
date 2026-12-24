#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""source-reachability probe — run inside GitHub Actions (overseas runner).

Records HTTP status / bytes / snippet for every external host the dashboard
collectors depend on, writes probe/result.json so we can decide which sources
are usable from a cloud runner without touching the site data.
"""
import json, os, time, platform, urllib.request, urllib.error, socket

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

SOURCES = [
    # —— A 链：题材 / 情绪 / 广度（已验证主用） ——
    ("ths_pool",      "https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool?page=1&limit=3&date=20261223", "https://data.10jqka.com.cn/"),
    ("ths_breadth",   "https://q.10jqka.com.cn/thshy/", "https://q.10jqka.com.cn/"),
    ("ths_concept",   "https://q.10jqka.com.cn/gn/index/field/199112/order/desc/page/1/ajax/1/", "https://q.10jqka.com.cn/gn/"),
    ("ths_hot",       "https://dq.10jqka.com.cn/fuyao/hot_list_data/out/hot_list/v1/plate?type=concept", "https://eq.10jqka.com.cn/"),
    ("ths_line_gn",   "https://d.10jqka.com.cn/v6/line/48_885333/01/last.js", "https://q.10jqka.com.cn/"),
    ("ths_line_ind",  "https://d.10jqka.com.cn/v6/line/48_881121/01/last.js", "https://q.10jqka.com.cn/"),
    # —— B 链：板块资金流 / 日K / ETF（待评估替代源） ——
    ("em_clist_d",    "https://push2delay.eastmoney.com/api/qt/clist/get?pn=1&pz=5&po=1&np=1&fltt=2&invt=2&fid=f3&fs=m:90+t:2&fields=f12,f14,f3,f6,f62", "https://quote.eastmoney.com/"),
    ("em_clist_p",    "https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=5&po=1&np=1&fltt=2&invt=2&fid=f3&fs=m:90+t:2&fields=f12,f14,f3,f6,f62", "https://quote.eastmoney.com/"),
    ("em_fflow_d",    "https://push2delay.eastmoney.com/api/qt/stock/fflow/daykline/get?lmt=1&klt=101&secid=90.BK0475&fields1=f1&fields2=f51,f52", "https://data.eastmoney.com/"),
    ("em_fflow_h",    "https://push2his.eastmoney.com/api/qt/stock/fflow/daykline/get?lmt=1&klt=101&secid=90.BK0475&fields1=f1&fields2=f51,f52", "https://data.eastmoney.com/"),
    ("em_kline_h",    "https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=90.BK0475&klt=101&fqt=1&lmt=2&end=20500101&fields1=f1&fields2=f51,f52,f53", "https://quote.eastmoney.com/"),
    ("em_etf_clist",  "https://push2delay.eastmoney.com/api/qt/clist/get?pn=1&pz=3&fs=b:MK0021&fields=f12,f14,f2,f20", "https://quote.eastmoney.com/"),
    ("em_push2ex",    "https://push2ex.eastmoney.com/getTopicZTPool?ut=7eea3edcaed734bea9cbfc24409ed989&dpt=wz.ztzt&Pageindex=0&pagesize=5", "https://quote.eastmoney.com/"),
    ("em_datacenter", "https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_DMSK_TS_STOCK&pageSize=1", "https://data.eastmoney.com/"),
    ("em_notice",     "https://np-anotice-stock.eastmoney.com/api/security/ann?sr=-1&page_size=5&page_index=1&ann_type=A&client_source=web", "https://data.eastmoney.com/"),
    ("tx_quote",      "https://qt.gtimg.cn/q=sh000016", "https://gu.qq.com/"),
    ("tx_kline",      "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh000016,day,,,2,", "https://gu.qq.com/"),
    ("sina_kline",    "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData?symbol=sh000016&scale=240&ma=no&datalen=2", "https://finance.sina.com.cn/"),
    ("sse_etf",       "https://query.sse.com.cn/commonQuery.do?isPagination=true&pageHelp.pageSize=2&sqlId=COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L&STAT_DATE=2026-12-23", "https://www.sse.com.cn/"),
    ("szse",          "https://www.szse.cn/api/report/ShowReport?SHOWTYPE=xlsx&CATALOGID=scsj_fund_jjgm", "https://www.szse.cn/"),
    ("sina_quote",    "https://hq.sinajs.cn/list=sh000016", "https://finance.sina.com.cn/"),
]


def probe(name, url, referer):
    rec = {"name": name, "url": url}
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Referer": referer,
        "Accept": "application/json, text/plain, */*",
    })
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=12) as r:
            body = r.read(4096)
            rec["status"] = r.status
            rec["bytes"] = len(body)
            rec["elapsed_ms"] = round((time.time() - t0) * 1000)
            rec["snippet"] = body[:160].decode("utf-8", "ignore").replace("\n", " ")
    except urllib.error.HTTPError as e:
        rec["status"] = e.code
        rec["elapsed_ms"] = round((time.time() - t0) * 1000)
        try:
            rec["snippet"] = e.read(200).decode("utf-8", "ignore").replace("\n", " ")
        except Exception:
            rec["snippet"] = ""
        rec["error"] = str(e)
    except Exception as e:
        rec["status"] = None
        rec["elapsed_ms"] = round((time.time() - t0) * 1000)
        rec["error"] = type(e).__name__ + ": " + str(e)
    return rec


def geo():
    try:
        with urllib.request.urlopen("https://ipinfo.io/json", timeout=8) as r:
            d = json.loads(r.read().decode("utf-8", "ignore"))
            return {k: d.get(k) for k in ("ip", "city", "region", "country", "org")}
    except Exception as e:
        return {"error": type(e).__name__ + ": " + str(e)}


def main():
    results = [probe(*s) for s in SOURCES]
    out = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
        "runner": platform.platform(),
        "geo": geo(),
        "results": results,
    }
    os.makedirs("probe", exist_ok=True)
    with open("probe/result.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    ok = [r["name"] for r in results if r.get("status") and 200 <= r["status"] < 400]
    bad = [r["name"] for r in results if not (r.get("status") and 200 <= r["status"] < 400)]
    print("OK  :", ", ".join(ok))
    print("FAIL:", ", ".join(bad))
    print("geo :", out["geo"])


if __name__ == "__main__":
    main()
