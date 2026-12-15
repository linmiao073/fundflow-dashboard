# -*- coding: utf-8 -*-
"""
calibrate_bottom.py —— 底部甄别系统的阈值标定工具

做法：先把所有板块、所有历史交易日的原始特征算一遍（贵，一次性），
再在一组参数组合上快速重算"是否触发 + 后续 5/10/20 日收益"，
用真实的远期收益来选阈值，而不是拍脑袋。

用法：python calibrate_bottom.py
输出：屏幕上打印每组参数的触发次数 / 胜率 / 平均收益 / 跑赢基准比例
"""
import json
import io
import os
import statistics

import build_bottom as bb

HORIZONS = (5, 10, 20)
LOOKBACK_DAYS = 420          # 回看多少个交易日
FEATS = ("dd", "p250", "p60", "lift", "r10", "r20", "upDays", "maxDay", "r2",
         "slopeAnn", "volRatio", "amt20", "higherLow", "volCompress")


def build_table():
    kl = json.load(io.open(bb.KLINE, encoding="utf-8"))
    flows = json.load(io.open(bb.FLOW, encoding="utf-8"))
    rows = []
    for name, b in kl["boards"].items():
        b["name"] = name
        n = len(b["close"])
        if n < bb.P["min_bars"] + max(HORIZONS) + 5:
            continue
        f = flows.get(name) or {}
        for i in range(n - LOOKBACK_DAYS, n - max(HORIZONS)):
            if i < bb.P["min_bars"] - 1:
                continue
            r = bb.evaluate(b, f, i)
            if not r:
                continue
            r["fwd"] = [b["close"][i + h] / b["close"][i] - 1 for h in HORIZONS]
            r["idx"] = i
            rows.append(r)
    return rows


def score(r, cfg):
    """按配置重算评分（只含价量 A/B/C），返回到 100 分制"""
    A = 0
    A += 14 if r["dd"] >= 40 else 12 if r["dd"] >= 35 else 9 if r["dd"] >= cfg["dd_min"] else 0
    A += 13 if r["p250"] <= 15 else 10 if r["p250"] <= 22 else 7 if r["p250"] <= cfg["p250_max"] else 0
    A += 7 if r["p60"] <= 25 else 5 if r["p60"] <= 35 else 3 if r["p60"] <= 40 else 0
    A += 6 if 2 <= r["lift"] <= 8 else 5 if r["lift"] <= 15 else 3 if r["lift"] <= cfg["lift_max"] else 0
    B = (7 if r["ma20up"] else 0) + (6 if r["higherLow"] else 0) + (5 if r["aboveMa20"] else 0) + \
        (4 if r["volCompress"] else 0) + (3 if r["offLow"] else 0)
    C = 0
    C += 8 if cfg["r10_min"] <= r["r10"] <= 10 else 5 if 10 < r["r10"] <= cfg["r10_max"] else 0
    C += 4 if r["upDays"] >= 6 else 2 if r["upDays"] == 5 else 0
    C += 4 if r["maxDay"] <= 4.5 else 2 if r["maxDay"] <= 6 else 0
    C += 5 if (r["r2"] >= 0.55 and 0 < r["slopeAnn"] <= 120) else 3 if (r["r2"] >= 0.40 and 0 < r["slopeAnn"] <= 150) else 0
    C += 2 if r["volRatio"] <= 2.2 else 0
    return (A + B + C) / 90 * 100


def gates_ok(r, cfg):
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
    return True


def run(rows, cfg, label):
    picks = [r for r in rows if gates_ok(r, cfg) and score(r, cfg) >= cfg["thr"]]
    # 同一板块连续达标只算第一次
    best = {}
    for r in picks:
        k = r["name"]
        if k not in best or r["idx"] < best[k]["idx"]:
            best[k] = r
    sel = sorted(best.values(), key=lambda r: r["idx"])
    res = {"label": label, "n": len(sel)}
    for hi, h in enumerate(HORIZONS):
        vals = [r["fwd"][hi] for r in sel]
        if not vals:
            res[f"h{h}"] = "—"
            continue
        res[f"h{h}"] = "n=%d 胜%.0f%% 均%+.1f%% 中%+.1f%%" % (
            len(vals), 100 * sum(1 for v in vals if v > 0) / len(vals),
            100 * statistics.mean(vals), 100 * statistics.median(vals))
    print("%-22s 触发%4d | %s | %s | %s" % (label, res["n"], res.get("h5"), res.get("h10"), res.get("h20")))
    return res


def main():
    print("building feature table ...")
    rows = build_table()
    print("rows =", len(rows))
    base = {}
    for hi, h in enumerate(HORIZONS):
        v = sorted(r["fwd"][hi] for r in rows)
        base[h] = v[len(v) // 2]
    print("全样本中位:", {h: round(base[h] * 100, 2) for h in HORIZONS})

    configs = []
    for amt in (15, 25, 40):
        for dd in (25, 30):
            for thr in (70, 75, 80):
                configs.append(dict(min_amt20=amt, dd_min=dd, p250_max=35,
                                    lift_min=2, lift_max=25, r10_min=2, r10_max=18,
                                    r20_veto=35, day_drop_veto=-6.0, thr=thr))
    for c in configs:
        run(rows, c, f"amt{c['min_amt20']/1e8:.0f} dd{c['dd_min']:.2f} thr{c['thr']}")


if __name__ == "__main__":
    main()

