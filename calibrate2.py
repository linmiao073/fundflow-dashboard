# -*- coding: utf-8 -*-
"""calibrate2.py —— 在基础门槛上试不同的"质量滤网"，看哪组真的有远期超额"""
import json
import statistics
import io

import build_bottom as bb
from calibrate_bottom import build_table, score, HORIZONS

BASE = dict(min_amt20=15, dd_min=25, p250_max=35, lift_min=2, lift_max=25,
            r10_min=2, r10_max=18, r20_veto=35, day_drop_veto=-6.0, thr=75)


def gates(r, cfg):
    if r["amt20"] < cfg["min_amt20"]:
        return False
    if r["dd"] < cfg["dd_min"] or r["p250"] > cfg["p250_max"]:
        return False
    if not (cfg["lift_min"] <= r["lift"] <= cfg["lift_max"]):
        return False
    if r["r20"] > cfg["r20_veto"] or r["minDay3"] <= cfg["day_drop_veto"]:
        return False
    if r["ma60down"]:
        return False
    return score(r, cfg) >= cfg["thr"]


def eval_set(rows, cfg, extra, label, med_by_date=None):
    med_by_date = med_by_date or {}
    sel = []
    for r in rows:
        if not gates(r, cfg):
            continue
        if not extra(r, med_by_date):
            continue
        sel.append(r)
    first = {}
    for r in sel:
        k = r["name"]
        if k not in first or r["idx"] < first[k]["idx"]:
            first[k] = r
    sel = list(first.values())
    out = [label, len(sel)]
    for hi, h in enumerate(HORIZONS):
        vals = [r["fwd"][hi] for r in sel]
        if not vals:
            out.append("—")
            continue
        out.append("胜%2.0f%% 均%+.2f%% 中%+.2f%%" % (
            100 * sum(1 for v in vals if v > 0) / len(vals),
            100 * statistics.mean(vals), 100 * statistics.median(vals)))
    print("%-30s n=%3d | %s | %s | %s" % tuple(out))
    return sel


def main():
    rows = build_table()
    print("rows", len(rows))
    # 同一天全样本 r10 中位数
    by_date = {}
    for r in rows:
        by_date.setdefault(r["date"], []).append(r["r10"])
    med_by_date = {d: statistics.median(v) for d, v in by_date.items()}

    yes = lambda r, m: True
    eval_set(rows, BASE, yes, "基线")
    eval_set(rows, BASE, lambda r, m: r["vr10"] >= 1.1, "基线+量价配合1.1")
    eval_set(rows, BASE, lambda r, m: r["vr10"] >= 1.2, "基线+量价配合1.2")
    eval_set(rows, BASE, lambda r, m: r["ma120up"], "基线+MA120上翘")
    eval_set(rows, BASE, lambda r, m: r["atrRatio"] <= 0.9, "基线+波动收缩0.9")
    eval_set(rows, BASE, lambda r, m: r["r10"] > m.get(r["date"], 0), "基线+强于当日中位")
    eval_set(rows, BASE, lambda r, m: r["vr10"] >= 1.1 and r["ma120up"], "基线+量价+MA120")
    eval_set(rows, BASE, lambda r, m: r["vr10"] >= 1.1 and r["atrRatio"] <= 0.9, "基线+量价+收缩")
    eval_set(rows, BASE, lambda r, m: r["vr10"] >= 1.1 and r["r10"] > m.get(r["date"], 0), "基线+量价+强于中位")
    eval_set(rows, BASE, lambda r, m: r["vr10"] >= 1.2 and r["ma120up"] and r["atrRatio"] <= 0.95,
             "基线+量价1.2+MA120+收缩")
    # 阈值放宽一档看样本量
    loose = dict(BASE, thr=70)
    eval_set(rows, loose, lambda r, m: r["vr10"] >= 1.2 and r["ma120up"] and r["atrRatio"] <= 0.95,
             "thr70+量价1.2+MA120+收缩")
    # 更严格的低位
    low = dict(BASE, dd_min=30, p250_max=25, thr=75)
    eval_set(rows, low, lambda r, m: r["vr10"] >= 1.1 and r["ma120up"], "更低位+量价+MA120")


if __name__ == "__main__":
    main()
