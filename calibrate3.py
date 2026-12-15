# -*- coding: utf-8 -*-
"""calibrate3.py —— 试"右侧确认/极温和/更深低位"三类变体"""
import statistics
import build_bottom as bb
from calibrate_bottom import build_table, HORIZONS
from calibrate2 import gates, BASE


def run(rows, cfg, extra, label):
    sel = [r for r in rows if gates(r, cfg) and extra(r)]
    first = {}
    for r in sel:
        k = r["name"]
        if k not in first or r["idx"] < first[k]["idx"]:
            first[k] = r
    sel = list(first.values())
    line = ["", 0]
    cells = []
    for hi, h in enumerate(HORIZONS):
        vals = [r["fwd"][hi] for r in sel]
        cells.append("—" if not vals else "胜%2.0f%% 均%+.2f%% 中%+.2f%%" % (
            100 * sum(1 for v in vals if v > 0) / len(vals),
            100 * statistics.mean(vals), 100 * statistics.median(vals)))
    print("%-28s n=%3d | %s | %s | %s" % (label, len(sel), cells[0], cells[1], cells[2]))


def main():
    rows = build_table()
    print("rows", len(rows))
    run(rows, BASE, lambda r: True, "基线")
    run(rows, BASE, lambda r: r["brk20"], "基线+突破20日高")
    run(rows, BASE, lambda r: r["brk20"] and r["vr10"] >= 1.1, "基线+突破20日高+量价")
    run(rows, BASE, lambda r: r["brk60"], "基线+突破60日高")
    run(rows, BASE, lambda r: r["maxDay"] <= 3 and r["upDays"] >= 6, "基线+极温和(单日≤3)")
    run(rows, BASE, lambda r: 3 <= r["r10"] <= 8, "基线+10日涨3-8%")
    run(rows, BASE, lambda r: r["p250"] <= 15, "基线+分位≤15")
    run(rows, BASE, lambda r: r["amt20"] >= 40, "基线+成交额≥40亿")
    run(rows, BASE, lambda r: r["brk20"] and r["p250"] <= 20 and r["vr10"] >= 1.0,
        "基线+突破+分位≤20+量价")
    strict = dict(BASE, thr=78)
    run(rows, strict, lambda r: r["brk20"] and r["vr10"] >= 1.05 and r["upDays"] >= 6,
        "thr78+突破+量价+收阳6")


if __name__ == "__main__":
    main()
