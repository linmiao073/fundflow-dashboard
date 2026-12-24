# -*- coding: utf-8 -*-
"""collect_breadth.py — 全市涨跌家数（按同花顺行业板块拆分）
来源：https://q.10jqka.com.cn/thshy/ 行业列表（分 2 页，共 90 个板块，含 涨跌幅/成交额/净流入/上涨家数/下跌家数/领涨股）
输出：data/breadth.json
校验：合计上涨+下跌 应接近全市场股票数（5000+），偏离过大则告警。
"""
import io, json, os, re, sys, time
import urllib.request

DATA = os.environ.get("FLOW_DATA_DIR") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "data")
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
     "Referer": "https://q.10jqka.com.cn/"}
PAGES = [
    "https://q.10jqka.com.cn/thshy/",
    "https://q.10jqka.com.cn/thshy/index/field/199112/order/desc/page/2/",
]


def fetch(url, tries=3):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=H)
            return urllib.request.urlopen(req, timeout=15).read().decode("gbk", "ignore")
        except Exception as e:
            last = e
            time.sleep(1.2 * (i + 1))
    raise last


def num(x):
    try:
        return float(x)
    except Exception:
        return None


boards = {}
for u in PAGES:
    html = fetch(u)
    tbl = re.search(r"<table[^>]*>.*?</table>", html, re.S)
    if not tbl:
        print("no table", u)
        continue
    for r in re.findall(r"<tr[^>]*>(.*?)</tr>", tbl.group(0), re.S):
        cells = [re.sub(r"<[^>]+>", "", c).replace("&nbsp;", " ").strip()
                 for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", r, re.S)]
        if len(cells) < 12 or not cells[0].isdigit():
            continue
        up, dn = num(cells[6]), num(cells[7])
        if up is None or dn is None:
            continue
        boards[cells[1]] = {
            "name": cells[1],
            "pct": num(cells[2]),
            "amount": num(cells[4]),
            "netflow": num(cells[5]),
            "up": int(up),
            "down": int(dn),
            "leader": cells[9],
            "leaderPct": num(cells[11]),
        }
    time.sleep(0.6)

bl = list(boards.values())
if not bl:
    sys.exit("no boards parsed")

up = sum(b["up"] for b in bl)
dn = sum(b["down"] for b in bl)
if up + dn < 3500:
    print("WARN coverage low: up+down=%d" % (up + dn))

out = {
    "date": time.strftime("%Y-%m-%d"),
    "generatedAt": time.strftime("%Y-%m-%d %H:%M:%S"),
    "up": up,
    "down": dn,
    "total": up + dn,
    "upRatio": round(up / (up + dn) * 100, 1) if (up + dn) else None,
    "boards": sorted(bl, key=lambda b: -b["up"]),
    "upBoards": sorted(bl, key=lambda b: -b["up"])[:12],
    "downBoards": sorted(bl, key=lambda b: b["up"] - b["down"])[:8],
    "source": "同花顺行业板块（90 个，2 页）；上涨家数按板块成分股统计，合计≈全市场",
}
with io.open(os.path.join(DATA, "breadth.json"), "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False)

print("ok", out["date"], "boards", len(bl), "up", up, "down", dn, "ratio", out["upRatio"])
for b in out["upBoards"][:8]:
    print("  %-10s up%3d dn%3d  %s%%  %s" % (b["name"], b["up"], b["down"], b["pct"], b["leader"]))
print("-- 最弱 --")
for b in out["downBoards"][:5]:
    print("  %-10s up%3d dn%3d  %s%%" % (b["name"], b["up"], b["down"], b["pct"]))
