# -*- coding: utf-8 -*-
"""同花顺涨停板块（概念题材）+ 玄学炒作 + 跌停板块 采集

只打一个同花顺主接口 limit_up/block_top（含每只涨停股的概念归属与原因长文），
再叠加东财涨停/跌停池（行业板块），产出 data/ths_sentiment.json：

  themes       概念题材榜（涨停家数 / 连板数 / 高度 / 代表股 / 是否玄学）
  stockConcepts 个股 -> 所属题材（按题材强度排序）
  xuanxue      玄学类炒作（羊年/字辈/谐音/重名等，附原文片段）
  boardTheme   东财行业板块 -> 真实主导题材（按涨停股重叠度）
  dtBoards     跌停板块分布（东财跌停池）
  ztReasons    涨停股短原因（若同花顺 limit_up_pool 可用则补充）

token：同花顺要求 hexin-v（cookie v），优先用缓存，失效时用 playwright 抓一次。
"""
import json, os, re, sys, time, urllib.parse, urllib.request, collections

WS = os.environ.get("FLOW_DATA_DIR", os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "data"))
# FLOW_DATA_DIR 指向 data 目录本身（与其它采集器一致）
OUT = os.path.join(WS, "ths_sentiment.json")
TOKEN_PATH = os.path.join(WS, "ths_token.json")

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/144.0 Safari/537.36"
THS_REF = "https://data.10jqka.com.cn/datacenterph/limitup/limtupInfo.html"
EM_H = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}

XUAN_KEYS = ("羊年", "生肖", "字辈", "谐音", "玄学", "重名", "名字中带", "同音", "数字梗")


def get_token(force=False):
    if not force and os.path.exists(TOKEN_PATH):
        try:
            with open(TOKEN_PATH, encoding="utf-8") as f:
                t = json.load(f)
            if t.get("v"):
                return t["v"]
        except Exception:
            pass
    # block_top / limit_up_pool 实测免 cookie 可直连；token 仅作可选兜底
    return None


def ths_get(path, params, token, tries=2, gap=1.5):
    url = "https://data.10jqka.com.cn/dataapi/" + path + "?" + urllib.parse.urlencode(params)
    h = {"User-Agent": UA, "Referer": THS_REF, "Accept": "application/json, text/plain, */*"}
    if token:
        h["Cookie"] = "v=" + token
        h["hexin-v"] = token
    last = None
    for _ in range(tries):
        try:
            r = urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=25)
            j = json.loads(r.read().decode("utf-8", "ignore"))
            if j.get("status_code") == 0:
                return j.get("data")
            last = "status_code=%s" % j.get("status_code")
        except Exception as e:
            last = "%s: %s" % (type(e).__name__, e)
        time.sleep(gap)
    raise RuntimeError(last or "unknown")


def em_json(url):
    r = urllib.request.urlopen(urllib.request.Request(url, headers=EM_H), timeout=25)
    return json.loads(r.read().decode("utf-8", "ignore"))


def snippet(text, keys, width=60):
    """取包含关键词的完整句子"""
    if not text:
        return ""
    t = re.sub(r"\s+", " ", text)
    for k in keys:
        i = t.find(k)
        if i < 0:
            continue
        a = max(t.rfind("。", 0, i), t.rfind("；", 0, i), t.rfind("\n", 0, i))
        a = 0 if a < 0 or i - a > 90 else a + 1
        b = t.find("。", i + len(k))
        b = len(t) if b < 0 or b - i > 120 else b + 1
        return t[a:b].strip()
    return ""


def main():
    date = (sys.argv[1] if len(sys.argv) > 1 else time.strftime("%Y%m%d")).replace("-", "")
    token = get_token()

    params = {"filter": "HS,GEM2STAR", "date": date}
    try:
        blocks = ths_get("limit_up/block_top", dict(params), token)
    except Exception as e:
        print("block_top failed (%s), refresh token" % e, file=sys.stderr)
        token = get_token(force=True)
        blocks = ths_get("limit_up/block_top", dict(params), token)

    # 东财涨停池 / 跌停池（行业板块名，用于题材核验与跌停板块）
    em_zt, em_dt = [], []
    try:
        u = ("https://push2ex.eastmoney.com/getTopicZTPool?ut=7eea3edcaed734bea9cbfc24409ed989"
             "&dpt=wz.ztzt&Pageindex=0&pagesize=300&date=%s&sort=fbt:asc" % date)
        em_zt = (em_json(u).get("data") or {}).get("pool") or []
    except Exception as e:
        print("em zt fail", e, file=sys.stderr)
    try:
        u = ("https://push2ex.eastmoney.com/getTopicDTPool?ut=7eea3edcaed734bea9cbfc24409ed989"
             "&dpt=wz.ztzt&Pageindex=0&pagesize=300&date=%s&sort=fund:asc" % date)
        em_dt = (em_json(u).get("data") or {}).get("pool") or []
    except Exception as e:
        print("em dt fail", e, file=sys.stderr)

    # 可选：同花顺涨停池短原因（失败不影响主流程）
    zt_reasons = {}
    try:
        time.sleep(2)
        info = ths_get("limit_up/limit_up_pool", dict(params, page=1, limit=300,
                        field="199112,10,9001,330323,330324,330325,9002,330329,133971,133970,1968584,3475914,9003,9004",
                        order_field="330324", order_type=0), token, tries=1) or {}
        for x in (info.get("info") or []):
            zt_reasons[x.get("code")] = (x.get("reason_type") or "").strip()
    except Exception as e:
        print("limit_up_pool skip:", e, file=sys.stderr)

    em_name = {x.get("c"): x.get("n") for x in em_zt}
    stock_concepts = collections.defaultdict(list)
    stock_info = {}

    themes = []
    for c in blocks or []:
        stocks = c.get("stock_list") or []
        for s in stocks:
            code = s.get("code")
            if code:
                stock_concepts[code].append({"name": c.get("name"), "strength": (c.get("continuous_plate_num") or 0) * 2 + (c.get("limit_up_num") or 0)})
            if code and code not in stock_info:
                txt = s.get("reason_info") or ""
                hit = [k for k in XUAN_KEYS if k in txt]
                stock_info[code] = {
                    "code": code,
                    "name": em_name.get(code) or s.get("name") or code,
                    "xuanxue": bool(hit),
                    "xuanxueKeys": hit,
                    "xuanxueText": snippet(txt, XUAN_KEYS) if hit else "",
                    "text": re.sub(r"\s+", " ", txt)[:260],
                }
        themes.append({
            "name": c.get("name"),
            "zt": c.get("limit_up_num") or 0,
            "lb": c.get("continuous_plate_num") or 0,
            "high": c.get("high") or "",
            "days": c.get("days"),
            "codes": [s.get("code") for s in stocks if s.get("code")],
        })

    def strength(t):
        return t["lb"] * 2 + t["zt"]

    themes.sort(key=lambda t: (-strength(t), -t["zt"]))
    themes = [t for t in themes if t["zt"] >= 3][:12]
    for i, t in enumerate(themes, 1):
        t["rank"] = i
        t["strength"] = strength(t)
        reps = sorted(t["codes"], key=lambda c: -stock_concepts[c][0]["strength"] if stock_concepts.get(c) else 0)[:6]
        t["reps"] = [{"code": c, "name": stock_info.get(c, {}).get("name") or em_name.get(c) or c,
                      "reason": zt_reasons.get(c) or ""} for c in reps]
        t["xuanxue"] = any(stock_info.get(c, {}).get("xuanxue") for c in t["codes"])

    # 个股 -> 题材（按题材强度排序，取前 4）
    for code, lst in stock_concepts.items():
        lst.sort(key=lambda x: -x["strength"])
        stock_info.setdefault(code, {"code": code, "name": em_name.get(code) or code})
        stock_info[code]["themes"] = [x["name"] for x in lst[:4]]

    xuanxue = [v for v in stock_info.values() if v.get("xuanxue")]
    for v in xuanxue:
        v["themes"] = v.get("themes") or []

    # 行业板块 -> 主导题材（涨停股重叠度 × 题材强度）
    by_board = collections.defaultdict(list)
    for x in em_zt:
        by_board[x.get("hybk") or "其他"].append(x.get("c"))
    board_theme = {}
    for board, codes in by_board.items():
        if len(codes) < 2:
            continue
        best = None
        cs = set(codes)
        for t in themes:
            ov = len(cs & set(t["codes"]))
            ratio = ov / len(codes)
            if ov >= 2 and ratio >= 0.5:
                sc = ratio * t["strength"]
                if not best or sc > best["score"]:
                    best = {"score": sc, "theme": t["name"], "cover": ov, "n": len(codes),
                            "ratio": round(ratio, 2), "zt": t["zt"], "lb": t["lb"], "high": t["high"]}
        if best:
            best.pop("score", None)
            board_theme[board] = best

    # 跌停板块
    dt_cnt = collections.Counter(x.get("hybk") or "其他" for x in em_dt)
    dt_boards = []
    for name, n in dt_cnt.most_common(6):
        dt_boards.append({"name": name, "n": n,
                          "stocks": [{"code": x.get("c"), "name": x.get("n"), "lbc": x.get("lbc")}
                                     for x in em_dt if (x.get("hybk") or "其他") == name][:6]})

    payload = {
        "date": date,
        "generatedAt": time.strftime("%Y-%m-%d %H:%M"),
        "themes": themes,
        "stockConcepts": {k: {"name": v.get("name"), "themes": v.get("themes") or []} for k, v in stock_info.items()},
        "xuanxue": [{"code": v["code"], "name": v.get("name"), "themes": v.get("themes"),
                     "text": v.get("xuanxueText") or ""} for v in xuanxue],
        "boardTheme": board_theme,
        "dtBoards": dt_boards,
        "emZtCount": len(em_zt),
        "emDtCount": len(em_dt),
        "shortReason": bool(zt_reasons),
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)

    print("date=%s themes=%d xuanxue=%d boardTheme=%d dtBoards=%d shortReason=%s" %
          (date, len(themes), len(xuanxue), len(board_theme), len(dt_boards), payload["shortReason"]))
    print("top:", ", ".join("%s %d涨停/%d连板 %s" % (t["name"], t["zt"], t["lb"], t["high"]) for t in themes[:6]))
    if xuanxue:
        print("玄学:", ", ".join("%s(%s)" % (x["name"], x["text"][:28]) for x in xuanxue[:6]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
