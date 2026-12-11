# -*- coding: utf-8 -*-
"""题材 / 主线口径重做

旧口径的问题：
1. 同一只票被 5-7 个题材重复计入，题材榜前排被同一批票刷满；
2. 同花顺的「地区 / 政策筐」概念（西部大开发、一带一路…）只要涨停多就排第一，
   但它映射到的行业是旅游、零售，跟资金主线没关系；
3. 题材 -> 行业用关键词兜底，经常映射出一堆当天大幅流出的行业，仍然算「主线」。

新口径：
- 重叠题材合并成"主线组"（Jaccard >= .5 或重叠率 >= .72），组内只算一次；
- 区域/政策筐单独归到"区域题材"，不占主线名额；
- 每个组给出行业分布、集中度（纯度）、今日与 5 日资金印证、共振/背离标签；
- 排名分 = 情绪强度（涨停/连板/高度）+ 纯度 + 资金印证。
"""
from collections import Counter, defaultdict

REGION_KW = ("西部", "东北", "新疆", "西藏", "雄安", "粤港澳", "长三角", "京津冀", "海南",
             "自贸", "成渝", "长江经济带", "一带一路", "中西部", "上海本地", "深圳本地",
             "横琴", "前海", "区域")

JAC = 0.50      # 两题材成员集合的 Jaccard 阈值
OVERLAP = 0.72  # 小集合被大集合覆盖的比例阈值

# 二级板块 -> 行业族（东财没有现成层级，用关键词把 496 个板块归到 10 条链上）
FAMILIES = [
    ("农业链", ("农产品加工", "饲料", "渔业", "种植业", "农化", "养殖", "林业", "农业综合",
                "食品加工", "农业机械")),
    ("科技链", ("软件开发", "IT服务", "计算机设备", "通信设备", "通信服务", "半导体", "消费电子",
                "光学光电子", "元件", "电子化学品", "其他电子", "互联网", "计算机应用")),
    ("新能源链", ("电池", "锂电池", "光伏", "风电", "电网设备", "电力", "电机", "电源设备",
                  "能源金属", "燃气", "热力")),
    ("汽车链", ("汽车零部件", "汽车整车", "汽车服务", "底盘", "汽车电子", "摩托车", "商用车",
                "乘用车")),
    ("消费链", ("白酒", "食品", "饮料", "一般零售", "商业百货", "专业连锁", "酒店餐饮",
                "旅游及景区", "家居用品", "文娱用品", "家电", "服装", "纺织", "美容", "个护",
                "教育", "体育", "珠宝")),
    ("医药链", ("化学制药", "中药", "生物制品", "医疗器械", "医疗服务", "医药商业", "原料药")),
    ("高端制造", ("通用设备", "专用设备", "自动化设备", "工程机械", "航天航空", "船舶", "机器人",
                  "仪器仪表", "机床")),
    ("金融地产", ("银行", "证券", "保险", "房地产开发", "多元金融", "房地产服务")),
    ("周期材料", ("化学制品", "化学原料", "有色金属", "钢铁", "煤炭", "石油", "水泥", "玻璃",
                  "塑料", "橡胶", "造纸", "包装印刷", "非金属材料", "小金属", "贵金属",
                  "工业金属", "化学纤维")),
    ("基建公用", ("建筑", "装修", "工程建设", "公用事业", "环保", "水务")),
]


def family_of(board):
    for fam, kws in FAMILIES:
        if any(k in board for k in kws):
            return fam
    return board


def is_region(name):
    return any(k in name for k in REGION_KW)


def _clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))


def _board_of(hybk, board_to_flow):
    """东财 hybk 是截断名（旅游及景 / 汽车零部），映射回完整板块名"""
    b = board_to_flow(hybk) if hybk else None
    return b or hybk


def build(themes, ztpool, flow, dates, today, board_to_flow, xu_codes=None):
    xu_codes = xu_codes or set()
    ztm = {}
    for z in (ztpool or []):
        ztm[str(z.get("c"))] = z

    # ---- 题材基础统计（成员只认当日涨停池里的票）----
    tm = {}
    for t in (themes or []):
        codes = [str(c) for c in (t.get("codes") or []) if str(c) in ztm]
        if not codes:
            continue
        lbcs = [(ztm[c].get("lbc") or 1) for c in codes]
        tm[t["name"]] = {
            "name": t["name"],
            "codes": codes,
            "set": set(codes),
            "zt": len(codes),
            "lb": sum(1 for x in lbcs if x >= 2),
            "maxLbc": max(lbcs),
            "high": t.get("high") or "",
            "reps": t.get("reps") or [],
        }

    names = list(tm)
    parent = {n: n for n in names}

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            A, B = tm[names[i]]["set"], tm[names[j]]["set"]
            if not A or not B:
                continue
            jac = len(A & B) / len(A | B)
            ov = len(A & B) / min(len(A), len(B))
            if jac >= JAC or ov >= OVERLAP:
                union(names[i], names[j])

    clusters = defaultdict(list)
    for n in names:
        clusters[find(n)].append(tm[n])

    d5 = dates[-5:]
    out = []
    for members in clusters.values():
        members.sort(key=lambda x: -x["zt"])
        head = members[0]
        codes = set()
        for m in members:
            codes |= m["set"]
        zt_u = len(codes)
        zt_sum = sum(m["zt"] for m in members)
        lb_u = sum(1 for c in codes if (ztm[c].get("lbc") or 1) >= 2)
        max_lbc = max((ztm[c].get("lbc") or 1) for c in codes)

        # 行业分布用"组头"自己的成员，避免被并入的筐概念带偏行业画像
        ind = Counter()
        for c in head["set"]:
            ind[_board_of(ztm[c].get("hybk"), board_to_flow)] += 1
        ind_items = sorted(ind.items(), key=lambda kv: (-kv[1], kv[0]))
        total_ind = sum(ind.values()) or 1
        top_n = ind_items[0][0] if ind_items else "-"
        fam = Counter()
        for nm, cnt in ind_items:
            fam[family_of(nm)] += cnt
        fam_items = sorted(fam.items(), key=lambda kv: (-kv[1], kv[0]))
        fam_n, fam_cnt = fam_items[0] if fam_items else ("", 0)
        purity = round(fam_cnt / total_ind, 2)

        industries = []
        f_today = f_5 = 0.0
        for nm, cnt in ind_items:
            row = flow.get(nm) or {}
            tv = (row.get(today) or 0) / 1e8
            v5 = sum((row.get(d) or 0) for d in d5) / 1e8
            if row:
                f_today += tv
                f_5 += v5
            if len(industries) < 6:
                industries.append({"name": nm, "n": cnt, "family": family_of(nm),
                                   "today": round(tv, 1), "d5": round(v5, 1)})

        # 情绪强度 62%（涨停去重 + 连板 + 高度）+ 行业族纯度 18% + 资金印证 20%
        flow_score = _clamp((f_today + 25) / 50)
        emotion = (0.62 * _clamp(zt_u / 12) + 0.24 * _clamp(lb_u / 8)
                   + 0.14 * _clamp(max_lbc / 6))
        score = round(100 * (0.62 * emotion + 0.18 * purity + 0.20 * flow_score), 1)
        emotion_pts = round(100 * emotion, 1)

        if f_today > 0 and f_5 > 0:
            resonance = "共振"
        elif f_today > 0 >= f_5:
            resonance = "今日回补"
        elif f_today <= 0 < f_5:
            resonance = "短期背离"
        else:
            resonance = "背离"

        reps = []
        for c in sorted(head["set"], key=lambda x: (-(ztm[x].get("lbc") or 1),
                                                    ztm[x].get("fbt") or 999999,
                                                    -(ztm[x].get("fund") or 0)))[:4]:
            z = ztm[c]
            reps.append({"code": c, "name": z.get("n"), "lb": z.get("lbc") or 1,
                         "board": z.get("hybk"), "zbc": z.get("zbc"),
                         "fbt": z.get("fbt"), "fund": round((z.get("fund") or 0) / 1e8, 2),
                         "reason": next((r.get("reason") for r in head["reps"]
                                         if str(r.get("code")) == c), "")})

        ladder = {"1": 0, "2": 0, "3": 0, "4+": 0}
        for c in codes:
            n = ztm[c].get("lbc") or 1
            ladder["4+" if n >= 4 else str(n)] += 1

        chains = []
        for d in dates[-10:]:
            chains.append({"d": d, "v": round(sum((flow.get(i["name"]) or {}).get(d, 0)
                                                  for i in industries) / 1e8, 1)})

        kind = "区域" if is_region(head["name"]) else "产业"
        xu_n = sum(1 for c in codes if c in xu_codes)

        evidence = ("独占涨停 %d 家 / 连板 %d 只 / 最高 %d 板；行业集中在 %s（%s %d%%）" % (
            zt_u, lb_u, max_lbc, top_n or "-", fam_n or "-", int(purity * 100)))
        if zt_sum > zt_u:
            evidence += "；已合并重叠题材 %d 家" % (zt_sum - zt_u)

        out.append({
            "name": head["name"],
            "subs": [m["name"] for m in members[1:]],
            "kind": kind,
            "zt": zt_u,
            "ztSum": zt_sum,
            "lb": lb_u,
            "maxLbc": max_lbc,
            "high": head["high"],
            "industries": industries,
            "family": fam_n,
            "today": round(f_today, 1),
            "d5": round(f_5, 1),
            "purity": purity,
            "resonance": resonance,
            "score": score,
            "emotion": emotion_pts,
            "reps": reps,
            "ladder": ladder,
            "xu": xu_n,
            "series": chains,
            "evidence": evidence,
        })

    # 情绪主线榜：先按情绪强度（涨停去重 + 连板 + 高度）排，再按行业族纯度
    out.sort(key=lambda x: (-x["emotion"], -x["purity"]))
    industrial = [x for x in out if x["kind"] == "产业"]
    region = [x for x in out if x["kind"] == "区域"]
    for i, x in enumerate(industrial):
        x["rank"] = i + 1
        if x["emotion"] < 40:
            x["tag"] = "边缘"
        elif i < 2:
            x["tag"] = "情绪主线"
        elif i < 4:
            x["tag"] = "情绪次线"
        else:
            x["tag"] = "跟随"
    for i, x in enumerate(region):
        x["rank"] = i + 1
        x["tag"] = "区域/政策筐"
    return industrial, region


def board_strength(industrial, ztpool):
    """用新口径重算板块强度：主线组 + 行业涨停分布 + 全市场高度梯队"""
    ztm = {str(z.get("c")): z for z in (ztpool or [])}
    groups = []
    for g in industrial[:9]:
        groups.append({
            "name": g["name"], "score": g["emotion"], "zt": g["zt"], "lb": g["lb"],
            "maxLbc": g["maxLbc"], "tag": g["tag"], "ladder": g["ladder"],
            "leader": (g["reps"][0] if g["reps"] else None),
            "topTicket": (max(g["reps"], key=lambda r: r.get("fund") or 0) if g["reps"] else None),
            "subs": g["subs"], "industries": g["industries"][:4],
            "today": g["today"], "resonance": g["resonance"],
        })

    ind = defaultdict(list)
    for z in (ztpool or []):
        ind[z.get("hybk") or "其他"].append(z)
    hy = []
    for nm, rows in ind.items():
        rows.sort(key=lambda z: (-(z.get("lbc") or 1), z.get("fbt") or 999999))
        hy.append({"name": nm, "zt": len(rows),
                   "lb": sum(1 for z in rows if (z.get("lbc") or 1) >= 2),
                   "maxLbc": max((z.get("lbc") or 1) for z in rows),
                   "leader": {"code": rows[0].get("c"), "name": rows[0].get("n"),
                              "lbc": rows[0].get("lbc"), "fbt": rows[0].get("fbt")}})
    hy.sort(key=lambda x: (-x["zt"], -x["maxLbc"]))

    top = []
    buckets = defaultdict(list)
    for z in (ztpool or []):
        n = z.get("lbc") or 1
        if n >= 2:
            buckets[n].append(z)
    for n in sorted(buckets, reverse=True):
        rows = sorted(buckets[n], key=lambda z: z.get("fbt") or 999999)[:8]
        top.append({"h": ("%d板" % n) if n < 6 else "6板+",
                    "n": len(buckets[n]),
                    "stocks": [{"name": r.get("n"), "code": r.get("c"),
                                "fbt": r.get("fbt"), "zbc": r.get("zbc"),
                                "board": r.get("hybk")} for r in rows]})

    mx = max(((z.get("lbc") or 1) for z in (ztpool or [])), default=0)
    lead = industrial[0] if industrial else None
    summary = ""
    if lead:
        summary = "情绪主线 %s（%d 涨停 / %d 连板 / %s），行业集中度 %d%%；今日资金 %s 亿" % (
            lead["name"], lead["zt"], lead["lb"], lead["high"],
            int(lead["purity"] * 100), ("%+.1f" % lead["today"]))
    return {
        "ztTotal": len(ztpool or []),
        "marketMax": ("%d板" % mx) if mx else "-",
        "summary": summary,
        "groups": groups,
        "hyBoards": hy[:10],
        "topLadder": top,
    }
