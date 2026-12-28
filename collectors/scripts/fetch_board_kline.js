// fetch_board_kline.js — 拉取东财 496 个板块的日线历史，供"底部抬升"甄别系统使用
// 用法: node scripts\fetch_board_kline.js [lmt]   默认 700 根日线（约 2.7 年）
// 支持断点续跑：已存在的 board_kline.json 会被复用，只补缺失板块。
const fs = require('fs');
const path = require('path');

const WS = path.resolve(__dirname, '..');
const DATA = path.join(WS, 'data');
const numArg = process.argv.find((a) => /^\d+$/.test(a));
const LMT = parseInt(numArg || '700', 10);
const REFRESH = process.argv.includes('--refresh');
const OUT = path.join(DATA, 'board_kline.json');

const H = {
  'User-Agent':
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/144.0 Safari/537.36',
  Referer: 'https://data.eastmoney.com/',
};

const boards = JSON.parse(fs.readFileSync(path.join(DATA, 'boards_cache.json'), 'utf8')).map(
  (x) => ({ code: x[0], name: x[1] })
);

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// 最新交易日：以涨停池快照文件名日期为准（与 build_bottom.py 同口径）
const TRADE_DAY = (() => {
  const ds = fs.readdirSync(DATA)
    .map((f) => /^zt_(?:ths|em)_(\d{8})\.json$/.exec(f))
    .filter(Boolean).map((m) => m[1]).sort();
  const s = ds[ds.length - 1];
  return s ? `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6)}` : '';
})();
let fqtFallbackHit = 0;

let out = { updated: new Date().toISOString().slice(0, 10), host: 'push2his', lmt: LMT, boards: {} };
if (fs.existsSync(OUT)) {
  try {
    const old = JSON.parse(fs.readFileSync(OUT, 'utf8'));
    if (old.boards) out.boards = old.boards;
  } catch (e) {}
}

// 单一域名被限流/封禁时整轮 167 个板块会全灭（曾实测 push2his 全 fail），故按域名轮转。
// 熔断：某域名连续失败 6 次即本轮拉黑，避免每个板块都把所有死域名重试一遍拖垮 CI 预算。
const HOSTS = ['push2his.eastmoney.com', '1.push2his.eastmoney.com',
  '7.push2his.eastmoney.com', '29.push2his.eastmoney.com', 'push2delay.eastmoney.com'];
const dead = new Map();   // host -> 拉黑时刻；60s 冷却后自动复活（限流是暂时的，不该整轮封死）
const failStreak = {};
const COOLDOWN = 60000;
const isDead = (h) => dead.has(h) && (Date.now() - dead.get(h)) < COOLDOWN;

async function kline(code, lmt, fqt) {
  const q = `/api/qt/stock/kline/get?secid=90.${code}&klt=101&fqt=${fqt == null ? 1 : fqt}&lmt=${lmt}&end=20500101&fields1=f1,f2,f3&fields2=f51,f52,f53,f54,f55,f57,f59`;
  const live = HOSTS.filter((h) => !isDead(h));
  if (!live.length) return { err: 'all hosts cooling down' };
  let lastErr = null;
  for (let t = 0; t < 4; t++) {
    const host = live[t % live.length];
    if (isDead(host)) continue;
    try {
      const j = JSON.parse(await (await fetch(`https://${host}${q}`,
        { headers: H, signal: AbortSignal.timeout(10000) })).text());
      if (j && j.rc === 0 && j.data && j.data.klines) {
        failStreak[host] = 0;
        return j.data.klines;
      }
      lastErr = 'rc=' + (j && j.rc);
    } catch (e) {
      lastErr = e.message;
    }
    failStreak[host] = (failStreak[host] || 0) + 1;
    if (failStreak[host] >= 6) {
      dead.set(host, Date.now());
      failStreak[host] = 0;
      console.log(`  host cooling down 60s: ${host} (${lastErr})`);
    }
    await sleep(400 * (t + 1));
  }
  return { err: lastErr };
}

(async () => {
  const IS_FULL = process.argv.includes('--full');
  const have = Object.keys(out.boards).length;
  // 冷启动门控：每日链只做增量；历史库不足 80 个板块时不在定时任务里全量灌历史，
  // 改由 backfill-kline 工作流手动跑 --full 一次性回填，避免单次运行超时被砍。
  if (!IS_FULL && have < 80) {
    console.log(`kline history warmup needed: boards=${have} < 80, skip daily refresh (run backfill-kline workflow to seed history)`);
    return;
  }
  // --full（backfill 播种）：全量队列，含缺失板块；
  // 每日 refresh：只刷新已在库板块的最近 40 根，缺失板块不进每日链（避免失败重试拖垮定时任务），
  // 留待 backfill 工作流断点续跑补齐。
  const todo = IS_FULL ? boards.slice() : boards.filter((b) => out.boards[b.name]);
  console.log(`mode=${IS_FULL ? 'full' : 'refresh'} lmt=${LMT} total=${boards.length} todo=${todo.length} have=${have}`);
  let ok = 0,
    fail = [];
  const queue = todo.slice();

  async function worker(id) {
    while (queue.length) {
      const b = queue.shift();
      let rows = await kline(b.code, IS_FULL ? LMT : 40);
      // 前复权当日 bar 有时盘后延迟才生成（实测 20:37 仍只到上一交易日）。
      // 若最后一根落后于最新交易日，用不复权再取一次；板块指数无分红，复权口径差异可忽略。
      if (Array.isArray(rows) && rows.length && TRADE_DAY) {
        const last = rows[rows.length - 1].split(',')[0];
        if (last < TRADE_DAY) {
          const alt = await kline(b.code, IS_FULL ? LMT : 40, 0);
          if (Array.isArray(alt) && alt.length &&
              alt[alt.length - 1].split(',')[0] > last) {
            rows = alt;
            fqtFallbackHit++;
          }
        }
      }
      if (!Array.isArray(rows)) {
        fail.push(b.name + ':' + (rows && rows.err));
        continue;
      }
      if (!rows.length) {
        fail.push(b.name + ':empty');
        continue;
      }
      let tgt = out.boards[b.name];
      if (!tgt) tgt = out.boards[b.name] = { code: b.code, date: [], close: [], high: [], low: [], amount: [], pct: [] };
      for (const r of rows) {
        const p = r.split(',');
        const k = tgt.date.indexOf(p[0]);
        if (k >= 0) {
          tgt.close[k] = +p[2]; tgt.high[k] = +p[3]; tgt.low[k] = +p[4];
          tgt.amount[k] = +p[5]; tgt.pct[k] = +p[6];
        } else {
          tgt.date.push(p[0]); tgt.close.push(+p[2]); tgt.high.push(+p[3]);
          tgt.low.push(+p[4]); tgt.amount.push(+p[5]); tgt.pct.push(+p[6]);
        }
      }
      ok++;
      if (ok % 50 === 0) { console.log(`  ${ok}/${todo.length} ...`); await sleep(1500); }
      fs.writeFileSync(OUT, JSON.stringify(out), 'utf8');
      await sleep(250);
    }
  }

  await Promise.all([worker(1), worker(2)]);
  out.updated = new Date().toISOString().slice(0, 10);
  out.fail = fail.slice(0, 60);
  fs.writeFileSync(OUT, JSON.stringify(out), 'utf8');
  const n = Object.keys(out.boards).length;
  const lastDays = {};
  for (const b of Object.values(out.boards)) {
    const d = (b.date || []).slice(-1)[0] || 'none';
    lastDays[d] = (lastDays[d] || 0) + 1;
  }
  console.log(`done boards=${n} new=${ok} fail=${fail.length} size=${(fs.statSync(OUT).size / 1048576).toFixed(2)}MB`);
  console.log('last bar distribution: ' + JSON.stringify(lastDays));
  console.log(`tradeDay=${TRADE_DAY} fqt0_fallback_hit=${fqtFallbackHit}`);
  if (dead.size) console.log('cooled hosts: ' + [...dead.keys()].join(', '));
  if (fail.length) console.log('failed: ' + fail.slice(0, 20).join(' | '));
})();
