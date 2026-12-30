#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pick_system.py —— 次日接力选股系统 v1

设计前提全部来自前两轮踩过的坑，不是拍脑袋：
  L1 情绪 >> 个股：冷/温/热三档次日全体均值 0.86% / 1.68% / 5.76%。先择时，再选股。
  L2 收益必须按能成交的口径算：T 日涨停买不进，一律假设「T+1 竞价买入」，
     开盘即一字涨停的直接判定买不到、剔除出样本。
  L3 基因分不是越高越好（85+ 反而最差），所以基因只做否决项，不做排序分。
  L4 相对封单（封单/流通盘）比封单绝对额单调；但 ≥8% 是小盘一字锁死陷阱。
  L5 龙头只认「当日唯一最高板」，并列最高板里混着跟风。
  L6 断板走趋势（接口 N 板但连续板只剩 1）是全场最差的一类，直接排除。
  L7 阈值只在前 2/3 样本上选，后 1/3 做样本外检验，不许全样本调参。

用法：
  python3 pick_system.py            # 回测 + 输出最新一日选股
  python3 pick_system.py --date 2026-12-28
产物：pick.json / pick.js（供 pick.html 渲染）
"""
import argparse
import collections
import json
import os
import sys
from datetime import datetime, timezone, timedelta

import build_gene as BG

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, 'collectors', 'data')
CACHE = os.path.join(DATA, 'kline_cache')
CST = timezone(timedelta(hours=8))


# ---------------------------------------------------------------- 数据
def load_pools():
    pools = {}
    for f in sorted(os.listdir(DATA)):
        if not (f.startswith('zt_ths_') and f.endswith('.json')):
            continue
        j = json.load(open(os.path.join(DATA, f), encoding='utf-8'))
        rows = [r for r in (j.get('rows') or [])
                if 'ST' not in (r.get('name') or '').upper() and '退' not in (r.get('name') or '')]
        if rows:
            pools[f[7:15]] = {r['code']: r for r in rows}
    return pools


def load_ohlc():
    kl = {}
    for f in os.listdir(CACHE):
        if not f.endswith('.json'):
            continue
        b = json.load(open(os.path.join(CACHE, f), encoding='utf-8')).get('bars') or []
        if b and 'o' in b[-1]:
            kl[f[:-5]] = {x['d']: x for x in b}
    return kl


def share_map():
    """流通股本 = 东财某日流通市值 / 当日收盘。股本相对稳定，
    这样就能把只有近两周才有的市值数据，外推到整个回测窗口。"""
    sh = {}
    for f in sorted(os.listdir(DATA)):
        if not (f.startswith('zt_em_') and f.endswith('.json')):
            continue
        ymd = f[6:14]
        dstr = '%s-%s-%s' % (ymd[:4], ymd[4:6], ymd[6:])
        pool = json.load(open(os.path.join(DATA, f), encoding='utf-8')).get('pool') or {}
        for c, p in pool.items():
            sym = BG.sym_of(c)
            k = load_ohlc_one(sym)
            bar = (k or {}).get(dstr)
            if bar and bar.get('c') and (p.get('ltsz') or 0) > 0:
                sh.setdefault(c, []).append(p['ltsz'] / bar['c'])
    return {c: sum(v) / len(v) for c, v in sh.items()}


_OHLC_ONE = {}
_FETCHED = set()


def fetch_ohlc(sym, n=320):
    """CI 上没有本地缓存时现取。多域名回退，取到就落缓存，避免重复请求。"""
    import urllib.request
    import time as _t
    hosts = ('https://ifzq.gtimg.cn/appstock/app/fqkline/get?param={sym},day,,,{n},qfq',
             'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={sym},day,,,{n},qfq')
    for tpl in hosts:
        for i in range(2):
            try:
                req = urllib.request.Request(tpl.format(sym=sym, n=n), headers={
                    'User-Agent': 'Mozilla/5.0', 'Referer': 'https://gu.qq.com/'})
                raw = json.loads(urllib.request.urlopen(req, timeout=12).read().decode('utf-8', 'ignore'))
                d = (raw.get('data') or {}).get(sym) or {}
                arr = d.get('qfqday') or d.get('day') or []
                out = [{'d': it[0], 'o': float(it[1]), 'c': float(it[2]),
                        'h': float(it[3]), 'l': float(it[4])} for it in arr if len(it) >= 5]
                if out:
                    try:
                        os.makedirs(CACHE, exist_ok=True)
                        json.dump({'bars': out}, open(os.path.join(CACHE, sym + '.json'), 'w', encoding='utf-8'))
                    except Exception:
                        pass
                    return out
                break
            except Exception:
                _t.sleep(0.4 * (i + 1))
    return []


def fetch_ohlc_sina(sym, n=320):
    """腾讯被 WAF 封时的兜底：新浪日线（不复权，仅用于取收盘价/日期）。"""
    import urllib.request
    try:
        url = ('https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/'
               'CN_MarketData.getKLineData?symbol=%s&scale=240&ma=no&datalen=%d' % (sym, n))
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0',
                                                  'Referer': 'https://finance.sina.com.cn/'})
        arr = json.loads(urllib.request.urlopen(req, timeout=12).read().decode('utf-8', 'ignore'))
        out = [{'d': it['day'][:10], 'o': float(it['open']), 'c': float(it['close']),
                'h': float(it['high']), 'l': float(it['low'])} for it in arr if it.get('day')]
        if out:
            try:
                os.makedirs(CACHE, exist_ok=True)
                json.dump({'bars': out}, open(os.path.join(CACHE, sym + '.json'), 'w', encoding='utf-8'))
            except Exception:
                pass
            return out
    except Exception:
        pass
    return []


def load_ohlc_one(sym, need_upto=None):
    if sym in _OHLC_ONE and (need_upto is None or sym in _FETCHED or not need_upto):
        v = _OHLC_ONE[sym]
        if v and (need_upto is None or max(v) >= need_upto):
            return v
    p = os.path.join(CACHE, sym + '.json')
    v = None
    if os.path.exists(p):
        b = json.load(open(p, encoding='utf-8')).get('bars') or []
        if b and 'o' in b[-1]:
            v = {x['d']: x for x in b}
    if (v is None or (need_upto and max(v) < need_upto)) and sym not in _FETCHED:
        _FETCHED.add(sym)
        b = fetch_ohlc(sym)
        if not b or (need_upto and max(x['d'] for x in b) < need_upto):
            b2 = fetch_ohlc_sina(sym)
            if b2 and (not b or max(x['d'] for x in b2) > max(x['d'] for x in b)):
                b = b2
        if b:
            v = {x['d']: x for x in b}
    _OHLC_ONE[sym] = v
    return v


def fbt_hm(v):
    try:
        return datetime.fromtimestamp(int(v), CST).strftime('%H:%M')
    except Exception:
        return ''


def consec_lb(pools, dates, code, ymd):
    i = dates.index(ymd)
    n = 0
    while i >= 0 and code in pools[dates[i]]:
        n += 1
        i -= 1
    return n


# ---------------------------------------------------------------- 特征
def features(pools, dates, shares, ymd):
    """当日每只涨停票的因子。全部只用「当日收盘已知」的信息。"""
    i = dates.index(ymd)
    dstr = '%s-%s-%s' % (ymd[:4], ymd[4:6], ymd[6:])
    today = pools[ymd]
    prev = pools.get(dates[i - 1]) if i else {}
    mx = max((r.get('lbc') or 1) for r in today.values())
    mxcnt = sum(1 for r in today.values() if (r.get('lbc') or 1) == mx)

    # L1 情绪：昨日池今天的晋级率 + 昨日炸板率
    up = len(set(today) & set(prev))
    rate = round(up * 100.0 / len(prev), 1) if prev else None
    zb = round(sum(1 for r in prev.values() if (r.get('zbc') or 0) > 0) * 100.0 / len(prev), 1) if prev else None
    mood = {'rate': rate, 'zb': zb, 'prevN': len(prev), 'up': up,
            'temp': ('冷' if rate < 18 else '热' if rate >= 28 else '温') if rate is not None else '未知'}

    out = []
    for code, r in today.items():
        sym = BG.sym_of(code)
        k = load_ohlc_one(sym, need_upto=dstr)
        if not k:
            continue
        ds = sorted(d for d in k if d <= dstr)
        if len(ds) < 40:
            continue
        cur_c = (k.get(dstr) or {}).get('c')
        if not cur_c:
            continue
        bars = [(d, k[d]['c']) for d in ds]
        g = BG.gene_of(bars, BG.limit_rate(code, r.get('name')))
        if not g:
            continue
        seal = (r.get('amount') or 0) / 1e8
        pr = prev.get(code)
        e = {'lbRaw': r.get('lbc'), 'lbLocal': consec_lb(pools, dates, code, ymd),
             'seal': seal, 'turn': r.get('turnover'), 'zbc': r.get('zbc'),
             'mxDay': mx, 'mxCnt': mxcnt}
        pos, tags, extra = BG.position_penalty(e, g, pr)
        shares_n = shares.get(code)
        ltsz = shares_n * cur_c / 1e8 if shares_n else None
        sr = round(seal / ltsz * 100, 2) if ltsz else None
        out.append({
            'c': code, 'n': r.get('name'), 'd': ymd,
            'lb': r.get('lbc') or 1, 'llb': e['lbLocal'], 'mx': mx, 'mxcnt': mxcnt,
            'lead': bool((r.get('lbc') or 1) >= 3 and (r.get('lbc') or 1) == mx and mxcnt == 1),
            'broken': bool((r.get('lbc') or 1) >= 3 and e['lbLocal'] == 1),
            'seal': round(seal, 2), 'sr': sr, 'ltsz': round(ltsz, 1) if ltsz else None,
            'turn': r.get('turnover'), 'zbc': r.get('zbc') or 0,
            'fbt': fbt_hm(r.get('fbt')), 'type': r.get('type'),
            'why': (r.get('reason') or '')[:28],
            'n250': g['n250'], 'n60': g['n60'], 'win1': g['win1'], 'prem1': g['prem1'],
            'raw': g['scoreRaw'], 'pos': pos, 'posTags': tags, 'r5': g.get('r5'),
            'close': cur_c, 'rate': BG.limit_rate(code, r.get('name')),
        })
    return out, mood


# ---------------------------------------------------------------- 规则
def veto(x, mood, sr_min):
    """硬否决。注意：这里只保留在「竞价买入」口径下仍然成立的几条。
    上一版照搬 close-to-close 结论去排除高位跟风，实测反而把赚钱的票筛掉了。"""
    if x['n250'] == 0:
        return '近一年零涨停，无接力基因'
    if x['n250'] >= 3 and x['win1'] is not None and x['win1'] < 0.45:
        return '涨停即出货：次日胜率 %d%%' % round(x['win1'] * 100)
    if x['broken']:
        return '断板走趋势：连续板只剩 1，回测最差一类'
    if x['type'] == '一字板':
        return '一字板，次日买不进'
    if x['raw'] >= 85:
        return '历史妖股（基因 %.0f）：刚被炒过，可成交口径下最弱' % x['raw']
    if 10 <= x['pos'] < 18:
        return '半山腰位置（扣 %d）：训练集这一档均值仅 +0.06%%' % x['pos']
    if x['sr'] is not None and x['sr'] >= 8:
        return '封单占盘 %.1f%%，小盘锁死陷阱' % x['sr']
    return None


def score(x):
    """排序分。权重方向全部来自「竞价买入」口径的训练集扫描：
    尾盘封板 +3.10% > 早封 +0.30%（早封的溢价在竞价就被吃光），
    炸过 1 次 +2.03% > 没炸 +0.84%（分歧票次日才有空间）。"""
    s = 0.0
    f = x['fbt'] or ''
    if f >= '13:30':
        s += 16
    elif f >= '10:30':
        s += 9
    elif f >= '09:45':
        s += 2
    else:
        s -= 2
    if x['zbc'] == 1:
        s += 8
    if x['turn'] is not None and 5 <= x['turn'] < 15:
        s += 6
    if x['raw'] < 70:
        s += 4
    if x['lead']:
        s += 8
    if x['lb'] == 1:
        s += 4
    if x['sr'] is not None and x['sr'] >= 2:
        s += 4
    return round(s, 1)


def select(feats, mood, sr_min, topn, mood_min):
    if mood['rate'] is None:
        return [], '空仓：缺昨日涨停池，温度未知'
    if mood['rate'] < mood_min:
        return [], '空仓：%s市（昨日 %d 只涨停只晋级 %d 只，%.1f%%），不做接力' % (
            mood['temp'], mood['prevN'], mood['up'], mood['rate'])
    ok = []
    for x in feats:
        v = veto(x, mood, sr_min)
        x['veto'] = v
        if not v:
            x['score'] = score(x)
            ok.append(x)
    ok.sort(key=lambda z: -z['score'])
    return ok[:topn], None


# ---------------------------------------------------------------- 评估
def exits(x, kl):
    """T+1 竞价买入。开盘即一字涨停 → 买不到，剔除。"""
    sym = BG.sym_of(x['c'])
    k = load_ohlc_one(sym)
    if not k:
        return None
    ds = sorted(d for d in k if d > '%s-%s-%s' % (x['d'][:4], x['d'][4:6], x['d'][6:]))
    if not ds:
        return None
    b1 = k[ds[0]]
    o, c, h, l = b1['o'], b1['c'], b1['h'], b1['l']
    if o >= x['close'] * (1 + x['rate'] / 100 - 0.002):
        return None                                  # 一字开盘，买不进
    r_close = (c / o - 1) * 100
    tp = 5.0
    r_tp = tp if h >= o * (1 + tp / 100) else r_close
    sl = -5.0
    if l <= o * (1 + sl / 100):
        r_both = sl                                  # 同日既触止损又触止盈，保守判止损
    elif h >= o * (1 + tp / 100):
        r_both = tp
    else:
        r_both = r_close
    r_next = None
    if len(ds) > 1:
        r_next = (k[ds[1]]['o'] / o - 1) * 100
    return {'close': round(r_close, 2), 'tp': round(r_tp, 2),
            'both': round(r_both, 2), 'next': round(r_next, 2) if r_next is not None else None,
            'open_gap': round((o / x['close'] - 1) * 100, 2)}


def stat(vals):
    v = [x for x in vals if x is not None]
    if not v:
        return None
    v.sort()
    return {'n': len(v), 'mean': round(sum(v) / len(v), 2), 'med': round(v[len(v) // 2], 2),
            'win': round(100 * sum(1 for x in v if x > 0) / len(v), 1),
            'worst': round(v[0], 2), 'best': round(v[-1], 2)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--date', default='')
    args = ap.parse_args()

    pools = load_pools()
    # 当日同花顺文件还没落地时，用东财池兜底（口径已对齐）
    tgt = args.date.replace('-', '')
    if tgt and tgt not in pools:
        em = BG.em_pool(tgt)
        if em:
            pools[tgt] = {c: {'code': c, 'name': p.get('n'), 'lbc': p.get('lbc'),
                              'highDays': '%d天%d板' % ((p.get('zttj') or {}).get('days') or 1,
                                                       (p.get('zttj') or {}).get('ct') or 1),
                              'fbt': p.get('fbt'), 'zbc': p.get('zbc'), 'pct': p.get('zdp'),
                              'turnover': p.get('hs'), 'amount': p.get('fund'),
                              'reason': p.get('hybk'), 'type': '换手板'} for c, p in em.items()}
            print('[pick] %s 用东财涨停池兜底 %d 只' % (tgt, len(em)))
    dates = sorted(pools)
    shares = share_map()
    print('[pick] 窗口 %s~%s（%d 日），流通股本覆盖 %d 只' % (dates[0], dates[-1], len(dates), len(shares)))

    days = []
    for ymd in dates[:-1]:
        f, mood = features(pools, dates, shares, ymd)
        days.append({'d': ymd, 'f': f, 'mood': mood})
    cut = int(len(days) * 2 / 3)
    train, test = days[:cut], days[cut:]
    print('[pick] 训练 %s~%s（%d 日）／样本外 %s~%s（%d 日）'
          % (train[0]['d'], train[-1]['d'], len(train), test[0]['d'], test[-1]['d'], len(test)))

    def run(ds, sr_min, topn, mood_min, gap=6.0):
        rows, ndays = [], 0
        for d in ds:
            picks, _ = select(d['f'], d['mood'], sr_min, topn, mood_min)
            if picks:
                ndays += 1
            for x in picks:
                ex = exits(x, None)
                if ex and ex['open_gap'] <= gap:
                    rows.append(dict(x, **ex))
        return rows, ndays

    def sc(rows, key='close'):
        return stat([r[key] for r in rows])

    print('\n=== 训练集：情绪闸门定在哪 ===')
    best = None
    for mood_min in (18, 28):
        rows, nd = run(train, 1.0, 3, mood_min)
        s = sc(rows)
        hot = sum(1 for d in train if d['mood']['temp'] == '热')
        if not s:
            print('  情绪线%2d%% → 无交易' % mood_min)
            continue
        print('  情绪线%2d%%  出手 %d 天  n=%-3d 均%6.2f%% 胜率%5.1f%% 最差%7.2f%%'
              % (mood_min, nd, s['n'], s['mean'], s['win'], s['worst']))
        if best is None or s['mean'] > best[0]['mean']:
            best = (s, mood_min)
    if not best:
        print('训练样本不足')
        return 1
    _, MOOD_MIN = best
    SR_MIN, TOPN, GAP = 1.0, 3, 6.0
    print('  → 选中情绪线 %d%%（其余为空仓日）' % MOOD_MIN)

    def report(name, ds):
        rows, nd = run(ds, SR_MIN, TOPN, MOOD_MIN)
        base = []
        for d in ds:
            for x in d['f']:
                ex = exits(x, None)
                if ex:
                    base.append(dict(x, **ex))
        print('\n--- %s ---' % name)
        print('  出手 %d/%d 天' % (nd, len(ds)))
        for k, lab in (('close', '竞价买→当日收盘卖'), ('tp', '挂+5%止盈否则收盘'),
                       ('next', '竞价买→次日开盘卖')):
            s = sc(rows, k)
            if s:
                print('  %-20s n=%-3d 均%6.2f%% 中位%6.2f%% 胜率%5.1f%% 最差%7.2f%%'
                      % (lab, s['n'], s['mean'], s['med'], s['win'], s['worst']))
        b = stat([r['close'] for r in base])
        if b:
            print('  基准·全池同口径      n=%-4d 均%6.2f%% 胜率%5.1f%% 最差%7.2f%%'
                  % (b['n'], b['mean'], b['win'], b['worst']))
        return rows, nd, b

    tr_rows, tr_nd, tr_base = report('训练集', train)
    te_rows, te_nd, te_base = report('样本外（阈值未动）', test)

    hot_tr = sum(1 for d in train if d['mood']['temp'] == '热')
    hot_te = sum(1 for d in test if d['mood']['temp'] == '热')
    print('\n[警示] 热市独立样本：训练 %d 天、样本外 %d 天。天数太少，边际未获证明。' % (hot_tr, hot_te))

    target = tgt if tgt in pools else dates[-1]
    f, mood = features(pools, dates, shares, target)
    picks, empty = select(f, mood, SR_MIN, TOPN, MOOD_MIN)
    for x in f:
        if 'veto' not in x:
            x['veto'] = veto(x, mood, SR_MIN)
        x.setdefault('score', None)
    f.sort(key=lambda z: (z['veto'] is not None, -(z['score'] if z['score'] is not None else -99)))

    out = {
        'date': '%s-%s-%s' % (target[:4], target[4:6], target[6:]),
        'generated': datetime.now(CST).strftime('%Y-%m-%d %H:%M'),
        'mood': mood, 'empty': empty,
        'params': {'srMin': SR_MIN, 'moodMin': MOOD_MIN, 'topN': TOPN, 'gapMax': GAP,
                   'train': [train[0]['d'], train[-1]['d']], 'test': [test[0]['d'], test[-1]['d']],
                   'hotTrain': hot_tr, 'hotTest': hot_te},
        'exec': {
            'buy': '次日 09:25 竞价定价后决策，09:30 前按开盘价附近买入；高开超过 %.0f%% 放弃' % GAP,
            'size': '单票不超过总仓 1/3，热市最多 3 只；温市冷市一律空仓',
            'stop': '跌破买入价 5% 无条件走；盘中冲到 +5% 先减一半，余下收盘了结',
            'note': '止损口径在回测里反而拉低均值（日内波动先扫止损再拉升），所以止损是风控不是增益，别指望它提高收益',
        },
        'picks': picks, 'all': f,
        'backtest': {
            'train': {k: stat([r[k] for r in tr_rows]) for k in ('close', 'tp', 'next')},
            'test': {k: stat([r[k] for r in te_rows]) for k in ('close', 'tp', 'next')},
            'trainDays': tr_nd, 'testDays': te_nd,
            'baseline': {'train': tr_base, 'test': te_base},
            'testRows': [{k: r[k] for k in ('d', 'c', 'n', 'score', 'sr', 'lb', 'fbt', 'close', 'tp', 'open_gap')}
                         for r in te_rows],
            'trainRows': [{k: r[k] for k in ('d', 'c', 'n', 'score', 'sr', 'lb', 'fbt', 'close', 'tp', 'open_gap')}
                          for r in tr_rows],
        },
        'lessons': [
            '先择时再选股：热市 +2.82%／温市 +0.68%／冷市 -0.37%（训练、竞价买入口径），情绪比任何个股因子都强。',
            '收益一律按「次日竞价买入」算，开盘一字涨停判买不到并剔除——上一版 +4% 的成绩换成这个口径只剩 +1.38%。',
            '口径换了，因子方向也会换：早封板次日只有 +0.30%，尾盘封板 +3.10%；炸过 1 次 +2.03% 好过没炸 +0.84%。',
            '基因只做否决项：85 分以上的历史妖股在可成交口径下最弱（+0.97%）。',
            '位置 10~17 分的「半山腰」最差（+0.06%），而不是越高越差——照搬上一版的高位一刀切会筛错。',
            '断板走趋势、一字板、小盘锁死（封单占盘≥8%）一律排除。',
            '阈值只在前 2/3 样本选，后 1/3 只看不碰；样本外没有热市，系统就应全程空仓。',
        ],
        'warning': '热市独立样本只有 %d 天（样本外 %d 天）。天数远少于笔数，边际尚未证明，'
                   '这套系统当前的主要价值是「告诉你什么时候不该动手」。' % (hot_tr, hot_te),
    }
    body = json.dumps(out, ensure_ascii=False, separators=(',', ':'))
    open(os.path.join(HERE, 'pick.json'), 'w', encoding='utf-8').write(body)
    open(os.path.join(HERE, 'pick.js'), 'w', encoding='utf-8').write('window.PICK = ' + body + ';\n')
    print('\n[pick] %s 温度%s（昨晋级 %s%%）→ %s'
          % (out['date'], mood['temp'], mood['rate'], empty or ('选出 %d 只' % len(picks))))
    for x in picks:
        print('   %-6s 分%.1f 封单/盘%s%% %s板 首封%s %s'
              % (x['n'], x['score'], x['sr'], x['lb'], x['fbt'], '龙头' if x['lead'] else ''))
    print('[pick] 写出 pick.json (%.1fKB)' % (len(body) / 1024))
    return 0


if __name__ == '__main__':
    sys.exit(main())
