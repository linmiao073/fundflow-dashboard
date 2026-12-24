# -*- coding: utf-8 -*-
"""
无人值守兜底：从东财延时行情取宽基/大小盘指数涨跌幅，落盘 data/index_market.json。

背景：
- Wind Alice 连接器只能在 agent 运行时调用，计划任务里跑不了；本脚本走公开 HTTPS，
  供 update_site.ps1 无人值守链使用，口径为东财延时行情（收盘后即最终值）。
- 万得全A(881001.WI) 东财无对应 secid，其涨跌家数取 breadth.json，pct 置 null。
- 与 emit_wind_index.py 产出同构；export_data.py 只按 code 读 pct 做剪刀差判定。
"""
import json, os, urllib.request, datetime

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")
OUT = os.path.join(DATA_DIR, "index_market.json")

# secid -> (code, name)
SEC = [
    ("1.000016", "000016.SH", "上证50"),
    ("1.000300", "000300.SH", "沪深300"),
    ("1.000852", "000852.SH", "中证1000"),
    ("0.399006", "399006.SZ", "创业板指"),
]
HEAD = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}


def fetch_pct():
    secids = ",".join(s for s, _, _ in SEC)
    url = ("https://push2delay.eastmoney.com/api/qt/ulist.np/get?fltt=2&invt=2"
           "&secids=%s&fields=f12,f14,f3" % secids)
    req = urllib.request.Request(url, headers=HEAD)
    with urllib.request.urlopen(req, timeout=12) as r:
        d = json.loads(r.read().decode("utf-8", "ignore"))
    out = {}
    for x in (d.get("data") or {}).get("diff") or []:
        code = x.get("f12")
        pct = x.get("f3")
        try:
            out[code] = round(float(pct), 2)
        except (TypeError, ValueError):
            out[code] = None
    return out


def main():
    pct = fetch_pct()
    items = []
    for sec, code, name in SEC:
        em_code = code.split(".")[0]
        items.append({"code": code, "name": name, "pct": pct.get(em_code),
                      "up": None, "down": None, "flat": None})

    breadth = None
    br_path = os.path.join(DATA_DIR, "breadth.json")
    if os.path.exists(br_path):
        br = json.load(open(br_path, encoding="utf-8"))
        breadth = {"up": br.get("up"), "down": br.get("down"),
                   "flat": br.get("flat"), "pct": None}

    today = datetime.datetime.now().strftime("%Y-%m-%d")
    out = {
        "date": today,
        "dateRaw": today.replace("-", ""),
        "src": "eastmoney-delay",
        "srcLabel": "东财延时行情兜底（宽基涨跌）",
        "indices": items,
        "breadth": breadth,
    }
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("index_market(em) items=", len(items), "breadth=", breadth)


if __name__ == "__main__":
    main()
