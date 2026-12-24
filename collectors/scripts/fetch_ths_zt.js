// fetch_ths_zt.js — 同花顺涨停池（按日期，可回补历史）+ 涨停原因聚合
// 用法: node scripts\fetch_ths_zt.js [YYYYMMDD|YYYY-MM-DD] [days]
//   不给日期 = 最近交易日；给 days 则从该日往前补齐 N 个交易日（自动跳过周末，接口无数据即停）
// 输出: data/zt_ths_<YYYYMMDD>.json   单日原始
//       data/zt_reason_<YYYYMMDD>.json { date, total, lb, maxLbc, zbr, words:[{w,n,stocks}] }
const fs = require("fs");
const path = require("path");
const WS = path.resolve(__dirname, "..");
const DATA = path.join(WS, "data");

const UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function get(url) {
  let lastErr;
  for (let t = 0; t < 4; t++) {
    try {
      const ctl = new AbortController();
      const timer = setTimeout(() => ctl.abort(), 18000);
      const r = await fetch(url, {
        signal: ctl.signal,
        headers: { "User-Agent": UA, Referer: "https://data.10jqka.com.cn/", Accept: "application/json, text/plain, */*" },
      });
      clearTimeout(timer);
      return await r.text();
    } catch (e) { lastErr = e; await sleep(600 * (t + 1)); }
  }
  throw lastErr;
}

const FIELDS = "199112,10,9001,330323,330324,330325,9002,330329,133971,133970,1968584,3475914,9003,9004";

async function pool(date) {
  const out = [];
  let total = 0;
  for (let page = 1; page <= 6; page++) {
    const u = `https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool?page=${page}&limit=200&field=${FIELDS}&filter=HS,GEM2STAR&order_field=330324&order_type=0&date=${date}`;
    const j = JSON.parse(await get(u));
    if (!j.data || !j.data.info) break;
    total = (j.data.page && j.data.page.total) || total;
    out.push(...j.data.info);
    if (out.length >= total || !j.data.info.length) break;
    await sleep(300);
  }
  return { total, rows: out };
}

// 涨停原因里的题材词：按 + / 、 / , 切段，去掉个股专属描述
const STOP = /^(回购|增持|减持|业绩|预增|预盈|扭亏|扭亏为盈|摘帽|重组|并购|股权转让|控制权|变更|中标|订单|合同|投产|扩产|涨价|提价|收购|定增|配股|分红|高送转|解禁|员工持股|股权激励|国资|央企|国企改革|ST|一字板|换手板|首板|连板|反包|地天板|超跌|低价|小盘|次新|新股|涨停|跌停|海外|出口|内销|渠道|直营|电商直营|直播|抖音|自有品牌|产能|扩能|新产能|新签订单|战略合作|合作|签约|入股|参股|合资|设立|子公司|分公司|专利|研发|量产|中标项目|项目|投资|拟建|拟收购|拟投资|拟|获|获批|通过|发布|推出的|新品|新产品|首发|重庆|上海|北京|广州|深圳|杭州|成都|武汉|海南)$/;

function words(rows) {
  const cnt = {};
  const who = {};
  for (const r of rows) {
    const txt = (r.reason_type || "").replace(/[，,]/g, "+");
    const segs = txt.split("+").map((s) => s.trim()).filter(Boolean);
    const seen = new Set();
    for (let s of segs) {
      s = s.replace(/^(控股|参股|旗下|子公司|拟|投资|收购|设立|合作|与)$/, "");
      if (!s || s.length < 2 || s.length > 14) continue;
      if (STOP.test(s)) continue;
      if (seen.has(s)) continue;
      seen.add(s);
      cnt[s] = (cnt[s] || 0) + 1;
      (who[s] = who[s] || []).push(r.name);
    }
  }
  return Object.entries(cnt)
    .map(([w, n]) => ({ w, n, stocks: who[w].slice(0, 6) }))
    .sort((a, b) => b.n - a.n || a.w.localeCompare(b.w));
}

// "首板" → 1；"3天3板" → 3；"9天5板" → 5；"2连板" → 2
function boardCount(hd) {
  if (!hd) return 1;
  const m = String(hd).match(/(\d+)\s*板/);
  if (m) return +m[1];
  const c = String(hd).match(/(\d+)\s*连板/);
  if (c) return +c[1];
  return 1;
}

async function oneDay(date) {
  const f = path.join(DATA, `zt_ths_${date}.json`);
  const g = path.join(DATA, `zt_reason_${date}.json`);
  if (fs.existsSync(f) && fs.existsSync(g)) return JSON.parse(fs.readFileSync(g, "utf8"));
  const { total, rows } = await pool(date);
  if (!total) return null;
  const bc = rows.map((r) => boardCount(r.high_days));
  const lb = bc.filter((n) => n >= 2).length;
  const maxLbc = bc.reduce((m, n) => Math.max(m, n), 1);
  const zbr = rows.filter((r) => r.change_tag === "LIMIT_BACK").length;
  const rec = {
    date, total,
    lb, maxLbc, zbr,
    rows: rows.map((r) => ({
      code: r.code, name: r.name, lbc: boardCount(r.high_days),
      highDays: r.high_days, fbt: r.first_limit_up_time, zbc: (r.change_tag === "LIMIT_BACK" ? 1 : 0),
      pct: r.change_rate, turnover: r.turnover_rate, amount: r.order_amount, reason: r.reason_type || "",
      type: r.limit_up_type,
    })),
  };
  fs.writeFileSync(f, JSON.stringify(rec), "utf8");
  fs.writeFileSync(g, JSON.stringify({ date, total, lb, maxLbc, zbr, words: words(rows) }), "utf8");
  return { date, total, lb, maxLbc, zbr, words: words(rows) };
}

(async () => {
  const arg = process.argv[2];
  const days = parseInt(process.argv[3] || "1", 10);
  const now = new Date();
  let d = arg ? arg.replace(/-/g, "") : `${now.getFullYear()}${String(now.getMonth() + 1).padStart(2, "0")}${String(now.getDate()).padStart(2, "0")}`;
  let cur = new Date(+d.slice(0, 4), +d.slice(4, 6) - 1, +d.slice(6, 8));
  let got = 0;
  for (let i = 0; i < days * 2 + 5 && got < days; i++) {
    const ymd = `${cur.getFullYear()}${String(cur.getMonth() + 1).padStart(2, "0")}${String(cur.getDate()).padStart(2, "0")}`;
    const wd = cur.getDay();
    if (wd !== 0 && wd !== 6) {
      try {
        const r = await oneDay(ymd);
        if (r) { console.log(`${ymd} 涨停=${r.total} 连板=${r.lb} 最高=${r.maxLbc} 炸板=${r.zbr} 题材词=${r.words.length} 首位=${r.words[0] ? r.words[0].w + "x" + r.words[0].n : "-"}`); got++; }
        else console.log(`${ymd} 无数据（非交易日/未开盘）`);
      } catch (e) { console.log(`${ymd} FAIL ${e.message}`); }
      await sleep(500);
    }
    cur = new Date(cur.getTime() - 86400000);
  }
})();
