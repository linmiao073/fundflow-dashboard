# -*- coding: utf-8 -*-
"""
无人值守兜底：取宽基/大小盘指数涨跌幅，落盘 data/index_market.json。

背景：
- Wind Alice 连接器只能在 agent 运行时调用，计划任务/云端跑不了；本脚本走公开 HTTPS。
- 主源东财延时行情；东财被限流/封锁时回退腾讯行情 qt.gtimg.cn。
- 万得全A(881001.WI) 无公开 secid，其涨跌家数取 breadth.json，pct 置 null。
- 与 emit_wind_index.py 产出同构；export_data.py 只按 code 读 pct 做剪刀差判定。
"""
import json, os, urllib.request, datetime

DATA_DIR = os.environ.get("FLOW_DATA_DIR") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "data")
OUT = os.path.join(DATA_DIR, "index_market.json")

# secid -> (code, name, 腾讯代码)
SEC = [
    ("1.000016", "000016.SH", "上证50", "sh000016"),
    ("1.000300", "000300.SH", "沪深300", "sh000300"),
    ("1.000852", "000852.SH", "中证1000", "sh000852"),
    ("0.399006", "399006.SZ", "创业板指", "sz399006"),
]
HEAD = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}


def _num(x):
    try:
        return round(float(x), 2)
    except (TypeError, ValueError):
        return None


def fetch_em():
    secids = ",".join(s for s, _, _, _ in SEC)
    url = ("https://push2delay.eastmoney.com/api/qt/ulist.np/get?fltt=2&invt=2"
           "&secids=%s&fields=f12,f14,f3" % secids)
    req = urllib.request.Request(url, headers=HEAD)
    with urllib.request.urlopen(req, timeout=12) as r:
        d = json.loads(r.read().decode("utf-8", "ignore"))
    out = {}
    for x in (d.get("data") or {}).get("diff") or []:
        out[x.get("f12")] = _num(x.get("f3"))
    return out


def fetch_tx():
    q = ",".join(t for _, _, _, t in SEC)
    req = urllib.request.Request("https://qt.gtimg.cn/q=" + q,
                                 headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=12) as r:
        text = r.read().decode("gbk", "ignore")
    out = {}
    for line in text.splitlines():
        if "=" not in line:
            continue
        sym = line.split("=")[0].strip().replace("v_", "")
        fields = line.split("~")
        if len(fields) > 32:
            out[sym] = _num(fields[32])
    # 还原成东财口径的 6 位代码
    res = {}
    for _, code, _, tx in SEC:
        res[code.split(".")[0]] = out.get(tx)
    return res


def main():
    src, src_label, pct = "eastmoney-delay", "东财延时行情兜底（宽基涨跌）", {}
    try:
        pct = fetch_em()
        if not pct:
            raise ValueError("empty em")
    except Exception as e:
        print("em index fail, fallback tencent:", repr(e)[:120])
        try:
            pct = fetch_tx()
            src, src_label = "tencent-quote", "腾讯行情兜底（宽基涨跌）"
        except Exception as e2:
            print("tencent index fail too:", repr(e2)[:120])
            pct = {}

    items = []
    for sec, code, name, _ in SEC:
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
        "src": src,
        "srcLabel": src_label,
        "indices": items,
        "breadth": breadth,
    }
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("index_market(%s) items=%d breadth=%s" % (src, len(items), breadth))


if __name__ == "__main__":
    main()
