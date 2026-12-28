#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_gene.py —— 涨停基因 · 复盘二次筛

作用：把每天复盘产出的「候选股」（连板梯队今日涨停 / 短线题材代表 / 打板板块个股 /
资金榜 / 养鱼池个股）全部过一道「涨停基因」校验，输出 gene.json + gene.js。

涨停基因（Gene）= 这只票历史上「能不能涨停、涨停后能不能站住」的能力，用近一年
前复权日线自算，共 5 个维度：
  1. n250  近 250 交易日涨停次数
  2. n60   近 60 交易日涨停次数
  3. last  最近一次涨停距今天数
  4. maxlb 近 250 交易日最长连板高度
  5. prem1/win1 涨停次日平均涨幅 / 次日胜率（溢价能力，最关键的「接力基因」）
  6. prem5 涨停后 5 日平均涨幅

评分 0~100，等级 A/B/C，结论 保留 / 降级 / 剔除。

用法：
  FLOW_DATA_DIR=... python3 build_gene.py            # 默认取 data.json 的日期
  python3 build_gene.py --date 2026-12-25 --workers 8
"""
import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_JSON = os.path.join(HERE, 'gene.json')
OUT_JS = os.path.join(HERE, 'gene.js')

BARS = 260          # 取多少根日线（约一年）
N250 = 250
N60 = 60

KLINE_TPL = ('https://ifzq.gtimg.cn/appstock/app/fqkline/get'
             '?param={sym},day,,,{n},qfq')
KLINE_ALT = ('https://web.ifzq.gtimg.cn/appstock/app/fqkline/get'
             '?param={sym},day,,,{n},qfq')


# ---------------------------------------------------------------- 基础工具
def read_json(path):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return None


def sym_of(code):
    code = str(code).strip()
    if code.startswith(('6', '9')):
        return 'sh' + code
    if code.startswith(('4', '8')):
        return 'bj' + code
    if code.startswith(('0', '3', '2')):
        return 'sz' + code
    return None


def limit_rate(code, name):
    """涨停幅度（%）：主板 10、创业板/科创 20、北交所 30、ST 5"""
    name = (name or '').upper().replace(' ', '')
    if 'ST' in name or '退' in name:
        return 5.0
    c = str(code)
    if c.startswith(('300', '301', '302', '688', '689')):
        return 20.0
    if c.startswith(('4', '8')):
        return 30.0
    return 10.0


KCACHE = os.path.join(HERE, 'collectors', 'data', 'kline_cache')


def fetch_kline_sohu(code):
    """第三数据源兜底：搜狐日线自带涨跌幅，按涨跌幅反推前复权收盘，
    与腾讯 qfq 的相对涨跌一致，涨停判定不受除权影响。"""
    import re as _re
    u = ('https://q.stock.sohu.com/hisHq?code=cn_%s&start=20250901&end=20991231'
         '&stat=1&order=D&period=d&rt=jsonp' % code)
    try:
        req = urllib.request.Request(u, headers={
            'User-Agent': 'Mozilla/5.0', 'Referer': 'https://q.stock.sohu.com/'})
        t = urllib.request.urlopen(req, timeout=15).read().decode('gbk', 'ignore')
        j = json.loads(_re.sub(r'^callback\(|\)$', '', t.strip()))
        hq = (j[0] or {}).get('hq') or []
        rows = []
        for it in hq:
            try:
                rows.append((it[0], float(it[2]), float(str(it[4]).replace('%', ''))))
            except Exception:
                continue
        if len(rows) < 40:
            return []
        adj = [0.0] * len(rows)
        adj[0] = rows[0][1]
        for i in range(1, len(rows)):
            adj[i] = adj[i - 1] / (1 + rows[i][2] / 100.0)
        out = [(rows[i][0], round(adj[i], 4)) for i in range(len(rows))]
        out.reverse()
        return out
    except Exception:
        return []


def fetch_kline(sym, bars=BARS, retry=2, code=None):
    # 本地缓存优先：接口偶发 501/限流时不至于整页空白，也让回测与复盘共用同一份数据
    cf = os.path.join(KCACHE, sym + '.json')
    cached = read_json(cf) or {}
    cb = [(b['d'], b['c']) for b in (cached.get('bars') or []) if b.get('c')]
    for tpl in (KLINE_TPL, KLINE_ALT):
      url = tpl.format(sym=sym, n=bars)
      for i in range(retry + 1):
        try:
            req = urllib.request.Request(url, headers={
                'User-Agent': 'Mozilla/5.0', 'Referer': 'https://gu.qq.com/'})
            with urllib.request.urlopen(req, timeout=15) as r:
                raw = json.loads(r.read().decode('utf-8', 'ignore'))
            d = (raw.get('data') or {}).get(sym) or {}
            arr = d.get('qfqday') or d.get('day') or []
            out = []
            for it in arr:
                if len(it) < 3:
                    continue
                out.append((it[0], float(it[2]) if it[2] not in ('', None) else None))
            good = [x for x in out if x[1]]
            if good:
                try:
                    os.makedirs(KCACHE, exist_ok=True)
                    with open(cf, 'w', encoding='utf-8') as f:
                        json.dump({'bars': [{'d': d, 'c': c} for d, c in good]}, f)
                except Exception:
                    pass
                return good
            break
        except Exception:
            if i < retry:
                time.sleep(0.6 * (i + 1))
    if cb:
        return cb
    alt = fetch_kline_sohu(code or sym[2:])
    if alt:
        try:
            os.makedirs(KCACHE, exist_ok=True)
            with open(cf, 'w', encoding='utf-8') as f:
                json.dump({'bars': [{'d': d, 'c': c} for d, c in alt], 'src': 'sohu'}, f)
        except Exception:
            pass
    return alt


def em_pool(ymd):
    """东财涨停池：补流通市值（同花顺池没有市值字段），用于算相对封单"""
    cf = os.path.join(HERE, 'collectors', 'data', 'zt_em_%s.json' % ymd)
    old = read_json(cf) or {}
    if old.get('pool'):
        return old['pool']
    url = ('https://push2ex.eastmoney.com/getTopicZTPool'
           '?ut=7eea3edcaed734bea9cbfc24409ed989&dpt=wz.ztzt'
           '&Pageindex=0&pagesize=300&sort=fbt%3Aasc&date=' + str(ymd))
    try:
        req = urllib.request.Request(url, headers={
            'User-Agent': 'Mozilla/5.0', 'Referer': 'https://quote.eastmoney.com/'})
        with urllib.request.urlopen(req, timeout=15) as r:
            j = json.loads(r.read().decode('utf-8', 'ignore'))
        dd = j.get('data') or {}
        out = {p['c']: p for p in (dd.get('pool') or [])}
        # 接口偶发返回残缺 body（只回半截、字段串行），条数对不上就不落缓存
        if out and dd.get('tc') and len(out) != dd['tc']:
            return {}
        if out:
            try:
                with open(cf, 'w', encoding='utf-8') as f:
                    json.dump({'date': str(ymd), 'pool': out}, f, ensure_ascii=False)
            except Exception:
                pass
        return out
    except Exception:
        return {}


# ---------------------------------------------------------------- 基因计算
def gene_of(bars, rate):
    """bars: [(day, close)]，最后一根为最新交易日"""
    n = len(bars)
    if n < 30:
        return None
    closes = [b[1] for b in bars]
    rets = [None] + [(closes[i] / closes[i - 1] - 1) * 100 if closes[i - 1] else None
                     for i in range(1, n)]
    thr = rate - 0.2                      # 留 0.2pp 容差（四舍五入/复权残差）
    zt = [i for i in range(n) if rets[i] is not None and rets[i] >= thr]

    lo250 = max(0, n - N250)
    lo60 = max(0, n - N60)
    z250 = [i for i in zt if i >= lo250]
    z60 = [i for i in zt if i >= lo60]

    # 连板高度
    maxlb, cur, prev = 1 if z250 else 0, 0, -5
    for i in z250:
        cur = cur + 1 if i - prev == 1 else 1
        maxlb = max(maxlb, cur)
        prev = i

    # 溢价能力（涨停后的次日/5日）
    p1, p5 = [], []
    for i in zt:
        if i + 1 < n and closes[i]:
            p1.append((closes[i + 1] / closes[i] - 1) * 100)
        if i + 5 < n and closes[i]:
            p5.append((closes[i + 5] / closes[i] - 1) * 100)

    n250, n60 = len(z250), len(z60)
    last = (n - 1 - z250[-1]) if z250 else None
    prem1 = round(sum(p1) / len(p1), 2) if p1 else None
    win1 = round(sum(1 for x in p1 if x > 0) / len(p1), 3) if p1 else None
    prem5 = round(sum(p5) / len(p5), 2) if p5 else None
    r5 = round((closes[-1] / closes[-6] - 1) * 100, 1) if n >= 6 and closes[-6] else None
    r10 = round((closes[-1] / closes[-11] - 1) * 100, 1) if n >= 11 and closes[-11] else None

    # 评分
    s_cnt = min(n250, 8) / 8 * 30
    s_recent = min(n60, 4) / 4 * 20
    if last is None:
        s_fresh = 0
    elif last <= 3:
        s_fresh = 15
    elif last <= 5:
        s_fresh = 13
    elif last <= 10:
        s_fresh = 11
    elif last <= 20:
        s_fresh = 8
    elif last <= 40:
        s_fresh = 5
    else:
        s_fresh = 0
    s_lb = 15 if maxlb >= 4 else 12 if maxlb == 3 else 9 if maxlb == 2 else 4 if maxlb == 1 else 0
    s_prem = (0.0 if prem1 is None else max(0.0, min(1.0, (prem1 + 3) / 9)) * 10) + \
             (0.0 if win1 is None else max(0.0, min(1.0, (win1 - 0.3) / 0.5)) * 10)
    score = round(min(100.0, s_cnt + s_recent + s_fresh + s_lb + s_prem), 1)

    return {
        'n250': n250, 'n60': n60, 'last': last, 'maxlb': maxlb,
        'prem1': prem1, 'win1': win1, 'prem5': prem5, 'r5': r5, 'r10': r10,
        'scoreRaw': score,
        'bars': n, 'rate': rate, 'ztdays': [bars[i][0] for i in z250][-5:],
    }


# ---------------------------------------------------------------- 位置惩罚
POS_CAP = 40          # 最多扣 40 分
POS_DOWN = 18         # 扣分 ≥18 直接降级（高位不接力）


def position_penalty(e, g, prev):
    """位置风险：基因说的是「历史上能不能涨停」，位置说的是「现在站在哪」。
    高度 / 5 日涨幅 / 封单缩水 / 换手放大 / 炸板，五项累加扣分，封顶 POS_CAP。"""
    pts, tags = 0, []

    # 1) 当前高度（接口口径含 N 天 M 板，取三者最大，宁可高估）
    h = max(e.get('lbRaw') or 0, e.get('lbLocal') or 0,
            int((e.get('nb') or '0天0板').split('天')[1].replace('板', '') or 0) if e.get('nb') else 0)
    if h >= 5:
        pts += 18; tags.append('%d板高位' % h)
    elif h == 4:
        pts += 14; tags.append('4板高位')
    elif h == 3:
        pts += 8; tags.append('3板')
    elif h == 2:
        pts += 3; tags.append('2板')

    # 2) 近 5 日涨幅（对所有候选都可算，不只涨停票）
    r5 = g.get('r5')
    if r5 is not None:
        if r5 >= 50:
            pts += 12; tags.append('5日+%.0f%%' % r5)
        elif r5 >= 35:
            pts += 9; tags.append('5日+%.0f%%' % r5)
        elif r5 >= 25:
            pts += 6; tags.append('5日+%.0f%%' % r5)
        elif r5 >= 15:
            pts += 3; tags.append('5日+%.0f%%' % r5)

    # 3) 封单缩水（今日 vs 昨日，两天都涨停才有）
    chg = None
    if prev and (prev.get('amount') or 0) > 0 and (e.get('seal') or 0) > 0:
        chg = round((e['seal'] / ((prev['amount'] or 0) / 1e8) - 1) * 100)
        if chg <= -60:
            pts += 8; tags.append('封单%d%%' % chg)
        elif chg <= -30:
            pts += 4; tags.append('封单%d%%' % chg)

    # 4) 换手放大（分歧兑现）
    tx = None
    if prev and (prev.get('turnover') or 0) > 0 and (e.get('turn') or 0) > 0:
        tx = round(e['turn'] / prev['turnover'], 1)
        if tx >= 5:
            pts += 6; tags.append('换手%.1f倍' % tx)
        elif tx >= 3:
            pts += 3; tags.append('换手%.1f倍' % tx)

    # 5) 炸板
    zbc = e.get('zbc') or 0
    if zbc >= 2:
        pts += 4; tags.append('炸%d次' % zbc)
    elif zbc == 1:
        pts += 2; tags.append('炸1次')

    # 6) 龙头豁免：当日最高板且高度≥3 的，是资金公认的总龙头，
    #    回测里这类次日晋级 40.6%（非最高板只有 25.3%），一刀切重罚会误杀。
    # 只认「唯一最高板」：并列最高板里混着跟风，回测晋级 31.6%、大跌 15.8%，
    # 唯一最高板才是 53.8% / 7.7%。
    lead = bool(h >= 3 and e.get('mxDay') and h >= e['mxDay'] and e.get('mxCnt') == 1)
    if lead and pts:
        cut = round(pts * 0.4)
        tags.append('龙头减免-%d' % (pts - cut))
        pts = cut
    broken = bool((e.get('lbRaw') or 0) >= 3 and (e.get('lbLocal') or 0) == 1)
    if broken:
        tags.append('断板走趋势')
    return min(POS_CAP, pts), tags, {'h': h, 'sealChg': chg, 'turnX': tx,
                                    'lead': lead, 'broken': broken}


def judge(g, pos, down=None, sr=None):
    """位置惩罚后的最终分、等级与结论。down 由市场温度决定，sr=封单/流通盘%"""
    down = POS_DOWN if down is None else down
    score = round(max(0.0, g['scoreRaw'] - pos), 1)
    n250, win1, prem1 = g['n250'], g['win1'], g['prem1']
    if n250 == 0:
        grade = 'C'
    elif score >= 70 and n250 >= 3 and (win1 or 0) >= 0.55:
        grade = 'A'
    elif score >= 50:
        grade = 'B'
    else:
        grade = 'C'

    if n250 == 0:
        verdict, why = '剔除', '近一年没有涨停，题材接力无基因'
    elif pos >= down:
        verdict, why = '降级', '高位不接力：位置扣 %d 分（今日线 %d），基因再好也不追' % (pos, down)
    elif n250 >= 3 and win1 is not None and win1 < 0.45:
        verdict, why = '降级', '涨停即出货：次日胜率 %d%%' % round(win1 * 100)
    elif sr is not None and sr < 1:
        verdict, why = '降级', '封单薄：只占流通盘 %.2f%%，次日晋级率仅 13%%' % sr
    elif grade == 'C':
        verdict, why = '降级', '基因偏弱（分 %s）' % score
    else:
        verdict, why = '保留', '近一年 %d 次涨停 · 次日均 %s%%' % (n250, prem1 if prem1 is not None else '—')
    return score, grade, verdict, why


def market_mood(today_rows, prev_rows):
    """接力温度：只用「昨日已知」的信息，不含未来函数。
    回测（22 日 1764 样本）：昨日晋级率 <18% 的冷市，次日全体均值仅 0.86%、
    大跌率 13%+；≥28% 的热市均值 5.76%、大跌率 2.1%。情绪比个股分数重要得多。"""
    if not prev_rows:
        return {'ok': False, 'temp': '未知', 'down': POS_DOWN, 'gate': False,
                'note': '缺昨日涨停池，温度未知，按常温处理'}
    tc = set(today_rows or {})
    pc = set(prev_rows)
    up = len(tc & pc)
    rate = round(up * 100.0 / len(pc), 1)
    zb = round(sum(1 for r in prev_rows.values() if (r.get('zbc') or 0) > 0) * 100.0 / len(pc), 1)
    mx = max((r.get('lbc') or 1) for r in prev_rows.values())
    temp = '冷' if rate < 18 else ('热' if rate >= 28 else '温')
    down = 12 if temp == '冷' else POS_DOWN
    note = {'冷': '冷市：昨日 %d 只涨停只晋级 %d 只（%.1f%%），今天不接力，只看不动手' % (len(pc), up, rate),
            '温': '温市：昨日晋级率 %.1f%%，可做但只做龙头与厚封单，降级线收紧到 %d 分' % (rate, down),
            '热': '热市：昨日晋级率 %.1f%%，赚钱效应在，正常接力' % rate}[temp]
    return {'ok': True, 'prevN': len(pc), 'prevUp': up, 'rate': rate, 'zb': zb,
            'prevMax': mx, 'temp': temp, 'down': down, 'gate': temp == '冷', 'note': note,
            'gateNote': '冷市硬空仓在回测里把保留组均值从 3.43% 抬到 4.02%、大跌率 5.4%→3.5%，'
                        '但 8 个冷市日里有 7 天次日仍是正的（均值优势几乎全靠 12-03 那天躲过 -3%）——它买的是尾部保护，不是胜率。默认不开。'}


# ---------------------------------------------------------------- 候选池
def collect_candidates(date):
    """从各复盘产物里抓个股候选，返回 {code: entry}"""
    picks = {}

    def add(code, name, src, **kw):
        code = str(code or '').strip()
        if not code or not code.isdigit() or len(code) != 6:
            return
        e = picks.setdefault(code, {'c': code, 'n': name or '', 'src': []})
        if name and not e.get('n'):
            e['n'] = name
        if src not in e['src']:
            e['src'].append(src)
        for k, v in kw.items():
            if v not in (None, '', 0) and e.get(k) in (None, '', 0):
                e[k] = v

    D = read_json(os.path.join(HERE, 'data.json')) or {}
    L = read_json(os.path.join(HERE, 'ladder.json')) or {}
    F = read_json(os.path.join(HERE, 'fishpond.json')) or {}

    # 1) 今日涨停池（含首板，复盘最先要看的一档）
    zt_path = os.path.join(HERE, 'collectors', 'data',
                           'zt_ths_%s.json' % str(date or '').replace('-', ''))
    if not os.path.exists(zt_path):
        d = ((L.get('window') or {}).get('end') or '').replace('-', '')
        zt_path = os.path.join(HERE, 'collectors', 'data', 'zt_ths_%s.json' % d)
    zt = read_json(zt_path) or {}
    if not (zt.get('rows') or []):
        # 同花顺当日文件还没落地时，用东财涨停池兜底（口径已对齐）
        ymd0 = str(date or '').replace('-', '')
        em = em_pool(ymd0) if ymd0.isdigit() else {}
        if em:
            rows = [{'code': p['c'], 'name': p.get('n'), 'lbc': p.get('lbc'),
                     'highDays': '%d天%d板' % ((p.get('zttj') or {}).get('days') or 1,
                                              (p.get('zttj') or {}).get('ct') or 1),
                     'fbt': p.get('fbt'), 'zbc': p.get('zbc'), 'pct': p.get('zdp'),
                     'turnover': p.get('hs'), 'amount': p.get('fund'),
                     'reason': p.get('hybk'), 'type': '换手板'} for p in em.values()]
            zt = {'date': ymd0, 'rows': rows, 'src': '东财兜底'}
            print('[gene] 同花顺当日池缺失，改用东财涨停池 %d 只' % len(rows))
    mx_day = max([(r.get('lbc') or 1) for r in (zt.get('rows') or [])] or [0])
    mx_cnt = sum(1 for r in (zt.get('rows') or []) if (r.get('lbc') or 1) == mx_day)
    for r in (zt.get('rows') or []):
        add(r.get('code'), r.get('name'), '今日涨停池', lbRaw=r.get('lbc'),
            why=r.get('reason'), zbc=r.get('zbc'), turn=r.get('turnover'),
            seal=round((r.get('amount') or 0) / 1e8, 2), high=(r.get('highDays') or ''),
            mxDay=mx_day, mxCnt=mx_cnt, zttj=r.get('type'))

    # 2) 连板梯队：最新一日的涨停/连板股（补 lb / 断板信息）
    end = ((L.get('window') or {}).get('end') or '')[:10].replace('-', '')
    for row in (L.get('rows') or []):
        if str(row.get('d', '')).replace('-', '') != end:
            continue
        for lb, arr in (row.get('cells') or {}).items():
            for s in arr:
                add(s.get('c'), s.get('n'), '连板梯队', lbLocal=int(lb), why=s.get('why'))
    # N天M板（断板走趋势）标注
    nb_map = {}
    for t in (L.get('trend') or []):
        if t.get('today'):
            nb_map[t.get('code')] = '%d天%d板' % (t.get('n') or 0, t.get('m') or 0)
            add(t.get('code'), t.get('name'), '连板梯队', lbLocal=t.get('lb'))
    for code, nb in nb_map.items():
        if code in picks:
            picks[code]['nb'] = nb

    # 3) 短线题材代表股
    for th in (D.get('themes') or []):
        for s in (th.get('reps') or []):
            add(s.get('code'), s.get('name'), '题材代表', lb=s.get('lb'),
                why=(th.get('name') or '') + ' 线')

    # 4) 打板板块内个股
    for b in (D.get('dtBoards') or []):
        for s in (b.get('stocks') or []):
            add(s.get('code'), s.get('name'), '打板板块', why=b.get('name'))

    # 5) 当日资金榜
    for s in (D.get('stocks') or []):
        add(s.get('code'), s.get('name'), '资金榜')

    # 6) 养鱼池个股
    for p in (F.get('ponds') or []):
        for f in (p.get('fish') or []):
            add(f.get('code'), f.get('name'), '养鱼池', why=p.get('name'))

    # 显式 --date 优先：主数据 data.json 可能还停在上一个交易日，不能让它覆盖指定日
    asof = date or D.get('date') or (L.get('head') or {}).get('date')
    ymd = str(asof).replace('-', '')
    if not ymd.isdigit():
        ymd = ((L.get('window') or {}).get('end') or '').replace('-', '')
    # 相对封单＝封单额 / 流通市值，回测里比封单绝对额更有分辨力
    em = em_pool(ymd)
    for code, e in picks.items():
        p = em.get(code)
        if p and (p.get('ltsz') or 0) > 0 and (e.get('seal') or 0) > 0:
            e['sr'] = round(e['seal'] / (p['ltsz'] / 1e8) * 100, 2)
            e['ltsz'] = round(p['ltsz'] / 1e8, 1)

    prev_rows = {}
    files = sorted(f for f in os.listdir(os.path.join(HERE, 'collectors', 'data'))
                   if f.startswith(('zt_ths_', 'zt_em_')) and f.endswith('.json')
                   and f.split('_')[2][:8] < ymd)
    if files:
        pr = read_json(os.path.join(HERE, 'collectors', 'data', files[-1])) or {}
        prev_rows = {r['code']: r for r in (pr.get('rows') or [])}
    today_rows = {r['code']: r for r in (zt.get('rows') or [])}
    return picks, asof, prev_rows, market_mood(today_rows, prev_rows)


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--date', default='')
    ap.add_argument('--workers', type=int, default=8)
    args = ap.parse_args()

    picks, asof, prev_rows, mood = collect_candidates(args.date)
    if not picks:
        print('[gene] 没有候选，跳过')
        return 0

    todo = []
    for code, e in picks.items():
        sym = sym_of(code)
        if sym:
            todo.append((code, sym, limit_rate(code, e.get('n'))))

    print('[gene] 候选 %d 只，开始取日线 %s' % (len(todo), asof))
    results = {}
    lock_err = []

    cut = str(asof)[:10]          # 只用到复盘日为止的日线，隔天重跑结论不漂移

    def work(item):
        code, sym, rate = item
        bars = fetch_kline(sym, code=code)
        if cut:
            bars = [b for b in bars if b[0] <= cut]
        if not bars:
            lock_err.append(code)
            return code, None
        return code, gene_of(bars, rate)

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        for code, g in ex.map(work, todo):
            results[code] = g

    ok = {c: g for c, g in results.items() if g}
    print('[gene] 计算完成 %d/%d' % (len(ok), len(todo)))
    if lock_err:
        print('[gene] 取数失败 %d 只：%s' % (len(lock_err), ','.join(lock_err[:10])))

    items = []
    for code, g in ok.items():
        e = picks[code]
        pos, tags, extra = position_penalty(e, g, prev_rows.get(code))
        g['posTag'] = ' · '.join(tags)
        score, grade, verdict, why = judge(g, pos, mood['down'], e.get('sr'))
        cold_watch = bool(verdict == '保留' and mood['gate'])
        items.append({
            'c': code, 'n': e.get('n') or '', 'src': e['src'],
            'lb': e.get('lbLocal') or e.get('lbRaw'), 'lbRaw': e.get('lbRaw'),
            'nb': e.get('nb'), 'high': e.get('high'),
            'seal': e.get('seal'), 'turn': e.get('turn'), 'zbc': e.get('zbc'),
            'sr': e.get('sr'), 'ltsz': e.get('ltsz'),
            'why': (e.get('why') or '')[:40],
            'hot': g['last'] == 0,
            'pos': pos, 'posTags': tags, 'posTag': g['posTag'],
            'coldWatch': cold_watch, 'verdictCold': '观望' if cold_watch else verdict,
            'score': score, 'grade': grade, 'verdict': verdict, 'verdictWhy': why,
            **{k: v for k, v in g.items() if k != 'posTag'},
            **extra,
        })
    order = {'保留': 0, '观望': 1, '降级': 2, '剔除': 3}
    items.sort(key=lambda x: (order.get(x['verdict'], 3), -x['score'], x['c']))

    stat = {'checked': len(items), 'keep': 0, 'down': 0, 'drop': 0, 'watch': 0, 'coldWatch': 0,
            'A': 0, 'B': 0, 'C': 0, 'hot': 0, 'high': 0, 'lead': 0, 'thin': 0}
    for it in items:
        if it['pos'] >= mood['down']:
            stat['high'] += 1
        if it.get('lead'):
            stat['lead'] += 1
        if it.get('coldWatch'):
            stat['coldWatch'] += 1
        if it.get('sr') is not None and it['sr'] < 1:
            stat['thin'] += 1
        stat[{'保留': 'keep', '观望': 'watch', '降级': 'down', '剔除': 'drop'}[it['verdict']]] += 1
        stat[it['grade']] += 1
        if it['hot']:
            stat['hot'] += 1

    # 按来源的通过率
    bysrc = {}
    for it in items:
        for s in it['src']:
            b = bysrc.setdefault(s, {'n': 0, 'keep': 0})
            b['n'] += 1
            if it['verdict'] == '保留':
                b['keep'] += 1
    src_rows = [{'src': k, 'n': v['n'], 'keep': v['keep'],
                 'rate': round(v['keep'] * 100 / v['n'])} for k, v in
                sorted(bysrc.items(), key=lambda kv: -kv[1]['n'])]

    out = {
        'date': asof,
        'generated': datetime.now().strftime('%Y-%m-%d %H:%M'),
        'source': '腾讯前复权日线（%d 根）自算，不做人工维护' % BARS,
        'rule': {
            'bars': BARS, 'n250': N250, 'n60': N60,
            'score': '基因分 = 涨停次数30 + 近60内20 + 新鲜度15 + 高度15 + 溢价能力20（次日均幅10 + 次日胜率10）；最终分 = 基因分 − 位置扣分',
            'pos': '位置扣分（封顶%d）：高度 5板+18/4板+14/3板+8/2板+3；5日涨幅 ≥50%%+12/≥35%%+9/≥25%%+6/≥15%%+3；'
                   '封单较昨日 ≤-60%%+8/≤-30%%+4；换手较昨日 ≥5倍+6/≥3倍+3；炸板 ≥2次+4/1次+2' % POS_CAP,
            'grade': 'A：最终分≥70 且近一年≥3次涨停 且次日胜率≥55%；B：≥50；C：其余（含近一年零涨停）',
            'verdict': '近一年 0 次涨停 → 剔除；位置扣分≥今日线（冷市12/常温18）→ 降级（高位不接力）；'
                       '≥3 次涨停但次日胜率<45% → 降级（涨停即出货）；封单/流通盘<1% → 降级（封单薄）；'
                       'C 级 → 降级；其余保留。冷市不清空，只收紧降级线并给「冷市·建议减仓」标记；'
                       '页面可手动打开「冷市不接力」把冷市保留票改判观望。',
            'mood': '接力温度＝昨日涨停池今天的晋级率：<18% 冷（不接力，降级线收紧到12）／18~28% 温／≥28% 热。'
                    '只用昨日已知信息，无未来函数。',
            'lead': '龙头豁免：当日「唯一」最高板且高度≥3，位置扣分×0.4。回测唯一最高板次日晋级 53.8%、'
                    '大跌率 7.7%；并列最高板只有 31.6% / 15.8%，所以并列不豁免。',
            'broken': '断板走趋势（接口 N 天 M 板但连续板只有 1）：回测次日均 +0.97%、晋级 18.4%、大跌率 15.8%，'
                      '是全场最差的一类，只打风险标签不硬降级。高度仍按接口口径取大，回测证明比用连续板更稳。',
            'sr': '相对封单＝封单额/流通市值。回测：<1% 晋级 13.0%／1~2% 17.2%／2~4% 29.1%／4~8% 50.0%；'
                    '≥8% 反而 0/6，多是小盘一字锁死，别当成好事。',
            'backtest': '22 个交易日 1764 个涨停样本：旧规则保留组次日均 +2.90%、晋级 22.9%、大跌率 5.5%；'
                        '加唯一龙头豁免+薄封单+冷市收紧后 +3.43%、25.7%、5.4%；再开冷市硬空仓 +4.02%、27.4%、3.5%。'
                        '注意：阈值是在同一窗口里选的，且 12-25 的名单在 12-28 反而跑输降级组，别当成稳定 alpha。'
                        '但按「次日竞价买入、当日收盘卖出」的可实现口径只有 +1.38%——溢价大头在竞价就被吃掉。',
        },
        'mood': mood,
        'stats': stat,
        'bySrc': src_rows,
        'items': items,
        'missing': lock_err[:30],
        'caliber': '口径：涨停按各板块幅度判定（主板10 / 创业板·科创20 / 北交所30 / ST5，留0.2pp容差），'
                   '日线为腾讯前复权，停牌日不占位；近一年 0 次涨停＝无涨停基因，直接不参与次日接力。'
                   '位置惩罚解决的是「历史基因强、但当下站在高位」——基因管赔率，位置管此刻能不能接。',
    }

    body = json.dumps(out, ensure_ascii=False, separators=(',', ':'))
    with open(OUT_JSON, 'w', encoding='utf-8') as f:
        f.write(body)
    with open(OUT_JS, 'w', encoding='utf-8') as f:
        f.write('window.GENE = ' + body + ';\n')
    print('[gene] 温度 %s（昨晋级 %.1f%%，降级线 %d）' % (mood['temp'], mood.get('rate') or 0, mood['down']))
    print('[gene] 保留 %d / 观望 %d / 降级 %d / 剔除 %d · A%d B%d C%d · 今日涨停 %d · 龙头 %d · 薄封单 %d'
          % (stat['keep'], stat['watch'], stat['down'], stat['drop'], stat['A'], stat['B'],
             stat['C'], stat['hot'], stat['lead'], stat['thin']))
    print('[gene] 写出 %s (%.1fKB)' % (OUT_JSON, len(body) / 1024))
    return 0


if __name__ == '__main__':
    sys.exit(main())
