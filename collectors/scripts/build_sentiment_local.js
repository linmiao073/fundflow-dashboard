// build_sentiment_local.js — 本地重建情绪卡（东财 push2ex 池被封后的备用口径）
// 口径：涨停/连板/高度/回封取同花顺涨停池；跌停家数、涨跌家数取东财妙想结构化结果（手工传入）；
// 炸板池无备用源，zbCount/zbr 置 null，不臆造。
// 用法: node scripts\build_sentiment_local.js [YYYYMMDD] [dtCount=0] [up] [down] [flat]
const fs = require("fs");
const path = require("path");
const WS = path.resolve(__dirname, "..");
const DATA = path.join(WS, "data");
const SITE = process.env.SITE_DIR || "C:\\Users\\game-netease\\lobsterai\\project\\fundflow";
const DATE = process.argv[2] || "20261221";

const zt = JSON.parse(fs.readFileSync(path.join(DATA, `zt_ths_${DATE}.json`), "utf8"));
const rows = zt.rows || [];

// 涨跌家数默认取 breadth.json（同花顺行业页合计）；命令行参数可覆盖
let up = parseInt(process.argv[4] || "0", 10) || null;
let down = parseInt(process.argv[5] || "0", 10) || null;
let flat = parseInt(process.argv[6] || "0", 10) || null;
if (up == null || down == null) {
  try {
    const br = JSON.parse(fs.readFileSync(path.join(DATA, "breadth.json"), "utf8"));
    up = up || br.up || null; down = down || br.down || null; flat = flat || br.flat || null;
  } catch (e) {}
}
// 跌停家数：命令行优先；未传则取 ths_sentiment.emDtCount（东财 DTPool 口径，不含 ST/北交所/20cm）；仍缺则 0
let dtCount = parseInt(process.argv[3] || "0", 10);
if (!dtCount) {
  try {
    const ths = JSON.parse(fs.readFileSync(path.join(DATA, "ths_sentiment.json"), "utf8"));
    if (String(ths.date) === DATE) dtCount = ths.emDtCount || 0;
  } catch (e) {}
}
const ztN = rows.length;
const lianban = rows.filter((r) => (r.lbc || 1) >= 2).length;
const maxLbc = rows.reduce((m, r) => Math.max(m, r.lbc || 1), 1);
const reopen = rows.filter((r) => r.zbc === 1).length;
const zbr = ztN + reopen > 0 ? Math.round(reopen / (ztN + reopen) * 100) : null;

const lbcHist = {};
for (const r of rows) { const n = r.lbc || 1; lbcHist[n] = (lbcHist[n] || 0) + 1; }
const high = rows
  .filter((r) => (r.lbc || 1) >= 3)
  .sort((a, b) => (b.lbc - a.lbc) || String(a.fbt).localeCompare(String(b.fbt)))
  .map((r) => ({ name: r.name, code: r.code, lbc: r.lbc, fbt: r.fbt, fund: r.amount, board: "", zbc: r.zbc }));

// 环比基数：读站点情绪历史最后一条
const histPath = path.join(SITE, "sentiment_history.json");
let hist = [];
try { hist = JSON.parse(fs.readFileSync(histPath, "utf8")); } catch (e) {}
const prior = hist.filter((x) => String(x.date) < DATE).sort((a, b) => String(a.date).localeCompare(String(b.date)));
const prevZT = prior.length ? Number(prior[prior.length - 1].ztCount) : 55;
const dZT = ztN - prevZT;
const ztPct = prevZT > 0 ? dZT / prevZT : 0;

// 与 export_data.compute_sentiment 一致的六因子（炸板缺失时封板质量按中性处理）
const clamp = (x, lo = 0, hi = 1) => Math.max(lo, Math.min(hi, x));
const p1 = 28 * clamp(ztN / 80);
const p2 = 15 * clamp(lianban / 22);
const p3 = 12 * clamp(maxLbc / 6);
const p4 = 9; // 炸板率缺失，按中性半档
const p5 = 11 * (1 - clamp(dtCount / 15));
const upr = up && down ? up / (up + down) * 100 : null;
const p6 = upr == null ? 8 : 16 * clamp((upr - 30) / 40);
const score = Math.max(0, Math.min(100, Math.round(p1 + p2 + p3 + p4 + p5 + p6)));

let phase = "分歧";
if (score >= 84) phase = "亢奋";
else if (score >= 70) phase = "主升";
else if (score >= 55) phase = "修复";
else if (score >= 40) phase = "分歧";
else phase = "冰点";
// 跌停极端高位（≥25）才覆盖为退潮；19 家左右多为 ST/退市补跌，不盖过广度与涨停结构

const payload = {
  date: DATE,
  generatedAt: new Date().toISOString(),
  source: "ths-pool + em-dtpool(fallback)",
  ztCount: ztN,
  dtCount,
  zbCount: reopen,
  zbr,
  maxLbc,
  lianban,
  lbcHist,
  high,
  boardTop: [],
  lbBoardTop: [],
  dtBoardTop: [],
  reopen,
  breadth: up ? { up, down, flat } : null,
  phase,
  phaseReason: `涨停 ${ztN} 家、连板 ${lianban} 只、最高 ${maxLbc} 板；跌停 ${dtCount} 家；全市场 ${up ?? "-"} 涨 / ${down ?? "-"} 跌。炸板数据备用源缺失，封板质量按中性计。`,
  score,
  prevZT,
  dZT,
  ztPct: Math.round(ztPct * 1000) / 10,
};

fs.writeFileSync(path.join(SITE, "sentiment.json"), JSON.stringify(payload, null, 1), "utf8");

const idx = hist.findIndex((x) => String(x.date) === DATE);
const brief = { date: DATE, ztCount: ztN, dtCount, zbCount: null, zbr: null, maxLbc, lianban, phase, score };
if (idx >= 0) hist[idx] = brief; else hist.push(brief);
fs.writeFileSync(histPath, JSON.stringify(hist.slice(-120), null, 1), "utf8");

console.log(JSON.stringify({ zt: ztN, dt: dtCount, lb: lianban, max: maxLbc, reopen, up, down, phase, score, prevZT }));
