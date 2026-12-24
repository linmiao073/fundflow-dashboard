// fetch_risk.js — 涨停池个股风险扫描（公告标题口径）
// 用法: node scripts\fetch_risk.js [YYYYMMDD]
// 来源: 东方财富公告接口 np-anotice-stock.eastmoney.com（与被封的 push2 不同主机，已验证 200）
// 输出: data/risk_<YYYYMMDD>.json
//   { date, generated, items:[{ code,name,level,tags:[{tag,title,date}],note }] }
// 分类: high=ST/退市/停牌/处罚立案(回看60天)；mid=减持冻结/解禁/股权/诉讼/问询/业绩(30天)；low=交易风险提示(4天)
const fs = require("fs");
const path = require("path");
const WS = path.resolve(__dirname, "..");
const DATA = path.join(WS, "data");

const UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function getJson(url) {
  let lastErr;
  for (let t = 0; t < 3; t++) {
    try {
      const ctl = new AbortController();
      const timer = setTimeout(() => ctl.abort(), 15000);
      const r = await fetch(url, {
        signal: ctl.signal,
        headers: { "User-Agent": UA, Referer: "https://data.eastmoney.com/" },
      });
      clearTimeout(timer);
      return await r.json();
    } catch (e) { lastErr = e; await sleep(500 * (t + 1)); }
  }
  throw lastErr;
}

// 正向/中性词：命中这些不判风险（除非另有高危规则）
const POSITIVE = /增持|回购|回购注销|撤销风险警示|摘帽|预增|预盈|盈利|扭亏|扭亏为盈|解除质押|解除冻结|股份回购|分红|派息|中标|签订合同|收购完成|未实施减持|减持计划届满|减持完成|回购完成|胜诉|和解|解除担保|非本公司事项|非公司事项|实施完毕|执行完毕|解质押|解除质押|审核问询|限制性股票激励计划/;

// 规则顺序：高危在前；一条公告只归到第一条命中的规则
// days=该类事件回看天数：处罚/立案/退市/ST 类长尾风险保留 60 天，其余 30 天，交易风险提示/质押 4 天
const RULES = [
  { level: "high", tag: "退市风险", re: /终止上市|面值退市|退市风险|退市整理|低于面值|面值.*退市/, days: 60 },
  { level: "high", tag: "ST/风险警示", re: /风险警示|实施其他风险警示/, days: 60 },
  { level: "high", tag: "停牌", re: /停牌/, days: 60 },
  { level: "high", tag: "处罚/立案", re: /行政处罚|事先告知书|立案|调查|监管措施|警示函|监管函|通报批评|纪律处分|罚款|诚信档案|信息披露违法|违规/, days: 60 },
  { level: "mid", tag: "监管问询", re: /问询函|关注函|监管问询|年报问询|问询/, days: 30 },
  { level: "mid", tag: "减持/冻结", re: /减持|冻结|司法拍卖|强制卖出|平仓|被动减持/, days: 30 },
  { level: "mid", tag: "限售解禁", re: /限售股解禁|解禁|限售股上市|解除限售/, days: 30 },
  { level: "mid", tag: "股权变动", re: /权益变动|实际控制人变更|控制权变更|控制权转让/, days: 30 },
  { level: "mid", tag: "诉讼/仲裁", re: /重大诉讼|仲裁|诉讼/, days: 30 },
  { level: "mid", tag: "业绩风险", re: /首亏|续亏|预亏|预减|净利润亏损|亏损|商誉减值|业绩下滑|审计意见|非标|减值准备|会计差错|前期差错/, days: 30 },
  { level: "low", tag: "风险提示/澄清", re: /风险提示|澄清|媒体传闻|传闻核查/, days: 4 },
];

// 纯例行异常波动公告：不构成基本面风险，不进预警名单
const ROUTINE = /异常波动/;

function classify(title) {
  if (POSITIVE.test(title)) return null;
  for (const rule of RULES) {
    if (rule.re.test(title)) return rule;
  }
  if (ROUTINE.test(title)) return "routine";
  return null;
}

function stripName(name, title) {
  return title.replace(new RegExp("^" + name + "[:：]"), "").trim();
}

// display_time 形如 2026-12-21 18:40:54:330（秒后冒号毫秒），Date 直接解析为 NaN，手工取到秒
function parseTs(s) {
  if (!s) return NaN;
  const m = String(s).match(/(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2}):(\d{2})/);
  if (!m) return NaN;
  return new Date(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +m[6]).getTime();
}

async function anns(code) {
  const u = `https://np-anotice-stock.eastmoney.com/api/security/ann?sr=-1&page_size=30&page_index=1&ann_type=A&client_source=web&stock_list=${code}&f_node=0&s_node=0`;
  const j = await getJson(u);
  return (j.data && j.data.list) || [];
}

function codeFromRow(r) { return String(r.code || "").padStart(6, "0"); }

async function main() {
  const argDate = process.argv[2];
  const windowDays = parseInt(process.argv[3] || "4", 10);
  const files = fs.readdirSync(DATA).filter((f) => /^zt_ths_\d{8}\.json$/.test(f)).sort();
  if (!files.length) throw new Error("no zt_ths file");
  const file = argDate ? `zt_ths_${argDate}.json` : files[files.length - 1];
  const zt = JSON.parse(fs.readFileSync(path.join(DATA, file), "utf8"));
  const date = zt.date || file.match(/(\d{8})/)[1];

  // 截止日锚定涨停池日期（而不是墙上时钟）：晚间补扫 / 次日回补同一天时，窗口口径一致
  const base = new Date(+date.slice(0, 4), +date.slice(4, 6) - 1, +date.slice(6, 8));

  const items = [];
  let fail = 0;
  for (const row of zt.rows) {
    const code = codeFromRow(row);
    let list = [];
    try {
      list = await anns(code);
    } catch (e) { fail++; console.log("  fetch fail", code, row.name, e.message); continue; }

    const tags = [];
    let maxLevel = null;
    for (const a of list) {
      const t = a.display_time || a.notice_date || "";
      const d = parseTs(t);
      if (isNaN(d)) continue;
      const cls = classify(a.title_ch || a.title || "");
      if (!cls || cls === "routine") continue;
      // 按规则类别各自的回看窗过滤（高危 60 天 / 中危 30 天 / 提示 4 天）
      const ruleCutoff = new Date(base);
      ruleCutoff.setDate(base.getDate() - cls.days);
      ruleCutoff.setHours(0, 0, 0, 0);
      if (d < ruleCutoff.getTime()) continue;
      const title = stripName(row.name, a.title_ch || a.title || "");
      const date = (a.notice_date || t).slice(0, 10);
      const exist = tags.find((x) => x.tag === cls.tag);
      if (exist) {
        exist.count = (exist.count || 1) + 1;
        if (date > exist.date) exist.date = date;
      } else {
        tags.push({ tag: cls.tag, title, date, count: 1 });
      }
      if (!maxLevel || cls.level === "high" || (cls.level === "mid" && maxLevel === "low")) maxLevel = cls.level;
    }

    // 现存 ST：简称前缀直接判定
    if (/^\*?ST|退/.test(row.name)) {
      if (!tags.some((x) => x.tag === "ST/风险警示")) {
        tags.unshift({ tag: "ST/风险警示", title: "当前简称已带风险警示标识", date });
      }
      maxLevel = "high";
    }

    if (tags.length) {
      items.push({ code, name: row.name, level: maxLevel, tags, note: tags.map((x) => x.tag).join("·") });
    }
    await sleep(220);
  }

  const order = { high: 0, mid: 1, low: 2 };
  items.sort((a, b) => order[a.level] - order[b.level]);

  const out = {
    date,
    generated: new Date().toISOString(),
    windowDays,
    source: "eastmoney-notice",
    totalPool: zt.rows.length,
    warned: items.length,
    fetchFail: fail,
    items,
  };
  const outFile = path.join(DATA, `risk_${date}.json`);
  fs.writeFileSync(outFile, JSON.stringify(out, null, 1), "utf8");
  console.log(`risk scan done: ${zt.rows.length} pool, ${items.length} warned, fail ${fail}`);
  for (const it of items) console.log(`  [${it.level}] ${it.code} ${it.name} — ${it.note}`);
}

main().catch((e) => { console.error(e); process.exit(1); });
