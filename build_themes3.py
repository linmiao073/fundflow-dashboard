# -*- coding: utf-8 -*-
"""题材引擎 v3：用「涨停原因原文 + 概念板块指数」识别真正的短线题材

为什么推倒重来
--------------
旧口径（theme_logic.py）靠"同花顺给个股打的概念标签"：一只票挂 5–7 个概念，
题材榜前排被同一批票刷满；而且候选池只有同花顺当日的 12 个热门概念，
池子外的题材（比如量子）永远进不来。

新口径两个独立证据源，交叉验证：
1. 文本层（市场语言）：每个交易日 50+ 只涨停股的"涨停原因"原文，
   按 + 切成题材词，统计"几家涨停提到它" —— 这是当天市场真实的共识说法，
   不是个股标签，也不需要预先定义题材池。
2. 指数层（真实走势）：同花顺概念板块指数的日线，给出该题材板块今天的
   涨幅、放量倍数、资金净流入占成交比、250 日价格位置。

再把说法归并成"题材族"（海南自贸港 + 海南自贸区 + 免税店 → 海南自贸），
族内涨停家数相加（不同个股不重复计），板块指标取族内最贴近的那条指数。

评分 100 = 涨停家数 28 + 高度 9 + 板块涨幅 13 + 放量 13 + 资金 11 + 人气 13 + 持续性 13
位置不进总分，只用来判阶段（底部启动 / 主升发酵 / 高位滞涨），避免"越涨越靠前"。

v3.1 复检修正（依据 THEME_AUDIT.md）：
- 无对应指数时指数层三项分归零，不再白送 15 分中位兜底；
- 国企改革只收中央口径（央企/中字头/国企改革），地方 xx国资 降为背景属性不进榜；
- 新增 安全/信创 族；昇腾/鲲鹏/盘古/欧拉 归算力；核电归电力；
- 族名回退再匹配一次板块指数；人气榜取族内名次最靠前的那条；
- 硬替身 ALIAS 删除（缺失指数就留空，不硬挂近邻板块）；
- 动作前缀（收购/参股/投资…）先剥离，后缀再归族；
- 持续性（前一交易日同族家数）进入评分，不再只写进文案。
"""
import io
import json
import os
import re
from datetime import datetime

DATA = os.environ.get("FLOW_DATA_DIR") or os.path.join(
    r"C:\Users\game-netease\AppData\Roaming\LobsterAI\openclaw\state\workspace-stockexpert", "data")
SITE = os.path.dirname(os.path.abspath(__file__))

CONCEPT = os.path.join(DATA, "ths_concepts.json")
HOT = os.path.join(DATA, "ths_hot_plate.json")

# 题材族：按顺序匹配，命中即归族（族名, 关键词, 是否防御组）
FAMILY = [
    ("海南自贸", ("海南", "自贸", "免税", "赛马", "离岛"), False),
    ("安全/信创", ("网络安全", "数据安全", "数据要素", "数据确权", "数字身份", "密码", "鸿蒙", "信创", "AI安全",
                "国产操作系统", "麒麟软件", "国产CPU", "托管安全服务"), False),
    ("量子科技", ("量子", "抗量子", "后量子", "量子SIM"), False),
    ("人形机器人", ("机器人", "减速器", "灵巧手", "丝杠", "关节", "电子皮肤", "零部件", "空心杯电机",
                "谐波", "轴承", "伺服", "具身智能"), False),
    ("算力/AIDC", ("算力", "数据中心", "AIDC", "东数西算", "液冷", "光模块", "CPO", "服务器",
                  "昇腾", "鲲鹏", "盘古", "欧拉", "阿里云", "光器件", "硅光", "铌酸锂", "智算", "智算云"), False),
    ("半导体", ("半导体", "芯片", "存储", "光刻", "晶圆", "EDA", "碳化硅", "衬底", "键合", "封装基板",
              "混合键合", "Chiplet"), False),
    ("商业航天", ("商业航天", "卫星", "航天", "火箭"), False),
    ("可控核聚变", ("核聚变",), False),
    ("电力/电网", ("电力", "电网", "特高压", "虚拟电厂", "抽水蓄能", "发电", "核电"), False),
    ("电池/储能", ("固态电池", "钠电", "锂电", "电池", "储能", "换电"), False),
    ("医药", ("医药", "创新药", "减肥药", "CRO", "疫苗", "医疗", "制药", "重组蛋白", "合成生物",
            "原料药", "体外诊断", "细胞免疫", "生物试剂", "ADC", "CDMO", "mRNA"), False),
    ("AI应用", ("AI", "人工智能", "大模型", "多模态", "智能体", "语料", "DeepSeek", "Token"), False),
    ("稀土永磁", ("稀土", "永磁", "磁材"), False),
    ("贵金属", ("黄金", "白银", "贵金属"), False),
    ("军工", ("军工", "国防", "航母", "兵装", "航空发动机"), False),
    ("光伏", ("光伏", "钙钛矿", "HJT", "TOPCON", "BC电池", "硅料", "BIPV", "幕墙"), False),
    ("冰雪旅游", ("冰雪", "旅游", "景区", "酒店", "餐饮", "文旅"), False),
    ("消费电子", ("消费电子", "苹果", "AI眼镜", "折叠屏", "耳机"), False),
    ("低空经济", ("低空", "飞行汽车", "eVTOL", "无人机", "Robotaxi", "无人驾驶"), False),
    ("并购重组", ("重组", "并购", "股权转让", "借壳", "实控人变更"), False),
    ("有色金属", ("铜", "铝", "锌", "镍", "钴", "锂矿", "小金属", "锑"), False),
    ("化工", ("化工", "磷", "氟", "氯碱", "草甘膦", "草铵膦", "除草剂", "钛白粉", "有机硅",
             "丙烯酸", "染料", "百草枯", "吡啶"), False),
    ("机器人其他", ("工业母机", "机床", "工程机械"), False),
    ("国企改革", ("央企", "中字头", "国企改革"), False),
    # 防御组：高股息/红利，不参与成长题材主榜排序，单独成组展示
    ("高股息/红利", ("高股息", "红利", "股息", "分红", "高股息率", "央企红利", "破净"), True),
]

# 族内排除：命中关键词但属于这些子串的票不计入该族（边缘 / 跨行业）
EXCLUDE = {
    # LED 封装、洁净室工程、IT 集采、装饰装修、植物/工程照明都不是半导体故事
    "半导体": ("LED", "洁净室", "集采", "工程", "装饰", "装修", "照明"),
    # 抗量子/后量子密码属量子科技，不进安全/信创
    "安全/信创": ("量子",),
    "并购重组": ("蛋白",),
}

# 只是指数成分 / 交易机制 / 治理属性 / 名字梗，不是题材
BLACK = ("同花顺漂亮100", "同花顺中特估100", "同花顺出海50", "同花顺果指数", "同花顺新质50",
         "中国AI 50", "新股与次新股", "注册制次新股", "科创次新股", "ST板块", "举牌",
         "证金持股", "国家大基金持股", "参股券商", "参股保险", "参股银行", "摘帽",
         "2026三季报预增", "资金流", "融资融券", "沪股通", "深股通", "国资云",
         "“羊”字辈", "羊字辈")

# 纯动作 / 公司事件，没有题材含义，且没被 FAMILY 命中的一律丢掉
JUNK = re.compile(r"^(拟)?(出售|转让|剥离|计提|商誉|增资|终止|延期|澄清|异动|诉讼|仲裁|质押|"
                  r"解禁|减持|增持|回购|中标|签约|设立|投产|扩产|涨价|提价|聘任|辞职|变更|"
                  r"回复|问询|停牌|复牌|担保|借款|授信|发行|配股|定增|可转债|分红|送转|"
                  r"收购|参股|投资|合资|合作|战略|渠道|出口|内销|外销|产能|订单|合同|专利|研发|"
                  r"业绩|预增|预盈|扭亏|暴涨|大跌|超跌|反弹|低价|小盘|换手|一字|"
                  r"控股股东|回购注销|无偿划转)")

# 动作前缀剥离后，后缀再交 FAMILY 匹配
STRIP = re.compile(r"^(拟)?(收购|参股|投资|中标|订单|合作|出口|外销|设立|合资|入股|获批|通过|发布|推出)")

# 治理属性词：地方国资 / 央企等只是叠加属性，不是买入逻辑，不进题材榜
BACKGROUND = re.compile(r"(国资|央企|中字头|国企改革|国资云)$")

# 说法 → 对应板块名（仅保留真正同口径的；缺失指数就留空，不硬替近邻板块）
ALIAS = {
    "算力": "算力租赁", "东数西算": "算力租赁", "液冷": "算力租赁",
    "量子": "量子科技", "量子通信": "量子科技", "量子计算": "量子科技",
    "机器人": "人形机器人", "减速器": "减速器",
    "稀土": "稀土永磁", "军工": "军工信息化", "核聚变": "可控核聚变",
    "黄金": "黄金概念", "白银": "黄金概念", "光刻机": "光刻机",
    "商业航天": "商业航天", "卫星": "商业航天", "卫星互联网": "商业航天",
    "AI应用": "多模态AI", "大模型": "ChatGPT概念", "多模态": "多模态AI",
    "人工智能": "人工智能", "芯片": "芯片概念",
    "冰雪旅游": "冰雪产业", "旅游": "旅游概念", "免税店": "免税店", "白酒": "白酒概念",
}


# 产业链环节：族 → [(环节名, 环节关键词)]，按原因说法归到环节，输出环节分布
LINKS = {
    "人形机器人": [
        ("减速器/传动", ("减速器", "丝杠", "谐波", "轴承", "关节", "传动", "皮带")),
        ("电机", ("电机", "空心杯", "伺服")),
        ("感知/交互", ("视觉", "传感", "皮肤", "手套", "柔性")),
        ("本体/集成", ("机器人", "零部件", "系统集成", "本体")),
    ],
    "半导体": [
        ("设备", ("设备", "光刻", "磨床", "钻针", "清洗")),
        ("存储", ("存储", "内存", "DRAM", "NAND")),
        ("材料/衬底", ("衬底", "材料", "碳化硅", "磨抛", "硅片")),
        ("封装/键合", ("封装", "键合", "基板", "Chiplet", "混合键合")),
        ("芯片设计/制造", ("芯片", "晶圆", "EDA", "IC")),
    ],
    "算力/AIDC": [
        ("服务器/算力", ("服务器", "算力", "昇腾", "鲲鹏", "智算", "CPU", "存储设备")),
        ("光模块/光器件", ("光模块", "光器件", "硅光", "铌酸锂", "CPO", "光纤", "光缆")),
        ("液冷/基础设施", ("液冷", "数据中心", "AIDC", "电源", "运维")),
    ],
    "AI应用": [
        ("大模型/Agent", ("大模型", "智能体", "Agent", "DeepSeek", "Token", "语料")),
        ("AI内容/营销", ("营销", "影视", "漫剧", "短剧", "IP", "出版", "综艺")),
        ("AI+行业", ("医疗", "制药", "金融", "靶点", "教育", "政务", "专网")),
    ],
    "医药": [
        ("创新药/BD", ("创新药", "ADC", "靶点", "ADC CDMO", "品种")),
        ("CXO/原料", ("CRO", "CDMO", "原料药", "试剂", "mRNA", "酶")),
        ("生物制品", ("疫苗", "重组蛋白", "合成生物", "细胞免疫", "体外诊断")),
    ],
}


def chain_of(fam, words):
    """把族内原因说法归到产业链环节，返回 [(环节, 家数)]，未匹配记『其他』。"""
    links = LINKS.get(fam)
    if not links:
        return []
    agg = {}
    for w, n in words:
        placed = False
        for link, kws in links:
            if any(k in w for k in kws):
                agg[link] = agg.get(link, 0) + n
                placed = True
                break
        if not placed:
            agg["其他"] = agg.get("其他", 0) + n
    return [dict(link=k, n=v) for k, v in sorted(agg.items(), key=lambda kv: -kv[1])]


def load_json(p):
    if not os.path.exists(p):
        return None
    return json.load(io.open(p, encoding="utf-8"))


def clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))


def _kw_hit(k, w):
    """整词优先：缩写/代码类关键词按边界整词匹配，中文按子串匹配（中文无空格分词）。"""
    if k == w:
        return True
    if re.fullmatch(r"[A-Za-z0-9.]+", k):
        return re.search(r"(?<![A-Za-z0-9])" + re.escape(k) + r"(?![A-Za-z0-9])", w, re.I) is not None
    return k in w


# 族名 → 是否防御组
FAMILY_DEFENSE = {nm: d for nm, _, d in FAMILY}


def family_of(word):
    for nm, kws, _ in FAMILY:
        if any(_kw_hit(k, word) for k in kws):
            ex = EXCLUDE.get(nm)
            if ex and any(x in word for x in ex):
                continue
            return nm
    return None


def is_junk(w):
    if JUNK.match(w):
        return True
    if BACKGROUND.search(w):
        return True
    if "羊" in w and "字辈" in w:
        return True
    return False


class Board:
    def __init__(self, it):
        self.code = it["code"]
        self.name = it["name"]
        self.close = [float(x) for x in it["close"]]
        self.amount = [float(x or 0) for x in (it.get("amount") or [0] * len(self.close))]
        self.date = it["date"]
        self.pct = [float(x or 0) for x in (it.get("pct") or [0] * len(self.close))]
        self.netflow = it.get("netflow")
        self.upN = it.get("upN")

    def vol_ratio(self, n=20):
        if len(self.amount) < n + 2:
            return 1.0
        base = sum(self.amount[-n - 1:-1]) / n
        return round(self.amount[-1] / base, 2) if base else 1.0

    def pos(self, n=250):
        w = self.close[-n:]
        lo, hi = min(w), max(w)
        return round((self.close[-1] - lo) / (hi - lo), 3) if hi > lo else 0.5

    def ret(self, n):
        if len(self.close) <= n:
            return 0.0
        return round((self.close[-1] / self.close[-n - 1] - 1) * 100, 2)

    def flow_ratio(self):
        if self.netflow is None or not self.amount[-1]:
            return None
        return round(self.netflow / (self.amount[-1] / 1e8), 4)

    def rrg(self, bench, n=20, m=5):
        """RRG 相对强弱：RS 比值（相对全板块等权基准的 20 日中位）+ 近 5 日动量。
        四象限：领先(强且升) / 改善(弱但升) / 滞后(弱且降) / 走弱(强但降)。"""
        c, b = self.close, bench
        if len(c) < n + 2 or len(b) < n + 2:
            return None
        rs = [c[i] / b[i] for i in range(len(c) - n, len(c)) if b[i]]
        if len(rs) < n:
            return None
        base = sum(rs) / len(rs)
        ratio = rs[-1] / base if base else 1.0
        mom = (rs[-1] / rs[-1 - m] - 1) if len(rs) > m and rs[-1 - m] else 0.0
        if ratio >= 1 and mom >= 0:
            q = "领先"
        elif ratio < 1 and mom >= 0:
            q = "改善"
        elif ratio < 1 and mom < 0:
            q = "滞后"
        else:
            q = "走弱"
        return dict(q=q, rs=round(ratio, 3), mom=round(mom * 100, 1))


def pick_board(word, boards, names):
    w = word.strip()
    for key in (w, ALIAS.get(w), re.sub(r"[（(].*?[)）]", "", w)):
        if key and key in boards:
            return boards[key]
    best = None
    for nm in names:
        base = re.sub(r"(概念|概念股|板块|产业)$", "", nm)
        if len(base) < 3:
            continue
        if (base in w) or (w in base and len(w) >= 3):
            if best is None or len(base) > len(re.sub(r"(概念|概念股|板块|产业)$", "", best.name)):
                best = boards[nm]
    return best


def build():
    cd = load_json(CONCEPT)
    if not cd:
        raise SystemExit("缺少 ths_concepts.json，先跑 node scripts\\fetch_ths_concepts.js")
    date = cd["date"]
    ymd = date.replace("-", "")
    zr = load_json(os.path.join(DATA, "zt_reason_%s.json" % ymd)) or {}
    zt = load_json(os.path.join(DATA, "zt_ths_%s.json" % ymd)) or {}
    hot = load_json(HOT) or {"items": []}

    boards, names = {}, []
    for it in cd["items"]:
        b = Board(it)
        if len(b.close) >= 30:
            boards[b.name] = b
            names.append(b.name)
    names.sort(key=len, reverse=True)

    # RRG 基准：全部概念指数等权平均收盘（逐日对齐）
    _maxlen = max((len(b.close) for b in boards.values()), default=0)
    bench = []
    for i in range(_maxlen):
        vals = [b.close[i] for b in boards.values() if len(b.close) > i and b.close[i]]
        bench.append(sum(vals) / len(vals) if vals else 0.0)

    words = zr.get("words") or []
    rows = zt.get("rows") or []

    # 个股风险扫描结果（fetch_risk.js 产出：公告标题口径）
    risk = load_json(os.path.join(DATA, "risk_%s.json" % ymd)) or {}
    risk_map = {it["code"]: it for it in risk.get("items", [])}

    def risk_of(code):
        it = risk_map.get(code)
        if not it:
            return None
        return dict(level=it["level"], note=it["note"],
                    tags=[dict(tag=t["tag"], date=t["date"], title=t.get("title", ""), count=t.get("count", 1))
                          for t in it["tags"]])

    # 前 5 个交易日的说法，用于"是否新冒头 / 昨日几家"
    prev_days = []
    for f in sorted(os.listdir(DATA)):
        m = re.match(r"zt_reason_(\d{8})\.json$", f)
        if m and m.group(1) < ymd:
            j = load_json(os.path.join(DATA, f))
            if j:
                prev_days.append(j)
    prev_days = prev_days[-5:]
    prev_n = {}
    prev_fam = {}
    for j in prev_days:
        for w in (j.get("words") or [])[:40]:
            prev_n[w["w"]] = w["n"]
            fm = family_of(w["w"])
            if fm:
                prev_fam.setdefault(fm, []).append((j["date"], w["n"]))

    hotmap = {}
    for i, p in enumerate(hot.get("items") or []):
        hotmap[p["name"]] = dict(rank=i + 1, tag=p.get("tag") or "", hotTag=p.get("hotTag") or "")

    by_word = {}
    for r in rows:
        for s in (r.get("reason") or "").replace("，", "+").split("+"):
            s = s.strip()
            if s:
                by_word.setdefault(s, []).append(r)

    # ---------- 族级聚合 ----------
    fams = {}
    for w in words:
        nm, n = w["w"], w["n"]
        if any(b in nm for b in BLACK):
            continue
        fam = family_of(nm)
        if fam is None:
            ms = STRIP.match(nm)
            if ms:
                fam = family_of(nm[ms.end():])
        if fam is None and is_junk(nm):
            continue
        key = fam or nm
        rec = fams.setdefault(key, dict(name=key, family=bool(fam),
                                       defense=FAMILY_DEFENSE.get(fam, False),
                                       sub={}, codes=set(), maxLbc=1, cands=[], tags=set()))
        rec["sub"][nm] = rec["sub"].get(nm, 0) + n
        for s in by_word.get(nm, []):
            rec["codes"].add(s.get("code"))
            rec["maxLbc"] = max(rec["maxLbc"], s.get("lbc") or 1)
        rec["cands"].append(nm)

    # 族内没有涨停点名、但板块自己放量大涨的，也补一条（避免"板块涨、个股没板"漏掉）
    for nm in names:
        b = boards[nm]
        if len(b.pct) < 3 or any(b in nm for b in BLACK):
            continue
        if b.pct[-1] < 2.2 or b.vol_ratio() < 1.25:
            continue
        fam = family_of(nm)
        key = fam or nm
        rec = fams.setdefault(key, dict(name=key, family=bool(fam),
                                       defense=FAMILY_DEFENSE.get(fam, False),
                                       sub={}, codes=set(), maxLbc=1, cands=[], tags=set()))
        rec["tags"].add(nm)
        if nm not in rec["sub"]:
            rec["sub"][nm] = 0
            rec["cands"].append(nm)

    out = []
    for key, rec in fams.items():
        # 族内选一条最能代表今天的板块：优先有涨停点名的，其次涨幅最大的；
        # 子词都匹配不到时，用族名再回退匹配一次（修 AI应用→多模态AI 这类失效）
        best, best_key = None, -1e9
        for nm in rec["cands"]:
            b = pick_board(nm, boards, names)
            if not b:
                continue
            rec["tags"].add(b.name)
            k = (100 if rec["sub"].get(nm, 0) > 0 else 0) + b.pct[-1] + b.vol_ratio()
            # 板块名越贴近题材名，越有代表性
            if rec["family"] and any(ch in b.name for ch in key if ch not in "（）()"):
                k += 6
            if key in b.name or b.name in key:
                k += 4
            if k > best_key:
                best, best_key = b, k
        if best is None:
            best = pick_board(key, boards, names)

        zt_n = len(rec["codes"]) or sum(rec["sub"].values())
        nb = len(rec["codes"])

        s_zt = 28 * clamp(zt_n / 10.0)
        s_h = 9 * clamp((rec["maxLbc"] - 1) / 5.0)
        if best:
            s_pct = 13 * clamp((best.pct[-1] + 2) / 6.0)
            s_vol = 13 * clamp((best.vol_ratio() - 1) / 1.2)
            fr = best.flow_ratio()
            s_flow = 6.0 if fr is None else 11 * (0.65 * clamp(fr / 0.025) + 0.35 * clamp((best.netflow or 0) / 8.0))
        else:
            # 无对应指数：指数层三项分归零，不再白送中位兜底
            s_pct = s_vol = s_flow = 0.0
        # 人气榜：族内子词命中时取名次最靠前的那条，而不是第一个命中
        hm = hotmap.get(key) or (hotmap.get(best.name) if best else None)
        for nm in rec["sub"]:
            h = hotmap.get(nm)
            if h and (not hm or h["rank"] < hm["rank"]):
                hm = h
        s_hot = (10 * clamp((21 - hm["rank"]) / 20.0) + (3 if "首次" in (hm["hotTag"] or "") else 0)) if hm else (2.0 if zt_n >= 3 else 0.5)

        pn = prev_fam.get(key)
        pn_last = max([n for _, n in pn], default=None) if pn else None
        s_prev = 13 * clamp((pn_last or 0) / 8.0)
        score = round(s_zt + s_h + s_pct + s_vol + s_flow + s_hot + s_prev, 1)

        pos = best.pos() if best else None
        vr = best.vol_ratio() if best else None
        fr = best.flow_ratio() if best else None

        if pos is not None and pos >= 0.85 and ((fr or 0) < 0 or best.pct[-1] < 1):
            stage = "高位滞涨"
        elif pos is not None and pos < 0.40 and (vr or 0) >= 1.15 and best.pct[-1] > 1 and zt_n >= 3:
            stage = "底部启动"
        elif zt_n >= 4 and (vr or 0) >= 1.25:
            stage = "主升发酵"
        elif zt_n >= 2:
            stage = "发酵中"
        else:
            stage = "跟随"
        is_new = (hm is None and not pn) or ("首次" in ((hm or {}).get("hotTag") or ""))

        subs = sorted(rec["sub"].items(), key=lambda kv: -kv[1])
        rrg = best.rrg(bench) if best else None
        chain = chain_of(key, subs)
        degraded = []
        if best is None:
            degraded.append("无概念指数")
        else:
            if best.netflow is None:
                degraded.append("板块资金缺失")
            if len(best.close) < 60:
                degraded.append("指数序列偏短")
        spread = dict(zt=zt_n, links=len(chain), note="成分股涨跌家数无稳定源，扩散度以涨停覆盖与环节数近似")
        why = []
        if zt_n:
            why.append("今日 %d 家涨停提到 %s%s" % (
                zt_n, "、".join("「%s」" % s for s, _ in subs[:3]),
                "（最高 %d 板）" % rec["maxLbc"] if rec["maxLbc"] > 1 else ""))
        if best:
            why.append("板块「%s」%+.2f%%、成交 %.0f 亿、放量 %.2f 倍" % (
                best.name, best.pct[-1], best.amount[-1] / 1e8, best.vol_ratio()))
            if best.netflow is not None:
                why.append("主力净流入 %+.1f 亿（占成交 %.2f%%）" % (best.netflow, (fr or 0) * 100))
            why.append("250 日位置 %.0f%%，近 5 日 %+.1f%% / 近 20 日 %+.1f%%" % (
                pos * 100, best.ret(5), best.ret(20)))
        else:
            why.append("没有对应的概念板块指数，属情绪型说法（只在个股层面发酵）")
        if hm:
            why.append("概念人气榜第 %d 位（%s）" % (hm["rank"], hm["hotTag"] or hm["tag"] or "-"))
        if pn_last is not None:
            why.append("上一个交易日同族 %d 家涨停" % pn_last)

        reps = sorted(by_word.get(subs[0][0], []) if subs else [],
                      key=lambda r: (-(r.get("lbc") or 1), r.get("fbt") or 9e18))[:5]
        out.append(dict(
            name=key, score=score, stage=stage, family=rec["family"], defense=rec["defense"],
            noBoard=best is None,
            zt=zt_n, ztUnique=nb, lb=sum(1 for c in rec["codes"] if c), maxLbc=rec["maxLbc"],
            subs=[dict(name=s, n=n) for s, n in subs[:5]],
            tags=sorted(rec["tags"]),
            board=best.name if best else None,
            pct=round(best.pct[-1], 2) if best else None,
            vr=vr, netflow=best.netflow if best else None, flowRatio=fr,
            pos=pos, r5=round(best.ret(5), 1) if best else None, r20=round(best.ret(20), 1) if best else None,
            amt=round(best.amount[-1] / 1e8, 0) if best else None,
            hot=hm, isNew=is_new, prevN=pn_last,
            rrg=rrg, chain=chain, spread=spread, degraded=degraded,
            dataDate=date, source="同花顺概念指数 + 涨停原因原文 + 人气榜",
            stocks=[dict(name=r.get("name"), code=r.get("code"), lbc=r.get("lbc"),
                         type=r.get("type"), risk=risk_of(r.get("code"))) for r in reps],
            why=why,
            parts=dict(zt=round(s_zt, 1), h=round(s_h, 1), pct=round(s_pct, 1),
                       vol=round(s_vol, 1), flow=round(s_flow, 1), hot=round(s_hot, 1),
                       prev=round(s_prev, 1)),
        ))

    out.sort(key=lambda x: -x["score"])
    for i, x in enumerate(out):
        x["rank"] = i + 1

    growth = [x for x in out if not x["defense"]]
    main = [x for x in growth if x["zt"] > 0][:8]
    radar = [x for x in growth if x["stage"] == "底部启动"][:5]
    fading = [x for x in growth if x["stage"] == "高位滞涨"][:5]
    defense = [x for x in out if x["defense"]]

    stats = dict(zt=zt.get("total"), lb=zt.get("lb"), maxLbc=zt.get("maxLbc"),
                 zbr=zt.get("zbr"), boards=len(boards), words=len(words))

    risk_out = {
        "date": risk.get("date"), "source": risk.get("source"),
        "windowDays": risk.get("windowDays"), "warned": risk.get("warned", 0),
        "items": [dict(code=it["code"], name=it["name"], level=it["level"], note=it["note"],
                       tags=it["tags"]) for it in risk.get("items", [])],
    }

    # 近 8 个交易日的赚钱效应序列（只用涨停池，全部可复现）
    series = []
    for f in sorted(os.listdir(DATA)):
        m = re.match(r"zt_ths_(\d{8})\.json$", f)
        if not m:
            continue
        j = load_json(os.path.join(DATA, f))
        if not j:
            continue
        series.append(dict(date="%s-%s-%s" % (m.group(1)[:4], m.group(1)[4:6], m.group(1)[6:]),
                           zt=j.get("total"), lb=j.get("lb"), maxLbc=j.get("maxLbc"), zbr=j.get("zbr")))
    series = series[-8:]

    # 连板梯队（按真实 high_days 解析出的 lbc 分组）
    lad = {}
    for r in rows:
        n = r.get("lbc") or 1
        if n >= 2:
            lad.setdefault(n, []).append(dict(name=r.get("name"), code=r.get("code"),
                                               zbc=r.get("zbc") or 0, risk=risk_of(r.get("code"))))
    ladder = [dict(h="%d 板" % k, n=len(v), stocks=v) for k, v in sorted(lad.items(), reverse=True)]
    card_words = [w for w in words
                  if not any(b in w["w"] for b in BLACK) and not is_junk(w["w"])][:30]
    res = dict(
        date=date, generated=datetime.now().strftime("%Y-%m-%d %H:%M"),
        src="同花顺概念板块指数 + 涨停原因原文 + 概念人气榜",
        stats=stats, main=main, radar=radar, fading=fading, defense=defense,
        series=series, ladder=ladder, risk=risk_out,
        words=[dict(w=w["w"], n=w["n"], stocks=w["stocks"]) for w in card_words],
        params=dict(w_zt=28, w_high=9, w_pct=13, w_vol=13, w_flow=11, w_hot=13, w_prev=13),
        note="涨停家数来自当日涨停股的『涨停原因』原文（按 + 切词、按族归并、不同个股不重复计）；"
             "板块数据来自同花顺概念指数 %d 个。不使用个股题材标签，也不预设题材池。"
             "subs=涨停原因原文说法，tags=命中的概念板块指数/人气榜名称，两套口径并列展示。" % len(boards),
    )
    return res


def main():
    res = build()
    io.open(os.path.join(SITE, "themes3.json"), "w", encoding="utf-8").write(json.dumps(res, ensure_ascii=False, indent=1))
    io.open(os.path.join(SITE, "themes3.js"), "w", encoding="utf-8").write("window.THEMES3=" + json.dumps(res, ensure_ascii=False) + ";")
    print("date=%s 涨停=%s 连板=%s 最高=%s 主线=%d 雷达=%d 退潮=%d" % (
        res["date"], res["stats"]["zt"], res["stats"]["lb"], res["stats"]["maxLbc"],
        len(res["main"]), len(res["radar"]), len(res["fading"])))
    for x in res["main"]:
        print("  %d. %-12s %5.1f %-4s 涨停%2d 板%d %s vr%s pos%s%s" % (
            x["rank"], x["name"], x["score"], x["stage"], x["zt"], x["maxLbc"],
            ("%+.2f%%" % x["pct"]) if x["pct"] is not None else " -- ",
            x["vr"], "%.0f%%" % (x["pos"] * 100) if x["pos"] is not None else "-",
            " 无指数" if x["noBoard"] else ""))


if __name__ == "__main__":
    main()
