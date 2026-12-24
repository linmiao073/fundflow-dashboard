// fetch_ths_concepts.js — 同花顺概念板块全量（名称/代码/今日涨幅/资金/上涨家数 + 指数历史）
// 口径说明：只用"概念板块指数"本身的行情，不用个股题材标签。
// 输出: data/ths_concepts.json  { date, generated, src, items:[{code,name,cid,pct,netflow,upN,date[],close[],high[],low[],amount[]}] }
// 用法: node scripts\fetch_ths_concepts.js [--refresh]     --refresh 只补最近数据（保留已有历史）
const fs = require("fs");
const path = require("path");
const WS = path.resolve(__dirname, "..");
const DATA = path.join(WS, "data");
const OUT = path.join(DATA, "ths_concepts.json");
const HOT = path.join(DATA, "ths_hot_plate.json");
const REFRESH = process.argv.includes("--refresh");

const UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function get(url, referer) {
  let lastErr;
  for (let t = 0; t < 4; t++) {
    try {
      const ctl = new AbortController();
      const timer = setTimeout(() => ctl.abort(), 15000);
      const r = await fetch(url, { signal: ctl.signal, headers: { "User-Agent": UA, Referer: referer || "https://q.10jqka.com.cn/gn/" } });
      clearTimeout(timer);
      const b = Buffer.from(await r.arrayBuffer());
      let txt = b.toString("utf8");
      if (/\ufffd/.test(txt.slice(0, 3000))) { try { txt = new TextDecoder("gb18030").decode(b); } catch (e) {} }
      return txt;
    } catch (e) { lastErr = e; await sleep(500 * (t + 1)); }
  }
  throw lastErr;
}

// 概念榜（一页就带全量 gnSection）；失败时退化为上次的清单，保证每日增量不中断
async function conceptMap() {
  for (let k = 0; k < 3; k++) {
    try {
      const t = await get("https://q.10jqka.com.cn/gn/index/field/199112/order/desc/page/1/ajax/1/");
      const m = t.match(/id="gnSection" value='([\s\S]*?)'/);
      if (!m) throw new Error("gnSection not found len=" + t.length);
      const s = JSON.parse(m[1]);
      const map = {};
      for (const key of Object.keys(s)) {
        const v = s[key];
        if (v && /^\d{6}$/.test(v.platecode || "")) map[v.platecode] = v;
      }
      const rows = Object.values(map);
      if (!rows.length) throw new Error("gnSection empty");
      return rows.map((v) => ({
        code: v.platecode,
        name: v.platename,
        cid: v.cid,
        pct: v["199112"],
        netflow: v.zjjlr,   // 亿元
        upN: v.zfl,
      }));
    } catch (e) {
      console.log(`  conceptMap retry ${k + 1}: ${e.message}`);
      await sleep(2000 * (k + 1));
    }
  }
  if (fs.existsSync(OUT)) {
    const old = JSON.parse(fs.readFileSync(OUT, "utf8"));
    console.log("  !! 概念榜取不到，沿用上次清单", old.items.length, "个");
    return old.items.map((x) => ({ code: x.code, name: x.name, cid: x.cid || "", pct: x.pct && x.pct[x.pct.length - 1], netflow: null, upN: null }));
  }
  throw new Error("concept list unavailable");
}

// 指标历史：last.js(140根) + 当年/去年年报文件（有就并入）
async function history(code) {
  const out = {};
  const urls = [
    `https://d.10jqka.com.cn/v6/line/48_${code}/01/last.js`,
  ];
  const y = new Date().getFullYear();
  if (!REFRESH) urls.push(`https://d.10jqka.com.cn/v6/line/48_${code}/01/${y - 1}.js`, `https://d.10jqka.com.cn/v6/line/48_${code}/01/${y}.js`);
  for (const u of urls) {
    try {
      const t = await get(u, "https://q.10jqka.com.cn/");
      const m = t.match(/\((\{[\s\S]*\})\)/);
      if (!m) continue;
      const j = JSON.parse(m[1]);
      for (const row of String(j.data || "").split(";")) {
        const p = row.split(",");
        if (p.length < 7 || !/^\d{8}$/.test(p[0])) continue;
        out[p[0]] = [ +p[1], +p[2], +p[3], +p[4], +p[6] ]; // open, high, low, close, amount
      }
    } catch (e) {}
    await sleep(60);
  }
  const dates = Object.keys(out).sort();
  return {
    date: dates,
    open: dates.map((d) => out[d][0]),
    high: dates.map((d) => out[d][1]),
    low: dates.map((d) => out[d][2]),
    close: dates.map((d) => out[d][3]),
    amount: dates.map((d) => out[d][4]),
  };
}

async function hotPlate() {
  try {
    const t = await get("https://dq.10jqka.com.cn/fuyao/hot_list_data/out/hot_list/v1/plate?type=concept", "https://eq.10jqka.com.cn/");
    const j = JSON.parse(t);
    const rows = (j.data && j.data.plate_list) || [];
    return {
      generated: new Date().toISOString(),
      items: rows.map((p) => ({ name: p.name, code: p.code, pct: p.rise_and_fall, tag: p.tag || "", hotTag: p.hot_tag || "", rate: +p.rate || 0 })),
    };
  } catch (e) { return { generated: null, items: [] }; }
}

(async () => {
  console.log(`mode=${REFRESH ? "refresh" : "full"}`);
  const list = await conceptMap();
  console.log("concepts:", list.length, "量子:", list.filter((x) => /量子/.test(x.name)).map((x) => x.code + ":" + x.name).join(","));

  let old = { items: [] };
  if (fs.existsSync(OUT)) { try { old = JSON.parse(fs.readFileSync(OUT, "utf8")); } catch (e) {} }
  const oldBy = {};
  for (const it of old.items || []) oldBy[it.code] = it;

  const items = [];
  let ok = 0, fail = [], latest = "";
  for (const c of list) {
    let h = null;
    if (REFRESH && oldBy[c.code] && oldBy[c.code].date) {
      h = await history(c.code); // 仍重取，靠日期合并
    } else {
      h = await history(c.code);
    }
    if (!h || !h.date.length) { fail.push(c.name); continue; }
    // 与旧数据合并（断点续跑/增量）
    const prev = oldBy[c.code];
    if (prev && prev.date && prev.date.length && prev.date[prev.date.length - 1] < h.date[0]) {
      h = {
        date: prev.date.concat(h.date),
        open: prev.open.concat(h.open), high: prev.high.concat(h.high), low: prev.low.concat(h.low),
        close: prev.close.concat(h.close), amount: prev.amount.concat(h.amount),
      };
    }
    const lastBar = h.date[h.date.length - 1];
    if (lastBar > latest) latest = lastBar;
    const n = h.close.length;
    const pct = [];
    for (let i = 0; i < n; i++) pct.push(i ? +(((h.close[i] / h.close[i - 1] - 1) * 100).toFixed(2)) : 0);
    items.push({ ...c, ...h, pct });
    ok++;
    if (ok % 50 === 0) console.log(`  ${ok}/${list.length} ...`);
    await sleep(140);
  }

  const out = { date: latest.replace(/(\d{4})(\d{2})(\d{2})/, "$1-$2-$3"), generated: new Date().toISOString().slice(0, 16).replace("T", " "), src: "ths", items };
  // 补人气榜里出现、但 294 个主表没有的概念（人形机器人 / 人工智能 / 商业航天 …）
  const hot = await hotPlate();
  const have = new Set(items.map((x) => x.code));
  let add = 0, hotFail = [];
  for (const p of hot.items) {
    if (!p.code || have.has(p.code)) continue;
    let h = null;
    for (let t = 0; t < 3 && !h; t++) {
      h = await history(p.code);
      if (!h || h.date.length < 30) { h = null; await sleep(400 * (t + 1)); }
    }
    if (!h) { hotFail.push(p.name); continue; }
    const pct = h.close.map((c, i) => (i ? +(((c / h.close[i - 1] - 1) * 100).toFixed(2)) : 0));
    items.push({ code: p.code, name: p.name, cid: "", pct: pct, netflow: p.netflow ?? null, upN: null, ...h, pct, hotOnly: true });
    add++;
    await sleep(140);
  }
  if (add) out.date = items.map((x) => x.date[x.date.length - 1]).sort().pop().replace(/(\d{4})(\d{2})(\d{2})/, "$1-$2-$3");
  fs.writeFileSync(OUT, JSON.stringify(out), "utf8");
  fs.writeFileSync(HOT, JSON.stringify(hot), "utf8");
  console.log(`done items=${items.length} (+hot ${add}) fail=${fail.length} date=${out.date} size=${(fs.statSync(OUT).size / 1048576).toFixed(2)}MB`);
  if (hotFail.length) console.log("hot-fail:", hotFail.join(" | "));
  if (fail.length) console.log("failed:", fail.slice(0, 15).join(" | "));
})();
