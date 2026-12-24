// collect_node2.js — board fund-flow via working fflow/daykline; board list from cache when clist blocked.
const fs = require('fs');
const path = require('path');

const DATA = path.join(__dirname, '..', 'data');
const OUT = path.join(DATA, 'daily_flow_raw.json');
const HISTORY = path.join(DATA, 'flow_history.json');
const CACHE = path.join(DATA, 'boards_cache.json');
const H = { 'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/144.0 Safari/537.36', Referer: 'https://data.eastmoney.com/' };
const sleep = (ms) => new Promise(r => setTimeout(r, ms));

async function getJson(url, tries = 3) {
  let last;
  for (let i = 0; i < tries; i++) {
    try {
      const r = await fetch(url, { headers: H, signal: AbortSignal.timeout(8000) });
      if (!r.ok) throw new Error('http' + r.status);
      const t = await r.text();
      if (!t || t[0] !== '{') throw new Error('nonjson');
      return JSON.parse(t);
    } catch (e) { last = e; await sleep(300 * (i + 1)); }
  }
  throw last;
}

const CLIST = ['https://push2delay.eastmoney.com', 'https://push2.eastmoney.com'];
// fflow/日K 只有 push2his 出数（delay 主机 fflow 返回 rc100 data:null），his 优先
const KLINE = ['https://push2his.eastmoney.com', 'https://push2delay.eastmoney.com'];

(async () => {
  let klineHost = null;
  for (const h of KLINE) {
    try {
      const j = await getJson(h + '/api/qt/stock/fflow/daykline/get?lmt=1&klt=101&secid=90.BK0475&fields1=f1,f2,f3,f7&fields2=f51,f52', 2);
      if (j && j.data && j.data.klines) { klineHost = h; break; }
    } catch (e) {}
  }
  if (!klineHost) {
    // 软降级：健康探测不通也继续，逐项请求容错；拿不到资金流时沿用缓存/上次产物
    klineHost = KLINE[0];
    console.log('kline host unavailable, degrade: per-request fallback');
  } else {
    console.log('klineHost=' + klineHost);
  }

  // board list: clist if possible, else cache
  let boards = [];
  let clistOk = false;
  for (const h of CLIST) {
    try {
      const tmp = [];
      let total = null;
      for (let pn = 1; pn <= 6; pn++) {
        const j = await getJson(h + '/api/qt/clist/get?pn=' + pn + '&pz=100&po=1&np=1&fltt=2&invt=2&fid=f3&fs=m:90+t:2&fields=f12,f14,f3,f6,f8,f20,f62');
        const d = j.data || {};
        total = d.total;
        for (const it of (d.diff || [])) tmp.push([it.f12, it.f14, it.f3, it.f6, it.f8, it.f20, it.f62]);
        if (tmp.length >= total) break;
        await sleep(150);
      }
      if (tmp.length >= 100) { boards = tmp; clistOk = true; console.log('clist=' + h + ' boards=' + tmp.length); break; }
    } catch (e) { console.log('clist ' + h + ' fail: ' + e.message); }
  }
  if (!clistOk) {
    const cache = JSON.parse(fs.readFileSync(CACHE, 'utf8'));
    boards = cache.map(c => [c[0], c[1], null, null, null, c[2], null]);
    console.log('cache boards=' + boards.length);
  }

  // stocks (only if clist works)
  let marketTop = [];
  const boardStocks = {};
  if (clistOk) {
    const SF = 'f12,f14,f2,f3,f6,f62';
    const st = (d) => (d.diff || []).map(s => [s.f12, s.f14, s.f2, s.f3, s.f6, s.f62]);
    try {
      const j = await getJson(CLIST[0] + '/api/qt/clist/get?pn=1&pz=25&po=1&np=1&fltt=2&invt=2&fid=f62&fs=m:0+t:6&fields=' + SF);
      marketTop = st(j.data || {});
    } catch (e) { console.log('marketTop fail'); }
    const WATCH = ['通信设备', '通信网络设备及器件', '半导体', '数字芯片设计', '元件', '印制电路板', '半导体设备', '半导体材料', '被动元件', '贵金属', '铜', '工业金属', '小金属', '通用设备', '白银', '光伏设备', '白酒', '汽车零部件', '化学制药', '医疗研发外包', '玻纤制造', '电网设备', '火力发电', '制冷空调设备'];
    const codeByName = {};
    for (const b of boards) codeByName[b[1]] = b[0];
    for (const nm of WATCH) {
      const code = codeByName[nm];
      if (!code) continue;
      try {
        const j = await getJson(CLIST[0] + '/api/qt/clist/get?pn=1&pz=5&po=1&np=1&fltt=2&invt=2&fid=f62&fs=b:' + code + '&fields=' + SF);
        boardStocks[nm] = st(j.data || {});
      } catch (e) {}
      await sleep(100);
    }
  }

  // ETFs
  const wf = JSON.parse(fs.readFileSync(path.join(DATA, 'etf_watch.json'), 'utf8'));
  const etfs = [];
  for (const it of (wf.items || [])) {
    try {
      const q = await getJson(CLIST[0] + '/api/qt/ulist.np/get?secids=' + it.secid + '&fields=f2,f3,f5,f6,f12,f14,f62', 2);
      const d = (q.data && q.data.diff && q.data.diff[0]) || {};
      if (d.f12 === undefined && d.f2 === undefined) throw new Error('empty');
      let amtHist = [];
      try {
        const k = await getJson(klineHost + '/api/qt/stock/kline/get?secid=' + it.secid + '&klt=101&fqt=1&lmt=8&end=20500101&fields1=f1,f2,f3,f4,f5,f6&fields2=f51,f57', 2);
        amtHist = ((k.data && k.data.klines) || []).slice(-7).map(l => { const p = l.split(','); return { date: p[0], amt: parseFloat(p[1]) || 0 }; });
      } catch (e) {}
      etfs.push({ code: d.f12 || it.secid.split('.')[1], name: d.f14 || it.name, price: d.f2, pct: (typeof d.f3 === 'number' ? d.f3 / 100 : d.f3), amount: d.f6, flow: d.f62, amtHist });
    } catch (e) {}
    await sleep(60);
  }
  console.log('etfs=' + etfs.length);

  // board flow
  const flow = {};
  let idx = 0, ok = 0, fail = 0;
  const worker = async () => {
    while (idx < boards.length) {
      const i = idx++;
      const [code, name] = boards[i];
      try {
        const j = await getJson(klineHost + '/api/qt/stock/fflow/daykline/get?lmt=0&klt=101&secid=90.' + code + '&fields1=f1,f2,f3,f7&fields2=f51,f52', 2);
        const kl = (j.data && j.data.klines) || [];
        const l12 = {};
        for (const line of kl.slice(-12)) { const p = line.split(','); l12[p[0]] = Math.round(parseFloat(p[1])); }
        if (Object.keys(l12).length) { flow[name] = l12; ok++; } else fail++;
      } catch (e) { fail++; }
      if (i % 100 === 99) await sleep(300); else await sleep(25);
    }
  };
  await Promise.all([worker(), worker(), worker(), worker()]);
  console.log('flow ok=' + ok + ' fail=' + fail);

  // pick the latest date present in flow
  const dates = new Set();
  for (const s of Object.values(flow)) for (const d of Object.keys(s)) dates.add(d);
  const today = Array.from(dates).sort().pop();

  const meta = boards.map(b => {
    const v = flow[b[1]] ? (flow[b[1]][today] !== undefined ? flow[b[1]][today] : null) : null;
    return [b[1], b[2], b[3], b[4], b[5], v];
  });

  const result = JSON.stringify({
    fetchedAt: new Date().toISOString(),
    total: boards.length,
    flowCount: Object.keys(flow).length,
    flow: flow,
    meta: meta,
    stocks: { marketTop: marketTop, boards: boardStocks },
    etfs: etfs,
  });
  fs.writeFileSync(OUT, result, 'utf8');

  let hist = {};
  try { hist = JSON.parse(fs.readFileSync(HISTORY, 'utf8')); } catch (e) {}
  for (const [name, series] of Object.entries(flow)) {
    if (!hist[name]) hist[name] = {};
    Object.assign(hist[name], series);
  }
  fs.writeFileSync(HISTORY, JSON.stringify(hist), 'utf8');
  const ds = new Set();
  for (const s of Object.values(hist)) for (const k of Object.keys(s)) ds.add(k);
  console.log('history boards=' + Object.keys(hist).length + ' dates=' + ds.size + ' today=' + today);

  if (etfs.length && today) {
    fs.writeFileSync(path.join(DATA, 'etf_daily.json'), JSON.stringify({ date: today, etfs: etfs }), 'utf8');
    const efp = path.join(DATA, 'etf_history.json');
    let eh = {};
    try { eh = JSON.parse(fs.readFileSync(efp, 'utf8')); } catch (e) {}
    for (const e of etfs) {
      if (!e.code) continue;
      if (!eh[e.code]) eh[e.code] = { name: e.name, days: {} };
      eh[e.code].days[today] = { amount: e.amount, flow: e.flow, pct: e.pct };
    }
    fs.writeFileSync(efp, JSON.stringify(eh), 'utf8');
    console.log('etf_daily today=' + today);
  }
  console.log('DONE');
})();
