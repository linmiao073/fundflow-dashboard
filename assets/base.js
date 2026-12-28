/* ==========================================================================
   A股资金流 · 终端  v2
   共用：主题、导航、数字格式、榜单、图表、题材卡、情绪仪表
   ========================================================================== */
(function () {
  const D = window.DATA || {};
  const F = window.FISH || {};
  const $ = id => document.getElementById(id);
  const root = document.documentElement;

  /* ---------- 主题 ---------- */
  const saved = localStorage.getItem('ff-theme');
  if (saved === 'light' || saved === 'dark') root.dataset.theme = saved;
  const themeLabel = () => root.dataset.theme === 'light' ? '◐ 暗色' : '◑ 浅色';

  /* ---------- 格式 ---------- */
  const fmt = (v, d = 1) => (v == null || isNaN(v) ? '—' : (v > 0 ? '+' : '') + Number(v).toFixed(d));
  const fmt0 = v => fmt(v, 0);
  const num = (v, d = 0) => (v == null || isNaN(v) ? '—' : Number(v).toFixed(d));
  const cls = v => (v > 0 ? 'up' : (v < 0 ? 'dn' : 'muted'));
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const yi = v => (v == null ? '—' : (Math.abs(v) >= 1000 ? (v / 1000).toFixed(2) + '千亿' : Number(v).toFixed(1) + '亿'));

  const PAGES = [
    ['index.html', '今日整体'],
    ['huisu.html', '近几日'],
    ['duanxian.html', '短线情绪'],
    ['ladder.html', '连板梯队'],
    ['gene.html', '涨停基因'],
    ['pick.html', '接力选股'],
    ['qushi.html', '趋势波段'],
    ['dibu.html', '底部启动'],
    ['fishpond.html', '养鱼池'],
    ['guojia.html', 'ETF/国家队'],
  ];

  const LOGO = `<svg viewBox="0 0 24 24" fill="none"><path d="M3 17l5-6 4 3 5-7 4 4" stroke="#fff" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/><circle cx="19" cy="7" r="1.8" fill="#fff"/></svg>`;

  function nav(active) {
    return PAGES.map(([h, n]) => `<a href="${h}" class="${h === active ? 'on' : ''}">${n}</a>`).join('');
  }

  function mount(opt) {
    opt = opt || {};
    document.body.insertAdjacentHTML('afterbegin', '<div class="wrap" id="wrap"></div>');
    const wrap = $('wrap');
    const s = D.sentiment || {};    const badges = [];
    if (opt.badges) badges.push(...opt.badges);
    if (!opt.minimal) {
      if (s.score != null) badges.push(`<span class="badge acc">情绪 ${s.score} · ${esc(s.phase || '')}</span>`);
      if (D.today && D.today.total != null)
        badges.push(`<span class="badge ${D.today.total > 0 ? 'hot' : 'cool'}">全市场 ${fmt0(D.today.total)} 亿</span>`);
    }

    wrap.insertAdjacentHTML('beforeend', `
      <div class="topbar">
        <div class="brand">
          <i class="logo">${LOGO}</i>
          <div><b>A股资金流</b><span>Daily Flow Terminal</span></div>
        </div>
        <button class="theme-btn" id="themeBtn" type="button">${themeLabel()}</button>
      </div>
      <nav class="nav" id="nav">${nav(opt.page)}</nav>
      <div class="pagehead">
        <h1>${esc(opt.title || '')}</h1>
        <div class="meta">
          <span class="date">${opt.dateText != null ? esc(opt.dateText) : esc(D.date || '') + (opt.suffix == null ? ' 收盘 · 生成于 ' + esc(D.generatedAt || '') : esc(opt.suffix))}</span>
          ${badges.join('')}
        </div>
      </div>
      <div id="body"></div>
      <footer id="foot"></footer>`);

    const tb = $('themeBtn');
    if (tb) tb.onclick = () => {
      const next = root.dataset.theme === 'light' ? 'dark' : 'light';
      root.dataset.theme = next;
      localStorage.setItem('ff-theme', next);
      tb.textContent = themeLabel();
    };
    $('foot').innerHTML = opt.foot || defaultFoot();
    const nv = $('nav'), on = nv && nv.querySelector('.on');
    if (nv && on && nv.scrollWidth > nv.clientWidth)
      nv.scrollLeft = Math.max(0, on.offsetLeft - (nv.clientWidth - on.offsetWidth) / 2);
    return $('body');
  }

  function defaultFoot() {
    const s = D.sentiment || {};
    return `<b>口径</b>：主力净流入 = 超大单 + 大单（东财 496 个行业板块），单位亿元；全市场 = 31 个一级行业合计，不含「电力」避免与公用事业重复。<br>
      <b>题材</b>：当日涨停股的「涨停原因」原文切词 + 同花顺概念板块指数核对，不用个股题材标签、不预设题材池（见短线题材页口径卡）。<br>
      <b>涨停池</b>：同花顺涨停池，涨停 / 连板 / 最高板 / 回封标记均按当日真实数据统计。<br>
      <b>数据</b>：export_data.py + build_themes3.py · 行情 ${esc(D.date || '')} · 仅用于复盘跟踪，不构成投资建议。`;
  }

  /* ---------- 榜单 ---------- */
  function rowsHtml(list, opt) {
    opt = opt || {};
    list = list || [];
    if (!list.length) return '<div class="empty">暂无数据</div>';
    const mx = Math.max(...list.map(x => Math.abs(x.v == null ? 0 : x.v)), .001);
    return list.map(x => {
      const w = Math.max(Math.abs(x.v) / mx * 100, 2);
      return `<div class="row">
        <div class="nm" title="${esc(x.name)}">${esc(x.name)}</div>
        <div class="bar"><i class="${x.v >= 0 ? '' : 'dn'}" style="width:${w.toFixed(1)}%"></i></div>
        <div class="val ${cls(x.v)}">${fmt(x.v)}${opt.withPct && x.pct != null ? `<span class="pct">${fmt(x.pct, 2)}%</span>` : ''}</div>
      </div>`;
    }).join('');
  }

  /* ---------- 迷你走势 ---------- */
  function sparkSvg(vals, opt) {
    opt = opt || {};
    const w = opt.w || 108, h = opt.h || 34, pad = 3;
    const v = (vals || []).filter(x => x != null);
    if (v.length < 2) return '';
    const mn = Math.min(...v, 0), mx = Math.max(...v, 0);
    const span = (mx - mn) || 1;
    const px = i => pad + i * (w - pad * 2) / (v.length - 1);
    const py = y => h - pad - (y - mn) / span * (h - pad * 2);
    const pts = v.map((y, i) => `${px(i).toFixed(1)},${py(y).toFixed(1)}`).join(' ');
    const c = opt.color || (v[v.length - 1] >= 0 ? 'var(--up)' : 'var(--dn)');
    const area = `${px(0)},${h - pad} ${pts} ${px(v.length - 1)},${h - pad}`;
    return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" class="spark-svg">
      <polygon points="${area}" fill="${c}" opacity=".10"/>
      <polyline points="${pts}" fill="none" stroke="${c}" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round"/>
    </svg>`;
  }

  /* ---------- 柱 + 累计线 ---------- */
  function combo(el, rows, opt) {
    opt = opt || {};
    if (!el) return;
    rows = (rows || []).filter(r => r && (r.v != null || r.cum != null));
    if (!rows.length) { el.innerHTML = '<div class="empty">暂无数据</div>'; return; }
    const W = 760, H = opt.h || 230, pl = 40, pr = 46, pb = 24, pt = 12;
    const n = rows.length;
    const maxV = Math.max(...rows.map(r => Math.abs(r.v || 0)), 1);
    const cums = rows.map(r => r.cum == null ? null : r.cum).filter(x => x != null);
    const hasCum = cums.length > 0;
    let cMin = Math.min(...(hasCum ? cums : [0]), 0), cMax = Math.max(...(hasCum ? cums : [0]), 0);
    if (cMax - cMin < 1) { cMax += 1; cMin -= 1; }
    const zero = pt + (H - pt - pb) / 2;
    const sc = (H - pt - pb) / 2 / maxV;
    const bw = (W - pl - pr) / n;
    let out = `<defs>
      <linearGradient id="gUp" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#f2555c" stop-opacity=".95"/><stop offset="1" stop-color="#f2555c" stop-opacity=".35"/></linearGradient>
      <linearGradient id="gDn" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#1fc08b" stop-opacity=".95"/><stop offset="1" stop-color="#1fc08b" stop-opacity=".35"/></linearGradient>
      <linearGradient id="gLine" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#5b8cff"/><stop offset="1" stop-color="#9a6bff"/></linearGradient>
    </defs>`;
    [1, .5, 0, -.5, -1].forEach(k => {
      const y = zero - k * (H - pt - pb) / 2;
      out += `<line class="axis" x1="${pl}" x2="${W - pr}" y1="${y}" y2="${y}" opacity="${k === 0 ? .9 : .28}"/>`;
      out += `<text x="${pl - 6}" y="${y + 3}" text-anchor="end">${(k * maxV).toFixed(0)}</text>`;
    });
    if (hasCum) {
      [cMin, (cMin + cMax) / 2, cMax].forEach(k => {
        const y = H - pb - ((k - cMin) / (cMax - cMin)) * (H - pt - pb);
        out += `<text x="${W - pr + 6}" y="${y + 3}" text-anchor="start" fill="#7b8798">${k.toFixed(0)}</text>`;
      });
    }
    let lastLbl = -99;
    rows.forEach((r, i) => {
      if (r.v == null) return;
      const x = pl + i * bw + bw * .2, w = bw * .6;
      const h = Math.max(Math.abs(r.v) * sc, .8);
      const y = r.v >= 0 ? zero - h : zero;
      out += `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${w.toFixed(1)}" height="${h.toFixed(1)}" rx="2" fill="url(#${r.v >= 0 ? 'gUp' : 'gDn'})"><title>${r.d} ${fmt(r.v)} 亿${r.cum != null ? ' · 累计 ' + fmt(r.cum) + ' 亿' : ''}</title></rect>`;
      if ((i % Math.ceil(n / 8) === 0 && i - lastLbl >= 3) || (i === n - 1 && i - lastLbl >= 3)) {
        out += `<text x="${(x + w / 2).toFixed(1)}" y="${H - 7}" text-anchor="middle">${String(r.d).slice(5)}</text>`;
        lastLbl = i;
      }
    });
    if (hasCum) {
      const pts = rows.map((r, i) => r.cum == null ? null :
        `${(pl + i * bw + bw / 2).toFixed(1)},${(H - pb - ((r.cum - cMin) / (cMax - cMin)) * (H - pt - pb)).toFixed(1)}`)
        .filter(Boolean).join(' ');
      out += `<polyline points="${pts}" fill="none" stroke="url(#gLine)" stroke-width="1.8" stroke-linejoin="round"/>`;
    }
    el.innerHTML = out;
  }

  /* ---------- 情绪仪表 ---------- */
  const PHASE_COLOR = { '亢奋': '#f2555c', '主升': '#f2865c', '修复': '#5b8cff', '分歧': '#f3b23f', '退潮': '#1fc08b', '冰点': '#6b7688' };
  function gaugeSvg(score, phase) {
    const c = PHASE_COLOR[phase] || '#5b8cff';
    const R = 62, cx = 74, cy = 74;
    const len = Math.PI * R;
    const v = Math.max(0, Math.min(100, score == null ? 0 : score));
    const dash = len * v / 100;
    const ang = Math.PI * (1 - v / 100);
    const nx = cx + Math.cos(ang) * (R - 10), ny = cy - Math.sin(ang) * (R - 10);
    return `<svg width="148" height="86" viewBox="0 0 148 86">
      <path d="M12 74 A62 62 0 0 1 136 74" fill="none" stroke="var(--line-strong)" stroke-width="9" stroke-linecap="round"/>
      <path d="M12 74 A62 62 0 0 1 136 74" fill="none" stroke="${c}" stroke-width="9" stroke-linecap="round"
        stroke-dasharray="${dash.toFixed(1)} ${len.toFixed(1)}"/>
      <circle cx="${nx.toFixed(1)}" cy="${ny.toFixed(1)}" r="6" fill="${c}" stroke="var(--card)" stroke-width="2"/>
    </svg>`;
  }

  /* ---------- 题材卡 ---------- */
  function themeCard(g, opt) {
    opt = opt || {};
    const resCls = g.resonance === '共振' ? 'dn' : (g.resonance === '背离' ? 'up' : 'warn');
    const subs = (g.subs || []).length ? `<span class="chip">含 ${g.subs.map(esc).join(' / ')}</span>` : '';
    const reps = (g.reps || []).slice(0, 4).map(r =>
      `<span class="chip">${esc(r.name)}${r.lb > 1 ? ' ' + r.lb + '板' : ''}</span>`).join('');
    return `<div class="tcard">
      <div class="th">
        <span class="rk ${g.rank > 3 ? 'plain' : ''}">${g.rank}</span>
        <span class="nm">${esc(g.theme)}</span>
        <span class="chip ${String(g.tag || '').indexOf('情绪主') === 0 ? 'acc' : ''}">${esc(g.tag || '')}</span>
        <span class="chip ${resCls}">${esc(g.resonance || '')} ${fmt(g.today)}亿</span>
        ${subs}
      </div>
      <div class="metrics">
        <div class="m"><div class="k">涨停</div><div class="v">${g.zt}<small>家</small></div></div>
        <div class="m"><div class="k">连板</div><div class="v">${g.lb}<small>只</small></div></div>
        <div class="m"><div class="k">高度</div><div class="v" style="font-size:13px">${esc(g.high || '—')}</div></div>
        <div class="m"><div class="k">资金 · 今日</div><div class="v ${cls(g.today)}" style="font-size:15px">${fmt(g.today)}<small>亿</small></div></div>
      </div>
      <div class="purity"><i style="width:${(g.purity * 100).toFixed(0)}%"></i></div>
      <div class="note" style="margin-top:6px">行业族 ${esc(g.family || '')} 占 ${(g.purity * 100).toFixed(0)}% · 5日资金 ${fmt(g.d5)} 亿 · 情绪 ${g.emotion ?? '—'} 分</div>
      <div class="foot">${reps}${opt.showBoards ? (g.boards || []).slice(0, 3).map(b => `<span class="chip">${esc(b)}</span>`).join('') : ''}</div>
    </div>`;
  }

  /* ---------- 表格 ---------- */
  function tbl(head, rows, cls) {
    return `<div class="scroll"><table class="tbl${cls ? ' ' + cls : ''}"><thead><tr>${head.map(h => `<th>${h}</th>`).join('')}</tr></thead>
      <tbody>${rows.map(r => `<tr>${r.map(c => `<td>${c}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
  }

  /* ---------- 普跌 / 失真 预警横幅 ---------- */
  function alertBar() {
    const a = D.alert || {};
    if (!a || !a.level) return '';
    const lv = ['', 'l1', 'l2', 'l3'][a.level] || '';
    const lvTxt = ['', 'L1 偏弱', 'L2 预警', 'L3 恐慌'][a.level] || '';
    const trackChips = (a.tracks || []).map(t =>
      `<span class="chip ${t === '失真' ? 'warn' : 'acc'}">${esc(t)}</span>`).join('');
    const sigChips = (a.signals || []).map(x =>
      `<span class="chip ${x.track === '失真' ? 'warn' : ''}">${esc(x.text)}</span>`).join('');
    const deg = (a.degraded || []).length
      ? `<div class="ad">${(a.degraded || []).map(esc).join('；')}</div>` : '';
    return `<div class="alert ${lv}">
      <div class="ah"><span class="alv ${lv}">${lvTxt}</span><span class="at">${esc(a.title || '')}</span>${trackChips}</div>
      ${sigChips ? `<div class="as">${sigChips}</div>` : ''}
      ${deg}
    </div>`;
  }

  window.APP = {
    D, F, $, fmt, fmt0, num, yi, cls, esc, nav, mount, rowsHtml, sparkSvg, combo,
    gaugeSvg, themeCard, tbl, defaultFoot, PHASE_COLOR, alertBar,
  };
  window.DATA = D;
})();
