// build_pool_local.js — 把 zt_ths_<date>.json 转成旧主题逻辑 expects 的 zt_pool_<date>.json 数组
// 东财 push2 池被封后，用同花顺池补齐 lbc/名称/封板时间/回封；行业归属 hybk 缺失置空（降级）。
const fs = require("fs");
const path = require("path");
const DATA = path.resolve(__dirname, "..", "data");
const DATE = process.argv[2] || "20261221";

const src = JSON.parse(fs.readFileSync(path.join(DATA, `zt_ths_${DATE}.json`), "utf8"));
const pool = (src.rows || []).map((r) => ({
  c: r.code, n: r.name,
  lbc: r.lbc || 1,
  fbt: r.fbt ? Number(String(r.fbt).slice(0, 6)) : null,
  zbc: r.zbc || 0,
  zdp: r.pct,
  amount: r.amount,
  hybk: "",
  reason: r.reason || "",
}));
fs.writeFileSync(path.join(DATA, `zt_pool_${DATE}.json`), JSON.stringify(pool, null, 1), "utf8");
console.log(`pool=${pool.length} -> zt_pool_${DATE}.json`);
