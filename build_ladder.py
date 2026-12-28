# -*- coding: utf-8 -*-
"""
build_ladder.py — 连板梯队「时间轴矩阵」

输入：workspace 的 data/zt_ths_YYYYMMDD.json（同花顺涨停池，逐日原始）
      每行含 lbc（接口给出的 high_days 解析板数）、fbt（首封时间戳）、amount（封单额）、
      zbc（是否回封）、reason（涨停原因原文）
输出：ladder.json / ladder.js(window.LADDER)

口径要点：
1) 连板高度不用接口的 high_days 数字，改为**逐日连续涨停自算**：
   昨天在池子里 → 今天 = 昨天 + 1；否则 = 1。
   原因：high_days 里 "6天2板" 这类是 N 天内 M 板，不是连续板，直接当连板会串行。
2) 1 板列只放「后来真的连板」的首板（形成斜线链条），否则每天几十只首板会把表撑爆。
3) 不计 ST（接口 filter 已剔除 ST/退市整理），不计反包不连续的高度。
4) 窗口默认最近 23 个交易日，可传 --days N；链条在窗口首日之前已启动的，首日高度按接口值兜底。
5) 另算一套「N 天 M 板」口径（断板走趋势）：从今天往前回溯，相邻两板间隔 ≤3 个交易日就连记，
   跨度 ≤10 个交易日；N=首板到今天交易日数，M=期间涨停次数。M<N 即断过板，
   进 trend 列表（总结记录板块），同时给梯队矩阵里对应格子打标（nb）。
   与接口 high_days 的「N 天 M 板」同义，但按本地涨停池逐日自算，保证可复现。
"""
import io, json, os, re, sys, datetime as dt

DATA = os.environ.get("FLOW_DATA_DIR") or r"C:\Users\game-netease\AppData\Roaming\LobsterAI\openclaw\state\workspace-stockexpert\data"
SITE = os.environ.get("SITE_DIR") or os.path.dirname(os.path.abspath(__file__))
TZ = dt.timezone(dt.timedelta(hours=8))
WD = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
CELL_CAP = 2          # 每格默认显示几只（页面上可一键展开全部）
LEVEL_CAP = 9
NB_SPAN = 10          # 「N 天 M 板」回溯上限（交易日）
NB_GAP = 3            # 相邻两板之间允许的空档（交易日），超过就重新起算


def load(p):
    try:
        with io.open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def hhmm(ts):
    try:
        t = int(float(ts))
        if t > 1e11:
            t = t / 1000.0
        return dt.datetime.fromtimestamp(t, TZ).strftime("%H:%M")
    except Exception:
        return ""


def reason_head(txt):
    s = (txt or "").replace("，", "+").split("+")
    s = [x.strip() for x in s if x.strip()]
    return s[0] if s else ""


def load_days():
    out = []
    for f in sorted(os.listdir(DATA)):
        m = re.match(r"zt_ths_(\d{8})\.json$", f)
        if not m:
            continue
        j = load(os.path.join(DATA, f))
        if not j or not j.get("rows"):
            continue
        rows = {}
        for r in j["rows"]:
            c = r.get("code")
            if not c or c in rows:
                continue
            # 只统计沪深主板/创业板/科创板，剔除退市整理与 ST（接口已过滤，这里再兜一层）
            if "ST" in (r.get("name") or "").upper() or "退" in (r.get("name") or ""):
                continue
            rows[c] = r
        if len(rows) < 5:      # 明显残缺的日子不要
            continue
        out.append((m.group(1), rows))
    return out


def build(days_n=23):
    days = load_days()
    if len(days) < 3:
        raise SystemExit("涨停池历史不足，先跑 node scripts\\fetch_ths_zt.js 2026-12-23 26")

    # ---- 1. 逐日自算连续涨停数 ----
    consec = {}          # date -> {code: n}
    prev = None
    for ymd, rows in days:
        cur = {}
        for code, r in rows.items():
            if prev is None:
                n = int(r.get("lbc") or 1)          # 窗口外无历史，首日用接口值兜底
            else:
                n = prev.get(code, 0) + 1
            cur[code] = max(n, 1)
        consec[ymd] = cur
        prev = cur

    # ---- 1b. 「N 天 M 板」：每个票的涨停日序列（全量交易日索引） ----
    hist = {}                                   # code -> [day_index,...]
    for i, (ymd, rows) in enumerate(days):
        for code in rows:
            hist.setdefault(code, []).append(i)

    def nb_at(code, i):
        """在 day_index=i 这天，返回 (N, M, 首板 index)；不足 2 板返回 None。"""
        bs = hist.get(code) or []
        if not bs or bs[-1] < i:
            return None
        k = 0
        while k < len(bs) and bs[k] <= i:
            k += 1
        j = k - 1
        while j > 0 and (bs[j] - bs[j - 1]) <= NB_GAP:
            j -= 1
        seq = [b for b in bs[j:k] if b >= i - NB_SPAN + 1]
        if len(seq) < 2:
            return None
        N, M = i - seq[0] + 1, len(seq)
        return (N, M, seq[0]) if M < N else None      # 全连续＝连板，交给上面的口径

    win = days[-days_n:]
    w0 = len(days) - len(win)                   # 窗口首日在全量序列里的下标
    ymd_list = [d[0] for d in win]
    if len(ymd_list) < 3:
        raise SystemExit("窗口内交易日太少")

    def md(ymd):
        return "%d.%d" % (int(ymd[4:6]), int(ymd[6:8]))

    def iso(ymd):
        return "%s-%s-%s" % (ymd[:4], ymd[4:6], ymd[6:8])

    def wd(ymd):
        return WD[dt.date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:8])).weekday()]

    # ---- 2. 链条：窗口内曾到 2 板及以上的票 ----
    chains = {}
    for ymd, rows in win:
        for code, r in rows.items():
            n = consec[ymd][code]
            c = chains.setdefault(code, dict(code=code, name=r.get("name") or "",
                                             pts=[], hi=0, hiDate="", theme="", last=0))
            c["pts"].append((ymd, n))
            if n > c["hi"]:
                c["hi"] = n
                c["hiDate"] = ymd
                c["theme"] = reason_head(r.get("reason"))
            if n >= 2:
                c["last"] = n
    chains = {k: v for k, v in chains.items() if v["hi"] >= 2}

    # ---- 3. 每格填人 ----
    rows_out = []
    for i, (ymd, rows) in enumerate(win):
        nxt = consec[ymd_list[i + 1]] if i + 1 < len(ymd_list) else {}
        cells, more = {}, {}
        maxl = 0
        for code, r in rows.items():
            n = consec[ymd][code]
            maxl = max(maxl, n)
            # 2 板以上全留；1 板只留「次日真的晋到 2 板」的首板（斜线链条的起点）
            keep = n >= 2 or (n == 1 and nxt.get(code) == 2)
            if not keep:
                continue
            cells.setdefault(n, []).append(dict(
                n=r.get("name") or code, c=code, lbc=n,
                amt=round((r.get("amount") or 0) / 1e8, 2),
                fbt=hhmm(r.get("fbt")), rec=1 if r.get("zbc") else 0,
                why=r.get("reason") or "",
                nb=dict(n=nb[0], m=nb[1]) if (nb := nb_at(code, w0 + i)) else None,
            ))
        out_cells = {}
        for k, arr in cells.items():
            arr.sort(key=lambda x: (-x["amt"], x["fbt"] or "99:99"))
            more[str(k)] = max(len(arr) - CELL_CAP, 0)
            out_cells[str(k)] = arr
        zt = len(rows)
        lb = len([1 for code in rows if consec[ymd][code] >= 2])
        rows_out.append(dict(d=iso(ymd), md=md(ymd), wd=wd(ymd), zt=zt, lb=lb,
                             max=maxl, cells=out_cells, more=more))

    # ---- 3b. 「N 天 M 板」记录（断板走趋势）：以窗口内最近一次涨停为锚 ----
    last_i = len(days) - 1
    trend = []
    for code, bs in hist.items():
        i = bs[-1]
        if i < w0:                                  # 窗口内没板，不看
            continue
        v = nb_at(code, i)
        if not v:
            continue
        N, M, first_i = v
        r = days[i][1].get(code) or {}
        trend.append(dict(
            name=r.get("name") or code, code=code, n=N, m=M, broke=N - M,
            start=md(days[first_i][0]), last=md(days[i][0]),
            ago=last_i - i, today=1 if i == last_i else 0,
            lb=consec[days[i][0]].get(code, 1),
            why=reason_head(r.get("reason")),
        ))
    trend.sort(key=lambda x: (-x["today"], x["ago"], -x["m"], -x["n"]))
    trend_stat = dict(today=len([x for x in trend if x["today"]]),
                      d5=len([x for x in trend if x["ago"] <= 4]),
                      all=len(trend))

    # ---- 4. 头部：高度 / 龙头 / 一句话 ----
    last = rows_out[-1]
    prevr = rows_out[-2] if len(rows_out) > 1 else None
    dzt = last["zt"] - prevr["zt"] if prevr else 0
    dlb = last["lb"] - prevr["lb"] if prevr else 0
    dmax = last["max"] - prevr["max"] if prevr else 0

    lrows = load(os.path.join(DATA, "zt_ths_%s.json" % ymd_list[-1])).get("rows", [])
    top = [r for r in lrows if consec[ymd_list[-1]].get(r.get("code"), 1) == last["max"]]
    top.sort(key=lambda r: (-(r.get("amount") or 0), str(r.get("fbt") or "9")))
    leader = None
    if top:
        leader = dict(name=top[0].get("name"), code=top[0].get("code"),
                      lbc=last["max"], why=top[0].get("reason") or "")

    if dmax > 0 and dlb >= 0 and dzt > 0:
        tag, tcls = "高度打开 · 接力顺畅", "up"
    elif dzt > 0 and dlb <= 0:
        tag, tcls = "修复只来一半", "warn"
    elif dzt > 0 and dlb > 0:
        tag, tcls = "接力修复", "acc"
    elif dzt <= 0 and dlb <= 0:
        tag, tcls = "退潮未止", "dn"
    else:
        tag, tcls = "分歧中继", "warn"

    # 晋级率：昨日连板票今天还在板上的比例
    promo = None
    if len(ymd_list) >= 2:
        y1, y2 = ymd_list[-2], ymd_list[-1]
        prev_lb = [c for c in consec[y1] if consec[y1][c] >= 2]
        if prev_lb:
            cont = [c for c in prev_lb if c in consec[y2]]
            promo = dict(prev=len(prev_lb), cont=len(cont),
                         rate=round(len(cont) * 100.0 / len(prev_lb)))
    # 断板：昨天还连板、今天不在池子里
    broken = []
    if len(ymd_list) >= 2:
        y1, y2 = ymd_list[-2], ymd_list[-1]
        nm = {r.get("code"): r.get("name") for r in load(os.path.join(DATA, "zt_ths_%s.json" % y1)).get("rows", [])}
        for c in consec[y1]:
            if consec[y1][c] >= 2 and c not in consec[y2]:
                broken.append(dict(name=nm.get(c, c), code=c, lbc=consec[y1][c]))
        broken.sort(key=lambda x: -x["lbc"])

    # ---- 5. 链条摘要：最近一段连续涨停（起点＝首板那天） ----
    order = {d: i for i, d in enumerate(ymd_list)}
    chain_out = []
    for c in chains.values():
        pts = c["pts"]
        j = None
        for i in range(len(pts) - 1, -1, -1):
            if pts[i][1] >= 2:
                j = i
                break
        if j is None:
            continue
        i = j
        while i - 1 >= 0 and pts[i - 1][1] + 1 == pts[i][1] and order.get(pts[i][0], 0) - order.get(pts[i - 1][0], 0) == 1:
            i -= 1
        start, endd = pts[i], pts[j]
        alive = endd[0] == ymd_list[-1]
        broke = ""
        if not alive:
            k = order.get(endd[0])
            if k is not None and k + 1 < len(ymd_list):
                broke = md(ymd_list[k + 1])
        chain_out.append(dict(
            name=c["name"], code=c["code"], hi=endd[1], theme=c["theme"],
            start=md(start[0]), end=md(endd[0]), lastB=endd[1],
            alive=alive, broke=broke,
        ))
    chain_out.sort(key=lambda x: (not x["alive"], -x["hi"], x["start"]))

    maxl = max(r["max"] for r in rows_out)
    levels = list(range(1, min(max(maxl, 5), LEVEL_CAP) + 1))

    res = dict(
        generated=dt.datetime.now(TZ).strftime("%Y-%m-%d %H:%M"),
        window=dict(start=iso(ymd_list[0]), end=iso(ymd_list[-1]), days=len(ymd_list),
                    label="%s~%s" % (md(ymd_list[0]), md(ymd_list[-1]))),
        head=dict(date=last["md"], wd=last["wd"], maxLbc=last["max"], leader=leader,
                  tag=tag, tagCls=tcls, zt=last["zt"], lb=last["lb"],
                  lbRaw=(load(os.path.join(DATA, "zt_ths_%s.json" % ymd_list[-1])) or {}).get("lb"),
                  dzt=dzt, dlb=dlb, dmax=dmax, promo=promo, trend=trend_stat),
        levels=levels, rows=rows_out, chains=chain_out, broken=broken[:8],
        trend=trend[:80],
        rule=dict(span=NB_SPAN, gap=NB_GAP),
        caliber=("只统计最高板：连板高度按「逐日连续涨停」自算（昨天在涨停池→今天+1，否则重置为 1），"
                 "接口 high_days 的「N 天 M 板」不当作连板；不计反包、不计 ST/退市整理；"
                 "1 板列只保留次日真的晋到 2 板的首板，其余首板只在当日统计里计数。"
                 "所以本表「连板 %d 只」会少于短线页的接口口径「连板 %s 只」（后者把 N 天 M 板也计入）。"
                 "「N 天 M 板」另算一套：相邻两板间隔 ≤%d 个交易日就连记、跨度 ≤%d 个交易日，"
                 "M<N 即断过板走趋势——表里打 ◆、下方「X 天 X 板」板块按最近涨停日归组记录。"
                 "数据来自同花顺涨停池（每日收盘快照），仅作复盘记录，不构成投资建议。" % (
                     last["lb"], (load(os.path.join(DATA, "zt_ths_%s.json" % ymd_list[-1])) or {}).get("lb"),
                     NB_GAP, NB_SPAN)),
    )
    return res


def main():
    n = 23
    if "--days" in sys.argv:
        try:
            n = int(sys.argv[sys.argv.index("--days") + 1])
        except Exception:
            pass
    res = build(n)
    io.open(os.path.join(SITE, "ladder.json"), "w", encoding="utf-8").write(
        json.dumps(res, ensure_ascii=False, indent=1))
    io.open(os.path.join(SITE, "ladder.js"), "w", encoding="utf-8").write(
        "window.LADDER=" + json.dumps(res, ensure_ascii=False) + ";")
    print("窗口 %s~%s（%d 个交易日） 最高 %d 板 龙头 %s 链条 %d 条" % (
        res["window"]["start"], res["window"]["end"], res["window"]["days"],
        res["head"]["maxLbc"], (res["head"]["leader"] or {}).get("name", "-"), len(res["chains"])))
    for r in res["rows"][-6:]:
        cells = " ".join("%s板:%s" % (k, ",".join(x["n"] for x in r["cells"][k]))
                         for k in sorted(r["cells"], key=lambda s: -int(s)))
        print("  %s %s 涨停%2d 连板%2d 高%d | %s" % (r["md"], r["wd"], r["zt"], r["lb"], r["max"], cells))


if __name__ == "__main__":
    main()
