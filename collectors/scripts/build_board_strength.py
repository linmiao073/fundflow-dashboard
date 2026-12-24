# -*- coding: utf-8 -*-
"""build_board_strength.py — 各板块龙头 + 板块间强度
输入：data/ths_sentiment.json（同花顺题材榜，含成分股 codes）+ 东财涨停池
输出：data/board_strength.json

强度指数 = 涨停*3 + 连板*2 + 最高板*8 + 三板以上家数*5，再按最大值归一化到 100。
龙头 = 板块内 连板最高 → 首封最早 → 封单最大；跳过"通用票"（被 5 个以上题材收录的票，
       如中京电子这类 PCB 万金油，不能代表单一板块）。
子题材重合 ≥70% 的合并到主线，板块强度比较用合并后的口径（同一只票只算一次）。
"""
import io, json, os, sys, time
import urllib.request

DATA = os.environ.get("FLOW_DATA_DIR") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "data")
OUT = os.environ.get("SITE_DIR") or os.path.dirname(os.path.abspath(__file__))
UT = "7eea3edcaed734bea9cbfc24409ed989"
H = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}


def load(name):
    p = os.path.join(DATA, name)
    if not os.path.exists(p):
        return None
    with io.open(p, encoding="utf-8") as f:
        return json.load(f)


def fetch_pool(date, kind="ZTPool", sort="fbt:asc", want=0):
    url = ("https://push2ex.eastmoney.com/getTopic%s?ut=%s&dpt=wz.ztzt&Pageindex=0"
           "&pagesize=500&date=%s&sort=%s" % (kind, UT, date, sort))
    best = []
    for i in range(5):
        try:
            req = urllib.request.Request(url, headers=H)
            with urllib.request.urlopen(req, timeout=12) as r:
                j = json.loads(r.read().decode("utf-8"))
            pool = (j.get("data") or {}).get("pool") or []
            if len(pool) > len(best):
                best = pool
            if not want or len(best) >= want * 0.98:
                return best
        except Exception as e:
            if i == 4:
                print("fetch %s fail: %s" % (kind, e))
        time.sleep(0.7 * (i + 1))
    return best


def load_pool_snapshot(date):
    p = os.path.join(DATA, "zt_pool_%s.json" % date)
    if not os.path.exists(p):
        return []
    try:
        with io.open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def hhmmss(v):
    try:
        s = str(int(v)).zfill(6)
    except Exception:
        return ""
    return "%s:%s:%s" % (s[0:2], s[2:4], s[4:6])


def yi(v):
    try:
        return round(float(v) / 1e8, 2)
    except Exception:
        return None


def score_raw(zt, lb, high_lbc, high3):
    return zt * 3 + lb * 2 + high_lbc * 8 + high3 * 5


def ladder(members):
    d = {}
    for s in members:
        d[s["lbc"]] = d.get(s["lbc"], 0) + 1
    return {str(k): d[k] for k in sorted(d, reverse=True)}


ths = load("ths_sentiment.json") or {}
date = ths.get("date") or ""
themes = ths.get("themes") or []
board_theme = ths.get("boardTheme") or {}
theme_inds = {}
for nm, v in board_theme.items():
    theme_inds.setdefault(v.get("theme") or "", []).append(nm)
if not date:
    sys.exit("no ths date")

# 题材与情绪必须同日，否则不生成（避免拿昨日题材配今日涨停池）
sdate = ""
sp0 = os.path.join(OUT, "sentiment.json")
if os.path.exists(sp0):
    try:
        with io.open(sp0, encoding="utf-8") as f:
            sdate = str((json.load(f) or {}).get("date") or "")
    except Exception:
        sdate = ""
if sdate and sdate != date:
    print("SKIP ths date %s != sentiment date %s" % (date, sdate))
    sys.exit(2)

pool = load_pool_snapshot(date)
want = 0
sp = os.path.join(OUT, "sentiment.json")
if os.path.exists(sp):
    try:
        with io.open(sp, encoding="utf-8") as f:
            want = int((json.load(f) or {}).get("ztCount") or 0)
    except Exception:
        want = 0
if len(pool) < want * 0.98:
    pool = fetch_pool(date, want=want)
if not pool:
    print("pool empty, abort")
    sys.exit(1)
if want and abs(len(pool) - want) / want > 0.05:
    print("WARN pool %d vs sentiment ztCount %d" % (len(pool), want))
with io.open(os.path.join(DATA, "zt_pool_%s.json" % date), "w", encoding="utf-8") as f:
    json.dump(pool, f, ensure_ascii=False)

stk = {}
for x in pool:
    code = str(x.get("c") or "").zfill(6)
    stk[code] = {
        "code": code,
        "name": x.get("n") or "",
        "lbc": int(x.get("lbc") or 1),
        "fbt": int(x.get("fbt") or 0),
        "fund": float(x.get("fund") or 0),
        "zbc": int(x.get("zbc") or 0),
        "hybk": x.get("hybk") or "",
    }

market_max = max([s["lbc"] for s in stk.values()] or [1])
zt_total = len(stk)

# 一票多贴：同一只票被多少题材收录。收录过多的属"通用票"，不单独代表某个板块
tagcnt = {}
for t in themes:
    for c in (t.get("codes") or []):
        tagcnt[c] = tagcnt.get(c, 0) + 1
for s in stk.values():
    s["tags"] = tagcnt.get(s["code"], 1)


def pick_leader(members, pure=True):
    if not members:
        return None
    cand = [s for s in members if (not pure or s["tags"] < 6)]
    if not cand:
        cand = members
    top = sorted(cand, key=lambda s: (-s["lbc"], s["fbt"] or 999999, -s["fund"]))[0]
    return {
        "code": top["code"], "name": top["name"], "lbc": top["lbc"],
        "fbt": hhmmss(top["fbt"]), "fund": yi(top["fund"]), "zbc": top["zbc"],
        "hybk": top["hybk"], "tags": top["tags"],
    }


def pick_leader_ind(members, inds):
    """龙头：连板最高 → 首封最早 → 封单最大，但要求个股所属行业在题材映射的行业里
    （避免中京电子这类 PCB 通用票被当成机器人/芯片龙头）"""
    if not members:
        return None
    ins = [s for s in members if s["hybk"] in inds]
    if ins:
        r = pick_leader(ins, pure=False)
        r["by"] = "industry"
        return r
    r = pick_leader(members)
    if r:
        r["by"] = "pure"
    return r


boards = []
for t in themes:
    members = [stk[c] for c in (t.get("codes") or []) if c in stk]
    if not members:
        continue
    lb = [s for s in members if s["lbc"] >= 2]
    high3 = [s for s in members if s["lbc"] >= 3]
    hi = max([s["lbc"] for s in members] or [1])
    ranked = sorted(members, key=lambda s: (-s["lbc"], s["fbt"] or 999999))
    boards.append({
        "name": t.get("name"),
        "zt": len(members),
        "lb": len(lb),
        "high": t.get("high") or "",
        "maxLbc": hi,
        "high3": len(high3),
        "ladder": ladder(members),
        "leader": pick_leader_ind(members, theme_inds.get(t.get("name"), [])),
        "topTicket": pick_leader(members, pure=False),
        "second": pick_leader(ranked[1:]) if len(ranked) > 1 else None,
        "followers": len([s for s in members if s["lbc"] == 1]),
        "codes": [s["code"] for s in members],
        "raw": score_raw(len(members), len(lb), hi, len(high3)),
    })

bmax = max([b["raw"] for b in boards] or [1]) or 1
for b in boards:
    b["score"] = round(b["raw"] / bmax * 100)
    b["ztShare"] = round(b["zt"] / zt_total * 100)
    if b["maxLbc"] >= market_max and b["zt"] >= 8:
        b["tag"] = "主线"
    elif b["maxLbc"] >= 3 and b["zt"] >= 5:
        b["tag"] = "次主线"
    elif b["zt"] >= 8 and b["lb"] <= 2:
        b["tag"] = "首板扩散"
    elif b["zt"] <= 2:
        b["tag"] = "零星"
    else:
        b["tag"] = "分支"
boards = sorted(boards, key=lambda b: (-b["score"], -b["zt"]))

# 合并子题材（重合 ≥70%），板块间强度只比合并后的"主线组"
groups = []
for b in boards:
    bset = set(b["codes"])
    parent = None
    for g in groups:
        if bset and len(bset & set(g["codes"])) / len(bset) >= 0.7:
            parent = g
            break
    if parent:
        parent["subs"].append({"name": b["name"], "zt": b["zt"], "lb": b["lb"], "high": b["high"]})
        parent["codes"] = list(set(parent["codes"]) | bset)
        continue
    groups.append({"name": b["name"], "zt": b["zt"], "lb": b["lb"], "high": b["high"],
                   "ladder": b["ladder"], "second": b["second"], "topTicket": b["topTicket"],
                   "followers": b["followers"], "ztShare": b["ztShare"],
                   "codes": list(bset), "subs": []})

for g in groups:
    ms = [stk[c] for c in g["codes"] if c in stk]
    g["ztU"] = len(ms)
    g["lbU"] = len([s for s in ms if s["lbc"] >= 2])
    g["maxLbcU"] = max([s["lbc"] for s in ms] or [1])
    g["maxLbcP"] = max([s["lbc"] for s in ms if s["tags"] < 6] or [1])
    g["high3U"] = len([s for s in ms if s["lbc"] >= 3])
    g["rawU"] = score_raw(g["ztU"], g["lbU"], g["maxLbcU"], g["high3U"])
    inds = []
    for nm in [g["name"]] + [s["name"] for s in g["subs"]]:
        inds += theme_inds.get(nm, [])
    g["inds"] = inds
    g["leaderU"] = pick_leader_ind(ms, inds)
    g["ladderU"] = ladder(ms)
gunit = max([g["rawU"] for g in groups] or [1]) or 1
for g in groups:
    g["scoreU"] = round(g["rawU"] / gunit * 100)
    ldc = (g.get("leaderU") or {}).get("lbc") or 1
    if ldc >= 3 and g["ztU"] >= 10:
        g["tagU"] = "主线"
    elif ldc >= 2 and g["ztU"] >= 8:
        g["tagU"] = "次主线"
    elif g["ztU"] >= 5:
        g["tagU"] = "跟随"
    else:
        g["tagU"] = "零星"
groups = sorted(groups, key=lambda g: (-g["scoreU"], -g["ztU"]))

# 行业板块层（东财 hybk）
by_hy = {}
for s in stk.values():
    by_hy.setdefault(s["hybk"] or "其他", []).append(s)
hy_boards = []
for name, members in by_hy.items():
    lb = [s for s in members if s["lbc"] >= 2]
    hi = max([s["lbc"] for s in members] or [1])
    high3 = len([s for s in members if s["lbc"] >= 3])
    hy_boards.append({
        "name": name, "zt": len(members), "lb": len(lb), "maxLbc": hi, "high3": high3,
        "ladder": ladder(members), "leader": pick_leader(members),
        "raw": score_raw(len(members), len(lb), hi, high3),
    })
hmax = max([b["raw"] for b in hy_boards] or [1]) or 1
for b in hy_boards:
    b["score"] = round(b["raw"] / hmax * 100)
hy_boards = sorted(hy_boards, key=lambda b: (-b["zt"], -b["maxLbc"], b["name"]))

# 高度归属：每一档连板都有谁、属于哪个题材（验证谁掌握高度）
top_ladder = []
for h in range(market_max, 1, -1):
    names = [s for s in stk.values() if s["lbc"] == h]
    if not names:
        continue
    enriched = []
    for s in sorted(names, key=lambda x: (x["fbt"] or 999999)):
        owner = ""
        own_grps = [g for g in groups if s["code"] in g["codes"]]
        hit = [g for g in own_grps if s["hybk"] and s["hybk"] in (g.get("inds") or [])]
        if hit:
            owner = hit[0]["name"]
        elif len(own_grps) == 1:
            owner = own_grps[0]["name"]
        elif s["tags"] >= 6:
            owner = "通用票·" + (s["hybk"] or "")
        elif own_grps:
            owner = "多题材·" + (s["hybk"] or "")
        else:
            owner = "-"
        enriched.append({"code": s["code"], "name": s["name"], "fbt": hhmmss(s["fbt"]),
                         "owner": owner, "zbc": s["zbc"], "fund": yi(s["fund"])})
    top_ladder.append({"h": h, "n": len(names), "stocks": enriched})

# 高度掌控：每个主线组掌握了多少张三板以上门票
for g in groups:
    g["topOwn"] = g["high3U"]
    g["topNames"] = [x["name"] for L in top_ladder if L["h"] >= 3
                     for x in L["stocks"] if x["code"] in g["codes"]]

gh = groups[0] if groups else None
out = {
    "date": date,
    "generatedAt": time.strftime("%Y-%m-%d %H:%M:%S"),
    "ztTotal": zt_total,
    "marketMax": market_max,
    "boards": boards,
    "groups": groups,
    "hyBoards": hy_boards[:12],
    "topLadder": top_ladder,
    "summary": ("最强主线 %s（合并子题材后 %s涨停/%s连板/%s），龙头 %s %s板。"
                % (gh["name"], gh["ztU"], gh["lbU"], gh["high"],
                   gh["leaderU"]["name"], gh["leaderU"]["lbc"])
                if gh else ""),
}
with io.open(os.path.join(DATA, "board_strength.json"), "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False)

print("ok", date, "boards", len(boards), "groups", len(groups), "hy", len(hy_boards), "pool", zt_total)
print("-- 明细题材 --")
for b in boards[:10]:
    print("  %-12s score%3d %2d涨停 %2d连板 %-6s 龙头 %s %d板 tags=%d" %
          (b["name"], b["score"], b["zt"], b["lb"], b["high"],
           b["leader"]["name"], b["leader"]["lbc"], b["leader"]["tags"]))
print("-- 合并后主线组 --")
for g in groups:
    print("  %-12s score%3d %2d涨停 %2d连板 最高%d板 龙头 %s %d板 子:%s" %
          (g["name"], g["scoreU"], g["ztU"], g["lbU"], g["maxLbcU"],
           g["leaderU"]["name"], g["leaderU"]["lbc"],
           ",".join(s["name"] for s in g["subs"]) or "-"))
print("-- 行业 --")
for b in hy_boards[:6]:
    print("  %-10s score%3d %2d涨停 龙头 %s %d板" %
          (b["name"], b["score"], b["zt"], b["leader"]["name"], b["leader"]["lbc"]))
print("-- 高度 --")
for L in top_ladder:
    print("  %d板 %d家: %s" % (L["h"], L["n"], "、".join("%s(%s)" % (s["name"], s["owner"] or "-") for s in L["stocks"][:6])))
