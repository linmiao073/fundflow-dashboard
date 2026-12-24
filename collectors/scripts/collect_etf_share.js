// collect_etf_share.js — 每日 ETF 份额快照（净申购的一级市场口径）
// 数据源：东财 clist ETF 板块，字段 f20=规模(元) f2=收盘价 → 份额 = f20/f2
//   股票ETF b:MK0021 / 货币ETF b:MK0022 / 跨境ETF b:MK0023 / 商品(黄金)ETF b:MK0024
// 输出：data/etf_share_history.json
//   { "meta": {code:{name,type}}, "days": { "YYYY-MM-DD": {code:{share,close,aum}} } }
// 用法：node collect_etf_share.js
const fs = require('fs');
const path = require('path');

const DATA = path.join(__dirname, '..', 'data');
const OUT = path.join(DATA, 'etf_share_history.json');
const H = {
  'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/144.0 Safari/537.36',
  Referer: 'https://quote.eastmoney.com/',
};
const HOSTS = ['https://push2.eastmoney.com', 'https://push2delay.eastmoney.com'];
const MARKETS = [
  ['b:MK0021', 'stock'],
  ['b:MK0022', 'money'],
  ['b:MK0023', 'cross'],
  ['b:MK0024', 'commodity'],
];

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function getJson(url, tries = 3) {
  let last;
  for (let i = 0; i < tries; i++) {
    try {
      const r = await fetch(url, { headers: H, signal: AbortSignal.timeout(12000) });
      if (!r.ok) throw new Error('http' + r.status);
      const t = await r.text();
      if (!t || t[0] !== '{') throw new Error('nonjson');
      return JSON.parse(t);
    } catch (e) {
      last = e;
      await sleep(400 * (i + 1));
    }
  }
  throw last;
}

(async () => {
  let host = null;
  for (const h of HOSTS) {
    try {
      const j = await getJson(h + '/api/qt/clist/get?pn=1&pz=5&po=1&np=1&fltt=2&invt=2&fid=f3&fs=b:MK0021&fields=f12,f14,f2,f20');
      if (j && j.data && j.data.diff) { host = h; break; }
    } catch (e) { /* next host */ }
  }
  if (!host) { console.error('no reachable host'); process.exit(1); }

  const meta = {};
  const day = {};
  for (const [mkt, type] of MARKETS) {
    for (let pn = 1; pn <= 20; pn++) {
      const url = `${host}/api/qt/clist/get?pn=${pn}&pz=100&po=1&np=1&fltt=2&invt=2&fid=f3&fs=${mkt}&fields=f12,f14,f2,f3,f20`;
      let j;
      try { j = await getJson(url); } catch (e) { break; }
      const diff = ((j && j.data) || {}).diff || [];
      if (!diff.length) break;
      for (const it of diff) {
        if (!it || !it.f12) continue;
        const close = typeof it.f2 === 'number' ? it.f2 : null;
        const aum = typeof it.f20 === 'number' ? it.f20 : null;
        if (!close || close <= 0 || !aum || aum <= 0) continue;
        meta[it.f12] = { name: it.f14, type };
        day[it.f12] = { share: Math.round(aum / close), close, aum };
      }
      if (diff.length < 100) break;
      await sleep(100);
    }
  }

  // 交易日：优先取腾讯 510300 行情里的日期戳
  let date = null;
  try {
    const r = await fetch('https://qt.gtimg.cn/q=sh510300', { headers: H, signal: AbortSignal.timeout(8000) });
    const t = await r.text();
    const m = t.match(/~(\d{14})~/);
    if (m) date = `${m[1].slice(0, 4)}-${m[1].slice(4, 6)}-${m[1].slice(6, 8)}`;
  } catch (e) { /* ignore */ }
  if (!date) date = new Date(Date.now() + 8 * 3600e3).toISOString().slice(0, 10);

  let hist = { meta: {}, days: {} };
  if (fs.existsSync(OUT)) {
    try {
      const old = JSON.parse(fs.readFileSync(OUT, 'utf8'));
      if (old && old.days) hist = old;
    } catch (e) { /* ignore */ }
  }
  hist.meta = Object.assign({}, hist.meta, meta);
  hist.days[date] = day; // 同日重跑覆盖

  fs.mkdirSync(DATA, { recursive: true });
  fs.writeFileSync(OUT, JSON.stringify(hist), 'utf8');
  const s = day['510300'];
  console.log(`etf_share date=${date} host=${host} etfs=${Object.keys(day).length} days=${Object.keys(hist.days).length}`);
  console.log(`510300 share=${(s.share / 1e8).toFixed(2)}亿份 close=${s.close} aum=${(s.aum / 1e8).toFixed(0)}亿`);
})().catch((e) => { console.error('FATAL ' + e.message); process.exit(1); });
