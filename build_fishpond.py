# -*- coding: utf-8 -*-
"""养鱼池数据：新浪行业口径，选出活跃度前 20 的板块，并给出每板块最强 3 只个股。

产出:
  fundflow/fishpond.json  页面数据
  fundflow/fishpond.js    window.FISH = {...}（页面直接加载，避免 file:// 跨域）
  data/fishpond_history.json  每日板块涨幅快照（用于连涨天数）
"""
import json, os, re, time, urllib.request, urllib.parse, math, datetime

SITE = os.environ.get("SITE_DIR") or os.path.dirname(os.path.abspath(__file__))
_DATA = os.environ.get("FLOW_DATA_DIR") or os.path.join(
    r"C:\Users\game-netease\AppData\Roaming\LobsterAI\openclaw\state\workspace-stockexpert", "data")
HIST = os.path.join(_DATA, "fishpond_history.json")

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/144.0 Safari/537.36"
H = {"User-Agent": UA, "Referer": "https://finance.sina.com.cn/", "Accept": "*/*"}

# 展示名：把新浪行业名换成大众熟悉的叫法
DISPLAY = {
    "电子信息": "电子信息", "电子器件": "电子器件", "机械行业": "机械设备",
    "有色金属": "有色", "汽车制造": "汽车", "化工行业": "化工", "生物制药": "医药",
    "酿酒行业": "白酒 / 酿酒", "家电行业": "家电", "电力行业": "电力",
    "商业百货": "商业百货", "农林牧渔": "农业", "煤炭行业": "煤炭",
    "发电设备": "新能源设备", "交通运输": "交运", "仪器仪表": "仪器仪表",
    "食品行业": "食品饮料", "房地产": "地产", "纺织行业": "纺织",
    "电器行业": "电器", "建筑建材": "建筑建材", "酒店旅游": "旅游酒店",
    "传媒娱乐": "传媒", "钢铁行业": "钢铁", "医疗器械": "医疗器械",
    "金融行业": "大金融", "石油行业": "石油", "造纸行业": "造纸",
    "化纤行业": "化纤", "塑料制品": "塑料", "农药化肥": "农化",
    "玻璃行业": "玻璃", "水泥行业": "水泥", "环保行业": "环保",
    "供水供气": "公用事业", "公路桥梁": "公路", "开发区": "开发区",
    "物资外贸": "外贸", "综合行业": "综合", "其它行业": "其他",
    "印刷包装": "包装印刷", "家具行业": "家居", "陶瓷行业": "陶瓷",
    "摩托车": "摩托车", "船舶制造": "船舶", "飞机制造": "航空军工",
    "纺织机械": "纺机", "服装鞋类": "服装", "次新股": "次新股",
}

# 板块成分提示（让“细分方向”一眼可辨）
TAGS = {
    "电子信息": "软件·通信·算力", "电子器件": "元件·PCB·LED",
    "机械行业": "设备·工程机械", "有色金属": "铜铝·稀土·贵金属",
    "汽车制造": "整车·零部件", "家电行业": "白电·黑电·小家电",
    "商业百货": "零售·消费", "发电设备": "光伏·风电·电池",
    "生物制药": "化学药·生物药", "金融行业": "银行·券商·保险",
    "建筑建材": "施工·水泥·玻璃", "酒店旅游": "景区·酒店",
    "传媒娱乐": "影视·游戏·出版", "农林牧渔": "养殖·种植",
    "食品行业": "食品·饮料", "医疗器械": "器械·耗材",
    "电力行业": "火电·水电·绿电", "煤炭行业": "动力煤·焦煤",
    "交通运输": "航空·航运·物流", "仪器仪表": "仪表·检测",
}

# 白酒池：只取这些白酒标的（按名称白名单，避免啤酒/黄酒混入）
BAIJIU = {"贵州茅台", "五粮液", "泸州老窖", "山西汾酒", "洋河股份", "古井贡酒", "今世缘",
          "迎驾贡酒", "口子窖", "舍得酒业", "水井坊", "酒鬼酒", "老白干酒", "金徽酒",
          "伊力特", "金种子酒", "皇台酒业", "天佑德酒", "顺鑫农业", "岩石股份"}


def get(url, tries=3, enc="gbk"):
    last = None
    for i in range(tries):
        try:
            r = urllib.request.urlopen(urllib.request.Request(url, headers=H), timeout=20)
            return r.read().decode(enc, "ignore")
        except Exception as e:
            last = e
            time.sleep(1.0 + i)
    raise last


def fetch_industries():
    txt = get("http://vip.stock.finance.sina.com.cn/q/view/newSinaHy.php")
    s = txt[txt.find("{"):txt.rfind("}") + 1]
    raw = json.loads(s)
    out = []
    for k, v in raw.items():
        p = v.split(",")
        try:
            out.append({
                "node": p[0], "name": p[1], "count": int(p[2]),
                "pct": float(p[5]), "amount": float(p[7]) / 1e8,  # 亿元
            })
        except Exception:
            continue
    return out


def fetch_stocks(node, num=40):
    q = urllib.parse.urlencode({
        "page": 1, "num": num, "sort": "changepercent", "asc": 0,
        "node": node, "symbol": "", "_s_r_a": "page",
    })
    url = "http://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData?" + q
    arr = json.loads(get(url))
    out = []
    for x in arr:
        try:
            out.append({"code": x["code"], "name": x["name"],
                        "pct": float(x["changepercent"]), "amount": float(x["amount"]) / 1e8})
        except Exception:
            continue
    return out


def zscores(vals):
    if not vals:
        return [], []
    n = len(vals)
    mean = sum(vals) / n
    sd = (sum((v - mean) ** 2 for v in vals) / n) ** 0.5 or 1.0
    z = [(v - mean) / sd for v in vals]
    order = sorted(range(n), key=lambda i: vals[i])
    pct = [0.0] * n
    for rank, i in enumerate(order):
        pct[i] = rank / max(n - 1, 1)
    return z, pct


def strength(pct, act_pct):
    """0-100 强度：涨幅 + 活跃度分位"""
    p = math.tanh(pct / 2.0)
    a = (act_pct - 0.5) * 2
    return round(max(1, min(99, 50 + 30 * p + 20 * a)))


def main():
    inds = [x for x in fetch_industries() if x["node"] != "new_stock"]  # 剔除次新股
    amt = [x["amount"] for x in inds]
    pcts = [abs(x["pct"]) for x in inds]
    signed = [x["pct"] for x in inds]
    _, amt_pct = zscores(amt)
    _, pct_pct = zscores(pcts)
    _, dir_pct = zscores(signed)
    for i, x in enumerate(inds):
        # 活跃度（成交量为主，涨跌幅绝对值）用于展示
        x["act"] = 0.65 * amt_pct[i] + 0.35 * pct_pct[i]
        # 入池热度：成交额 60% + 涨跌幅方向 40%（下跌板块不会靠放量挤进前排）
        x["heat"] = 0.60 * amt_pct[i] + 0.40 * dir_pct[i]
    inds.sort(key=lambda x: -x["heat"])
    top = inds[:20]

    history = {}
    if os.path.exists(HIST):
        try:
            history = json.load(open(HIST, encoding="utf-8"))
        except Exception:
            history = {}
    today = datetime.date.today().isoformat()

    ponds = []
    for rank, b in enumerate(top, 1):
        err = None
        stocks = []
        try:
            stocks = fetch_stocks(b["node"])
        except Exception as e:
            err = "%s: %s" % (type(e).__name__, e)
        stocks = [s for s in stocks if "ST" not in s["name"].upper() and "退" not in s["name"]]
        if b["name"] == "酿酒行业":
            bj = [s for s in stocks if s["name"] in BAIJIU]
            if len(bj) >= 3:
                stocks = bj
                b["display"] = "白酒"
        fish = sorted(stocks, key=lambda s: -s["pct"])[:3]

        name = b.get("display") or DISPLAY.get(b["name"], b["name"])
        # 连涨天数
        hist = history.get(b["node"], {})
        streak = 0
        d = datetime.date.today() - datetime.timedelta(days=1)
        while True:
            v = hist.get(d.isoformat())
            if v is None or v <= 0:
                break
            streak += 1
            d -= datetime.timedelta(days=1)
        if b["pct"] > 0:
            streak += 1  # 含今日

        ponds.append({
            "rank": rank, "node": b["node"], "name": name, "raw": b["name"],
            "tag": TAGS.get(b["name"], ""),
            "pct": round(b["pct"], 2), "amount": round(b["amount"], 1),
            "act": round(b["act"] * 100, 1), "heat": round(b.get("heat", 0) * 100, 1),
            "score": strength(b["pct"], b["act"]),
            "streak": streak, "fish": fish, "error": err,
        })

    # 记录今日涨幅快照（用于连涨天数）
    for b in inds:
        history.setdefault(b["node"], {})[today] = round(b["pct"], 2)
    for node in history:
        if len(history[node]) > 60:
            keep = sorted(history[node])[-60:]
            history[node] = {k: history[node][k] for k in keep}
    os.makedirs(os.path.dirname(HIST), exist_ok=True)
    json.dump(history, open(HIST, "w", encoding="utf-8"), ensure_ascii=False, indent=0)

    data = {
        "date": today,
        "generatedAt": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "source": "新浪行业（49个）+ 板块内涨幅榜；入池热度=成交额分位×60%+涨跌幅方向分位×40%；活跃度另计",
        "total": sum(x["amount"] for x in inds),
        "up": sum(1 for x in inds if x["pct"] > 0),
        "down": sum(1 for x in inds if x["pct"] < 0),
        "ponds": ponds,
    }
    json.dump(data, open(os.path.join(SITE, "fishpond.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    with open(os.path.join(SITE, "fishpond.js"), "w", encoding="utf-8") as f:
        f.write("window.FISH=" + json.dumps(data, ensure_ascii=False) + ";\n")
    print("OK ponds=%d date=%s up=%d down=%d" % (len(ponds), today, data["up"], data["down"]))
    for p in ponds:
        fs = " / ".join("%s %+.2f%%" % (f["name"], f["pct"]) for f in p["fish"]) or "—"
        print("%2d %-12s %+6.2f%% %8.1f亿 score=%d streak=%d | %s" %
              (p["rank"], p["name"], p["pct"], p["amount"], p["score"], p["streak"], fs))


if __name__ == "__main__":
    main()
