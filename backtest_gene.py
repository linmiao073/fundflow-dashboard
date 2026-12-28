#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
backtest_gene.py —— 涨停基因 + 位置惩罚 的历史回测（可复现）

对本地涨停池窗口内的每一个交易日 d：
  1. 取 d 日涨停池作为候选；
  2. 只用「截至 d 日」的日线算基因（不看未来），位置惩罚用 d 与 d-1 的封单/换手；
  3. 用 d+1 的真实涨跌幅检验分组效果。

同时对照两组 commonly-used 信号：
  A. 封单绝对额分档  vs  B. 封单/流通市值比分档 —— 看哪个更能预测次日晋级。

用法：python3 backtest_gene.py [--days 23] [--workers 12]
输出：backtest_gene.json（供文档/页面引用），stdout 打印摘要。
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import build_gene as BG

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, 'collectors', 'data')


def load_pools():
    pools = {}
    for f in sorted(os.listdir(DATA)):
        m = re.match(r'zt_ths_(\d{8})\.json$', f)
        if not m:
            continue
        j = json.load(open(os.path.join(DATA, f), encoding='utf-8'))
        rows = [r for r in (j.get('rows') or [])
                if 'ST' not in (r.get('name') or '').upper()]
        if rows:
            pools[m.group(1)] = {r['code']: r for r in rows}
    return pools


CACHE = os.path.join(DATA, 'kline_cache')
HOSTS = ('https://ifzq.gtimg.cn/appstock/app/fqkline/get?param={sym},day,,,{n},qfq',
         'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={sym},day,,,{n},qfq')


def fetch_ohlc(sym, n=320):
    """多域名回退 + 本地缓存：接口偶发 501 时不至于整轮回测报废"""
    os.makedirs(CACHE, exist_ok=True)
    cf = os.path.join(CACHE, sym + '.json')
    if os.path.exists(cf):
        try:
            j = json.load(open(cf, encoding='utf-8'))
            if j.get('bars') and j['bars'][-1]['d'] >= '2026-12-25':
                return j['bars']
        except Exception:
            pass
    for tpl in HOSTS:
        url = tpl.format(sym=sym, n=n)
        for i in range(2):
            try:
                req = urllib.request.Request(url, headers={
                    'User-Agent': 'Mozilla/5.0', 'Referer': 'https://gu.qq.com/'})
                raw = json.loads(urllib.request.urlopen(req, timeout=12).read().decode('utf-8', 'ignore'))
                d = (raw.get('data') or {}).get(sym) or {}
                arr = d.get('qfqday') or d.get('day') or []
                out = []
                for it in arr:
                    if len(it) >= 5:
                        out.append({'d': it[0], 'o': float(it[1]), 'c': float(it[2]),
                                    'h': float(it[3]), 'l': float(it[4])})
                if out:
                    json.dump({'bars': out}, open(cf, 'w', encoding='utf-8'))
                    return out
                break
            except Exception:
                time.sleep(0.4 * (i + 1))
    return []


def em_pool(ymd):
    return BG.em_pool(ymd)


def agg(vals):
    if not vals:
        return None
    v = sorted(vals)
    return {'n': len(v), 'mean': round(sum(v) / len(v), 2),
            'med': round(v[len(v) // 2], 2),
            'worst': round(v[0], 2),
            'p10': round(v[max(0, int(len(v) * 0.1) - 1)], 2)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--days', type=int, default=23)
    ap.add_argument('--workers', type=int, default=12)
    args = ap.parse_args()

    pools = load_pools()
    dates = sorted(pools)[-args.days:]
    if len(dates) < 3:
        print('样本不足')
        return 1
    codes = sorted({c for d in dates for c in pools[d]})
    print('[bt] 窗口 %s~%s（%d 日），去重个股 %d 只' % (dates[0], dates[-1], len(dates), len(codes)))

    kl = {}

    def work(c):
        sym = BG.sym_of(c)
        return c, (fetch_ohlc(sym) if sym else [])

    t0 = time.time()
    done = [0]

    def work(c):
        sym = BG.sym_of(c)
        r = (c, fetch_ohlc(sym) if sym else [])
        done[0] += 1
        if done[0] % 150 == 0:
            print('[bt] 日线 %d/%d  %.0fs' % (done[0], len(codes), time.time() - t0), flush=True)
        return r

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        for c, bars in ex.map(work, codes):
            kl[c] = bars
    print('[bt] 日线取完 %.1fs，成功 %d/%d' % (time.time() - t0, sum(1 for v in kl.values() if v), len(codes)))

    em = {}
    with ThreadPoolExecutor(max_workers=6) as ex:
        for ymd, p in zip(dates, ex.map(em_pool, dates)):
            em[ymd] = p
    print('[bt] 东财池 %d/%d 日可用' % (sum(1 for v in em.values() if v), len(dates)))

    groups = {}
    seal_abs = {}
    seal_ratio = {}
    rows_out = []

    for i, ymd in enumerate(dates[:-1]):
        nxt = dates[i + 1]
        dstr = '%s-%s-%s' % (ymd[:4], ymd[4:6], ymd[6:])
        prev = pools.get(dates[i - 1]) if i else None
        for code, r in pools[ymd].items():
            bars = [b for b in kl.get(code, []) if b['d'] <= dstr]
            if len(bars) < 40:
                continue
            nb = [b for b in kl[code] if b['d'] > dstr]
            if not nb:
                continue
            n1 = nb[0]
            ret1 = (n1['c'] / bars[-1]['c'] - 1) * 100
            open1 = (n1['o'] / bars[-1]['c'] - 1) * 100
            high1 = (n1['h'] / bars[-1]['c'] - 1) * 100
            g = BG.gene_of([(b['d'], b['c']) for b in bars], BG.limit_rate(code, r.get('name')))
            if not g:
                continue
            e = {'lbRaw': r.get('lbc'), 'seal': (r.get('amount') or 0) / 1e8,
                 'turn': r.get('turnover'), 'zbc': r.get('zbc'), 'nb': None}
            pos, tags, extra = BG.position_penalty(e, g, (prev or {}).get(code))
            g['posTag'] = ' · '.join(tags)
            score, grade, verdict, why = BG.judge(g, pos)
            up = code in pools[nxt]

            for key, val in (('verdict:' + verdict, ret1), ('grade:' + grade, ret1),
                             ('pos>=18' if pos >= 18 else 'pos<18', ret1)):
                groups.setdefault(key, []).append(val)
            groups.setdefault('open:' + verdict, []).append(open1)
            groups.setdefault('high:' + verdict, []).append(high1)
            groups.setdefault('zt:' + verdict, []).append(100.0 if up else 0.0)
            groups.setdefault('bad:' + verdict, []).append(100.0 if ret1 <= -7 else 0.0)

            # 封单绝对额 vs 封单/流通市值
            seal = (r.get('amount') or 0) / 1e8
            ltsz = ((em.get(ymd) or {}).get(code) or {}).get('ltsz')
            b1 = ('<0.3亿' if seal < 0.3 else '0.3-0.6亿' if seal < 0.6 else
                  '0.6-1亿' if seal < 1 else '1-2亿' if seal < 2 else '≥2亿')
            seal_abs.setdefault(b1, []).append(100.0 if up else 0.0)
            if ltsz:
                ratio = seal / (ltsz / 1e8) * 100
                b2 = ('<1%' if ratio < 1 else '1-2%' if ratio < 2 else
                      '2-4%' if ratio < 4 else '4-8%' if ratio < 8 else '≥8%')
                seal_ratio.setdefault(b2, []).append(100.0 if up else 0.0)
            rows_out.append({'d': ymd, 'c': code, 'n': r.get('name'), 'v': verdict,
                             'g': grade, 'pos': pos, 's': score, 'raw': g['scoreRaw'],
                             'n250': g['n250'], 'win1': g['win1'], 'prem1': g['prem1'],
                             'r5': g.get('r5'), 'lb': r.get('lbc') or 1,
                             'mx': max((x.get('lbc') or 1) for x in pools[ymd].values()),
                             'zbc': r.get('zbc') or 0, 'seal': round(seal, 2),
                             'sr': round(seal / (ltsz / 1e8) * 100, 2) if ltsz else None,
                             'r1': round(ret1, 2), 'o1': round(open1, 2),
                             'h1': round(high1, 2), 'up': up})

    def show(k):
        a = agg(groups.get(k, []))
        return a

    print('\n=== 次日收盘收益（%d 个样本日）===' % (len(dates) - 1))
    for v in ('保留', '降级', '剔除'):
        a = show('verdict:' + v)
        z = show('zt:' + v)
        b = show('bad:' + v)
        o = show('open:' + v)
        h = show('high:' + v)
        if a:
            print('%-4s n=%-4d 均值%6.2f%% 中位%6.2f%% 最差%7.2f%% | 次日涨停%5.1f%% 大跌(≤-7%%)%5.1f%% | 竞价均%5.2f%% 盘中最高均%5.2f%%'
                  % (v, a['n'], a['mean'], a['med'], a['worst'], z['mean'], b['mean'], o['mean'], h['mean']))
    for k in ('pos>=18', 'pos<18'):
        a = show(k)
        if a:
            print('%-8s n=%-4d 均值%6.2f%% 最差%7.2f%%' % (k, a['n'], a['mean'], a['worst']))
    for g in ('A', 'B', 'C'):
        a = show('grade:' + g)
        if a:
            print('等级 %s n=%-4d 均值%6.2f%%' % (g, a['n'], a['mean']))

    print('\n=== 封单绝对额 → 次日晋级率 ===')
    for k in ('<0.3亿', '0.3-0.6亿', '0.6-1亿', '1-2亿', '≥2亿'):
        v = seal_abs.get(k) or []
        if v:
            print('  %-9s n=%-4d 晋级 %5.1f%%' % (k, len(v), sum(v) / len(v)))
    print('=== 封单/流通市值 → 次日晋级率 ===')
    for k in ('<1%', '1-2%', '2-4%', '4-8%', '≥8%'):
        v = seal_ratio.get(k) or []
        if v:
            print('  %-9s n=%-4d 晋级 %5.1f%%' % (k, len(v), sum(v) / len(v)))

    byday = {}
    for r in rows_out:
        byday.setdefault(r['d'], []).append(r)
    ds = sorted(byday)
    mood = {}
    for i, d in enumerate(ds):
        if i:
            p = byday[ds[i - 1]]
            mood[d] = {'prevUp': round(100 * sum(x['up'] for x in p) / len(p), 1),
                       'prevZb': round(100 * sum(1 for x in p if x['zbc'] > 0) / len(p), 1),
                       'prevN': len(p)}
    out = {'mood': mood, 'window': {'start': dates[0], 'end': dates[-1], 'days': len(dates)},
           'samples': len(rows_out),
           'groups': {k: agg(v) for k, v in groups.items()},
           'sealAbs': {k: {'n': len(v), 'rate': round(sum(v) / len(v), 1)} for k, v in seal_abs.items()},
           'sealRatio': {k: {'n': len(v), 'rate': round(sum(v) / len(v), 1)} for k, v in seal_ratio.items()},
           'rows': rows_out}
    with open(os.path.join(HERE, 'backtest_gene.json'), 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
    print('\n[bt] 写出 backtest_gene.json（%d 条样本）' % len(rows_out))
    return 0


if __name__ == '__main__':
    sys.exit(main())
