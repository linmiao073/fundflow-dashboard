# A股资金流看板 · 完整项目文档

> 用途：项目交接 / 在全新项目里重做一版。本文覆盖架构、数据源、字段口径、前端渲染、发布流程、定时任务、已知坑与重建步骤。
> 文档生成日期：2026-12-11（数据截至 2026-12-11 收盘）。

---

## 1. 项目概览

- 线上地址：https://linmiao073.github.io/fundflow-dashboard/
- 代码仓库：`https://github.com/linmiao073/fundflow-dashboard`（`main` 为源码分支，`gh-pages` 为发布分支，内容与 main 相同，靠强制推送同步）
- 形态：纯静态站点，零构建、零框架、零 CDN 依赖。HTML + 原生 JS + SVG 手绘图表。
- 本地目录：`C:\Users\game-netease\lobsterai\project\fundflow`
- 数据工作区（采集脚本 + 原始数据库）：`C:\Users\game-netease\AppData\Roaming\LobsterAI\openclaw\state\workspace-stockexpert`
  - `scripts/` 采集与加工脚本
  - `data/` 原始历史库（JSON）
- 更新方式：`update_site.ps1` 一条命令完成「采集 → 加工 → 导出 → 发布」，由定时任务在工作日 16:00 调用。
- 设计取向：手机优先、单列卡片、深色默认 + 浅色可切换；所有数字来自真实接口，采集不完整就拒绝发布。

### 1.1 目录结构

```
fundflow/                          # 站点（git 仓库）
├─ index.html                      # 今日整体
├─ huisu.html                      # 近几日回顾
├─ duanxian.html                   # 短线情绪
├─ ladder.html                     # 连板梯队矩阵（日期 × 板数）
├─ fishpond.html                   # 养鱼池
├─ qushi.html                      # 趋势波段
├─ guojia.html                     # 国家队/ETF
├─ assets/
│  ├─ site.css                     # 共用样式 + 主题变量
│  └─ base.js                      # 共用工具、导航、图表、主题按钮
├─ data.js                         # window.DATA = {...}（页面直接 <script> 加载）
├─ data.json                       # 同一份数据的 JSON（给脚本/定时任务读）
├─ data/sub_flow.json              # ETF 一级市场净申购（由 build_etf_subflow.py 生成）
├─ sentiment.json                  # 当日情绪原始数据（collect_sentiment.js 输出）
├─ sentiment_history.json          # 情绪历史
├─ fishpond.json / fishpond.js     # 养鱼池数据（window.FISH）
├─ ladder.json / ladder.js         # 连板梯队矩阵（window.LADDER，build_ladder.py 输出）
├─ export_data.py                  # 原始库 → data.js/data.json
├─ build_fishpond.py               # 新浪行业 → fishpond.json/js
├─ build_ladder.py                 # 涨停池历史 → ladder.json/js（逐日自算连板高度）
├─ update_site.ps1                 # 每日更新总入口
├─ update.log                      # 运行日志
├─ .nojekyll                       # 关闭 GitHub Pages 的 Jekyll
└─ README.md                       # 面向读者的简版说明

workspace-stockexpert/
├─ scripts/
│  ├─ collect_node2.js             # 东财板块资金流（核心）
│  ├─ collect_sentiment.js         # 涨停/跌停/炸板/连板（情绪）
│  ├─ collect_ths.py               # 同花顺涨停板块/题材/玄学
│  ├─ build_board_strength.py      # 题材强度、龙头、梯队
│  ├─ collect_breadth.py           # 同花顺行业页 → 全市涨跌家数
│  ├─ collect_etf_share.js         # ETF 份额快照 + 交易所申赎历史
│  ├─ collect_etf_share_hist.py    # 交易所日度份额区间抓取
│  └─ build_etf_subflow.py         # 份额变化×收盘价 → 净申购
└─ data/
   ├─ flow_history.json            # 板块×日期 主力净流入（元），约 1.2 MB
   ├─ daily_flow_raw.json          # 当日快照：flow/meta/stocks/etfs
   ├─ boards_cache.json            # 板块代码-名称缓存（clist 被封时兜底）
   ├─ etf_watch.json               # 监控 ETF 清单（secid/name）
   ├─ etf_daily.json / etf_history.json
   ├─ etf_share_history.json       # 交易所口径份额历史
   ├─ ths_sentiment.json           # 同花顺题材/涨停原因/玄学/跌停板块
   ├─ board_strength.json          # 题材强度与龙头
   ├─ breadth.json                 # 全市涨跌家数（按行业板块）
   ├─ zt_pool_YYYYMMDD.json        # 东财涨停池原始快照
   ├─ fishpond_history.json        # 养鱼池板块涨幅快照（算连涨）
   └─ mainline_watch.json          # 主线监控的人工/半自动配置
```

---

## 2. 数据流

```
东财 push2ex / push2delay / push2his ─┐
同花顺 10jqka（涨停板块、行业页）  ─┼─> scripts/* 采集 ─> data/*.json 原始库
新浪行业（养鱼池）                ─┤
沪深交易所（ETF 份额）            ─┘
                                        │
                               export_data.py
                                        │
                        data.js (window.DATA) + data.json
                                        │
                    6 个 HTML 页面（原生 JS 渲染 SVG/DOM）
                                        │
                          git push main + gh-pages
                                        │
                              GitHub Pages（CDN）
```

关键原则：**原始库只追加不覆盖，导出层统一口径，前端只渲染不计算业务规则**（累计、去重、同日校验都在 Python 里做完）。

---

## 3. 数据源与采集脚本

### 3.1 板块资金流：`collect_node2.js`

- 数据源：东方财富
  - K 线资金流：`https://push2delay.eastmoney.com` 或 `https://push2his.eastmoney.com`
    `/api/qt/stock/fflow/daykline/get?lmt=0&klt=101&secid=90.<板块代码>&fields1=f1,f2,f3,f7&fields2=f51,f52`
  - 板块列表：`/api/qt/clist/get?...&fs=m:90+t:2`（`m:90 t:2` 即东财行业板块，约 496 个）
  - 个股榜：`fs=m:0+t:6` 按 `f62`（主力净额）排序
- 并发：6 个 worker，单请求 12 ms 间隔，每 100 个 sleep 400 ms；单请求 9 s 超时、3 次重试。
- 输出：
  - `daily_flow_raw.json`：`{fetchedAt,total,flowCount,flow,meta,stocks:{marketTop,boards},etfs}`
  - `flow_history.json`：按板块名合并，`{板块名: {"YYYY-MM-DD": 净流入元}}`，只保留最近 12 日（`lmt=0` 但代码取 `slice(-12)`）
  - `etf_daily.json` / `etf_history.json`：ETF 当日价格、涨跌幅、成交额、主力净额、近 7 日成交额
- 兜底：clist 全部失败时读 `boards_cache.json`（只有代码/名称/市值），此时 `meta` 的 pct/turnover 为空、个股榜为空，但资金流仍可跑。
- 关键校验：`flowCount >= 400`（满额 496）才允许发布，避免半截数据污染历史库。

### 3.2 情绪：`collect_sentiment.js`

- 数据源：东财 `push2ex.eastmoney.com`
  - 涨停池 `getTopicZTPool`、跌停池 `getTopicDTPool`（`ut=7eea3edcaed734bea9cbfc24409ed989`）
  - 指数涨跌：`push2.eastmoney.com/api/qt/ulist.np/get?secids=1.000001,0.399001...`
- 产出：`fundflow/sentiment.json` + `data/sentiment_history.json`
- 字段：`date(yyyymmdd) / ztCount / dtCount / zbCount / zbr(炸板率) / maxLbc / score / phase / signals[] / high[]（连板梯队）/ dtBoards`
- 评分：涨停数、连板数、炸板率、最高板、涨跌家数等加权成 0-100 的 `score`，并映射阶段（冰点/分歧/修复/主升等）。

### 3.3 同花顺题材：`collect_ths.py`

- 数据源：
  - `https://data.10jqka.com.cn/dataapi/...`（涨停板块列表、板块成分、涨停原因）
  - `https://push2ex.eastmoney.com` 涨停池（补充个股所属行业 `hybk`）
  - 新浪 K 线（指数备用）
- 产出 `data/ths_sentiment.json`：
  - `date`（yyyymmdd）
  - `themes[]`：`{rank,name,zt,lb,high,codes[],reps[{code,name,reason}]}`
  - `boardTheme`：行业板块 → `{theme, n, cover}`（该行业涨停股里有多少比例属于某题材）
  - `xuanxue[]`：公告原文含「羊年/字辈/谐音/生肖/重名」的个股
  - `dtBoards[]`：跌停板块
  - `stockConcepts`：个股 → 概念
- 需要同花顺 cookie/token 时用 `scripts/_ths_token.py` 刷新 `data/ths_token.json`。

### 3.4 题材强度与龙头：`build_board_strength.py`

- 输入：`ths_sentiment.json` + 东财涨停池（并落盘 `zt_pool_YYYYMMDD.json`）
- 强度指数：`涨停×3 + 连板×2 + 最高板×8 + 三板以上×5`，归一化到 100
- 只比「合并子题材后的主线组」：子题材与父题材涨停股重合 ≥70% 时并入父题材，同一只票不重复计数
- 龙头判定：板块内 连板最高 → 首封最早 → 封单最大；且个股所属行业必须在该题材映射的行业里。被多个题材同时收录的「通用票」（如中京电子这种 PCB 票被 7 个题材收录）不当单一板块龙头。
- 产出 `board_strength.json`：`groups[]`（含 `scoreU/ztU/lbU/maxLbcP/ladderU/leaderU/topTicketU/subs`）、`hyBoards[]`、`topLadder[]`、`summary`、`ztTotal`、`marketMax`

### 3.5 全市涨跌家数：`collect_breadth.py`

- 数据源：同花顺行业页 `https://q.10jqka.com.cn/thshy/`（2 页共 90 个板块）
- 每板块取：涨跌幅、成交额、净流入、上涨家数、下跌家数、领涨股
- 合计即全市场（约 580 涨 / 4900 跌时与新浪全市场扫描一致，误差来自停牌与北交所）
- 为什么不用东财：本机 `push2/push2delay` 常被重置，同花顺行业页稳定。
- 产出 `breadth.json`：`{date, up, down, total, upRatio, boards[], upBoards[], downBoards[]}`

### 3.6 ETF 份额与净申购

- `collect_etf_share.js`
  - 上交所：`https://query.sse.com.cn/commonQuery.do?...`（ETF 规模，分页 1000）
  - 深交所：`https://www.szse.cn/api/report/ShowReport?SHOWTYPE=xlsx&CATALOGID=scsj_fund_jjgm`
  - 产出/追加 `etf_share_history.json`
- `collect_etf_share_hist.py <start> <end>`：按区间补抓交易所日度份额（T+1 确认，所以当日份额通常要次日才有）
- `build_etf_subflow.py`：`净申购 = (当日份额 − 前一日份额) × 收盘价`，聚合为 5 组
  - 产出 `fundflow/data/sub_flow.json`：`{dates[], note, tabs[{key,name,today,d5,d20,since,series[{d,v,cum}],members,n}]}`
  - `key`：`all / broad / industry / gold / hs300`（页面只展示前 4 组，`hs300` 预留）
- 口径提醒：ETF 净申购（一级市场申赎）≠ ETF 二级市场主力净流入，页面上分开展示。

### 3.7 养鱼池：`build_fishpond.py`

- 数据源：新浪行业（49 个行业节点）+ 板块内涨幅榜
- 活跃度 = 成交额分位 × 65% + |涨跌幅| 分位 × 35%
- 取 TOP20，每板块取池内最强 3 只（涨幅优先、成交额过滤）
- 连涨天数读 `data/fishpond_history.json`
- 产出 `fishpond.json` 与 `fishpond.js`（`window.FISH`，为了 `file://` 本地打开也不跨域）

### 3.8 连板梯队矩阵：`build_ladder.py`

- 输入：工作区 `data/zt_ths_YYYYMMDD.json`（同花顺涨停池逐日快照，`fetch_ths_zt.js` 可按日期回补）
- **连板高度逐日自算**：`今天 = 昨天 + 1`（昨天在这只票的涨停池里），否则重置为 1。
  接口 `high_days` 里的「N 天 M 板」是 N 天内 M 板，不等于连板，直接拿来当高度会把反包串成斜线。
  因此出现过断板再涨停的票（反包）在本表记 1 板；本表「连板 N 只」小于短线页的接口口径。
- 链条：窗口内曾到 2 板及以上的票，取最近一段连续涨停，记 `start`（首板日）/`end`/`hi`/`alive`/`broke`。
- 格子：2 板以上全留；1 板只留「次日真的晋到 2 板」的首板（斜线起点）；每格按封单额排序，
  默认展示前 2 只、其余用「＋n」折叠。不计 ST / 退市整理。
- 头部：`maxLbc` + 龙头（同高度里封单最大）+ 一句话（高度/连板/涨停的环比：高度打开 / 修复只来一半 / 接力修复 / 退潮未止 / 分歧中继）
- 晋级率：昨日连板票今天仍在涨停池的比例；断板：昨日连板、今天不在池子
- 产出 `ladder.json` 与 `ladder.js`（`window.LADDER`），窗口默认 23 个交易日（`--days N` 可改）
- 每天由 `update_site.ps1` A 链回补 26 个交易日（已有文件跳过），C 链重建页面数据

### 3.9 「N 天 M 板」记录：断板走趋势（同一份 `build_ladder.py`）

- 动机：梯队表只数「连续板」，断板后回封、走趋势的票在表里会被压成 1 板甚至消失，用户需要单独记账。
- 口径（自算，可复现）：从今天往前回溯，**相邻两板间隔 ≤ `NB_GAP`(3) 个交易日**就连记、**总跨度 ≤ `NB_SPAN`(10) 个交易日**；
  `N` = 首板→今天（或最近一次涨停）的交易日数（含两端），`M` = 其间涨停次数。
  `M < N` 即断过板 → 记「N 天 M 板」；`M == N` 是连续板，仍归梯队表那套口径。
  抽样对照接口 `high_days`（12-24：东信和平 5天3板、铁流股份 8天4板、天融信 7天3板 等）逐条一致，
  接口个别值（如 600579 中化装备「2天2板」，本地池里 12-24 无板）以本地涨停池为准。
- 产物字段：
  - `rows[].cells[板数][].nb = {n, m}`：该格这只票当天的 N/M（断板型才给），前端渲染 `◆` + 名称上色。
  - `trend[]`：窗口内**最近一次涨停**为锚的断板型记录 `{name, code, n, m, broke(N-M), start, last, ago(距今交易日), today, lb(当日连板), why}`，按 `今日优先 → ago → M 降序`。
  - `head.trend = {today, d5, all}`：今日触发 / 近 5 日 / 窗口内只数。
  - `rule = {span, gap}`：口径参数，前端口径卡直接引用，不写死。
- 页面（`ladder.html`）：矩阵卡下方新增「X 天 X 板 · 断板走趋势」卡——3 个 KPI + **按最近涨停日归组**的记录（今日组用琥珀色 chip、更早用紫色），
  每条 chip 为 `名称 + N天M板 + 断k`，悬停给「首板→最近板 / 断板次数 / 现连板 / 涨停原因」；明细只保留近 10 个交易日，更早给一行汇总。
- 矩阵标注：「断板型」的格子前加 `◆`（`--nb` 紫色，浅色主题深紫），名称同时上色；最高板格仍保持琥珀色（`td.hi` 优先），
  图例与口径卡都写明 `◆` 含义。历史行按当日重算，标签会随后续走势变化，这一点写在卡片口径里。

### 3.10 涨停基因 · 复盘二次筛（`build_gene.py` / `gene.html`）

- 动机：每日复盘筛出的候选里混着两类废票——「近一年没涨停过」（题材再好也接不了力）和「涨停即出货」（封得住、次日必砸）。
  在晋级研判前先过一道基因，等于给候选池加一道硬门槛。
- 数据：腾讯前复权日线 `web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={sym},day,,,260,qfq`（东财 push2his 在云主机被封，同第 18 节）。
  涨停判定按板块幅度：主板 10 / 创业板·科创 20 / 北交所 30 / ST 5，留 0.2pp 容差（复权残差与四舍五入）。
- 指标（每股）：`n250` 近 250 交易日涨停次数、`n60` 近 60 日、`last` 最近涨停距今交易日、`maxlb` 近一年最长连板、
  `prem1`/`win1` 涨停次日平均涨幅与次日胜率、`prem5` 涨停后 5 日均幅、`ztdays` 最近 5 个涨停日。
- 评分 = 涨停次数 30 + 近 60 日内 20 + 新鲜度 15 + 连板高度 15 + 溢价能力 20（次日均幅 10 + 次日胜率 10），封顶 100。
- 等级：A = 分≥70 且 `n250≥3` 且 `win1≥55%`；B = 分≥50；C = 其余（`n250=0` 直接 C）。
- 结论：`n250=0` → 剔除；`n250≥3` 且 `win1<45%` → 降级（涨停即出货）；C 级 → 降级；其余 → 保留。
- 候选来源（去重后标 `src[]`）：`今日涨停池`（`zt_ths_*.json`，含首板）、`连板梯队`（最新一日 cells）、`题材代表`（`data.json themes[].reps`）、
  `打板板块`（`dtBoards[].stocks`）、`资金榜`（`data.json stocks`）、`养鱼池`（`fishpond.json ponds[].fish`）。
- 产物：`gene.json` / `gene.js`（`window.GENE`）= `{date, generated, source, rule, stats{checked,keep,down,drop,A,B,C,hot}, bySrc[{src,n,keep,rate}], items[], missing[], caliber}`；
  `items[]` 每只含 `c,n,src[],lb,nb,high,seal,turn,zbc,why,hot` + 上述基因字段 + `score,grade,verdict`。
- 页面（`gene.html`）：KPI（A/B/C/今日涨停）、按来源保留率 chips、四个筛选（全部 / 仅保留 / A 级 / 今日涨停，**默认仅保留**）、
  三个分区（保留 / 降级 / 剔除），每条一行指标 + 结论理由 + 来源标签；导航「涨停基因」排在「连板梯队」后。
- 管线：必须放在 `export_data.py` **之后**（要读它产出的 `data.json`），`run_cloud.sh` 与 `update_site.ps1` 均已接在末尾。
  全量 ~100 只票、8 线程取日线约 10 秒。

---

## 4. 数据字典（data.json / data.js）

单位：除特别说明外，资金均为**亿元**，保留 1-2 位小数。原始库为「元」，导出时统一 `/1e8`。

| 字段 | 类型 | 说明 |
|---|---|---|
| `generatedAt` | string | 导出时间，北京时间 `YYYY-MM-DD HH:MM` |
| `date` | string | 数据最新交易日（取 `flow_history.json` 中最大日期） |
| `market` | array | 近 30 个交易日 `{d, v}`，`v` = 一级行业合计主力净流入 |
| `today` | object | `{total, top[12], bottom[12], inCount, outCount, detailSum}`；`top/bottom` 元素 `{name,v,pct,rate,cap}` |
| `cum` | object | `{days:12, up[12], down[12]}`，元素 `{name,v,days}`，`days` = 区间内净流入天数为正的天数 |
| `history` | object | 见 4.1 |
| `mainline` | array | 题材主线（真实题材 × 行业资金印证），见 4.2 |
| `subThemes` | array | 被合并的子题材 `{theme,parent,zt,lb,high}` |
| `flowCandidates` | array | 旧口径「行业板块组」候选 `{rank,line,rep,boards,d5,d3,today,streak,pct,evidence,upgrade,invalidate,note,series}` |
| `themes` | array | 同花顺题材前 8：`{rank,name,zt,lb,high,xuanxue,reps[4]}` |
| `xuanxue` | array | `{code,name,themes,text}`，`text` 为公告原文 |
| `dtBoards` | array | 跌停板块 |
| `themesDate` | string | 题材日期 `yyyymmdd` |
| `themesStale` | bool | 题材日期与行情日期不一致时为 true，且题材字段已被清空 |
| `breadthStock` | object | `{date,up,down,total,upRatio,upBoards[10],downBoards[8],nBoards}`；板块元素 `{name,up,down,pct,leader,leaderPct}` |
| `boardStrength` | object | 见 4.3 |
| `stockConcepts` | object | 个股代码 → 概念数组（只保留当日连板梯队里的票） |
| `faded` | array | 已退潮 `{line,desc}` |
| `etf` | array | `{code,name,pct,amount,flow,cum5,vr,isIndex}`，`vr` = 当日成交额 / 近 5 日均额 |
| `etfSeries` | object | 见 4.4 |
| `sentiment` | object/null | 情绪原始对象；日期与 `date` 不一致时置 null |
| `sub` | object | ETF 净申购（同 `data/sub_flow.json` 内容） |
| `rotation` | array | 近 16 日相邻 TOP10 板块 Jaccard 重合度 `{d,j}` |
| `stocks` | array | 今日个股主力净流入 TOP10 `{code,name,price,pct,v}` |
| `regime` | object | 市场状态 `{threeX, ...}`（来自 `mainline_watch.json`） |

### 4.1 `history`（近几日回顾页专用）

```json
{
  "days": [
    {"d":"2026-12-11","total":-277.4,"inCount":190,"outCount":300,
     "top":[{"name":"其他计算机设备","v":19.1}],
     "bottom":[{"name":"元件","v":-40.5}]}
  ],
  "cum5":  {"days":5,  "up":[{"name":"...","v":34.1,"days":4}], "down":[...]},
  "cum10": {"days":10, "up":[...], "down":[...]}
}
```

- `days` 固定取最近 10 个交易日。
- `total` 为全市场口径（一级行业合计，与 `market[].v` 同口径）。
- `inCount/outCount` 为二级及以下板块（去掉 31 个一级行业）中净流入/流出为正/负的个数。
- `top/bottom` 各 5 个，已按 `_base_name` 去掉 `Ⅱ/Ⅲ/Ⅳ` 后缀去重（避免「白酒Ⅱ」「白酒Ⅲ」同时占榜）。
- `cum5/cum10` 各取 TOP12/BOTTOM12，同样去重。

### 4.2 `mainline` 元素

```json
{
  "rank": 1, "theme": "华为概念", "zt": 12, "lb": 5, "high": "4板",
  "boards": ["消费电子","光学光电子","通信设备"],
  "cover": 0.62, "d5": 34.1, "d3": 12.0, "today": 8.2,
  "reps": [{"code":"002045","name":"国光电器","lb":3,"board":"3板","reason":"..."}],
  "xuanxue": false,
  "evidence": "涨停 12 家 / 连板 5 只 / 高度 4板；行业板块 消费电子/光学光电子 涨停股中 62% 属该题材",
  "upgrade": "题材内出现更高连板 + 板块单日≥20亿净流入",
  "invalidate": "高位断板无接力，涨停家数连续 2 日缩水 30% 以上",
  "note": null,
  "series": [{"d":"2026-12-01","v":3.1}]
}
```

- 入选门槛：`zt >= 5` 或 `lb >= 4`。
- 板块映射优先级：`boardTheme`（同花顺涨停股所属行业）→ `THEME_BOARDS` 关键词兜底（机器人/芯片/人工智能/华为/汽车/消费）。
- `series` 为映射板块合计的近 10 日资金流。

### 4.3 `boardStrength`

```json
{
  "date": "2026-12-11", "ztTotal": 53, "marketMax": "5板", "summary": "...",
  "groups": [{
    "name":"机器人","score":100,"zt":14,"lb":6,"maxLbc":4,"maxAny":4,"tag":"主线",
    "ladder":{"1":10,"2":3,"3":1},
    "topOwn":"...",
    "leader":{"code":"...","name":"...","lbc":4,"fbt":"09:31","fund":1.2,"zbc":0,"hybk":"自动化设备","by":"..."},
    "topTicket":{...},
    "subs":["人形机器人","减速器"]
  }],
  "hyBoards":[{"name":"自动化设备","zt":8,"lb":3,"maxLbc":2,"leader":{...}}],
  "topLadder":[{"h":"5板","n":2,"stocks":[{"name":"...","owner":"机器人","fbt":"09:35","zbc":1}]}]
}
```

- 导出时把内部字段 `scoreU/ztU/lbU/maxLbcP/ladderU/leaderU/topTicketU` 重命名为上表的短名。
- `hyBoards` 取前 10，`topLadder` 每层最多 8 只。

### 4.4 `etfSeries`

```json
{
  "dates": ["2026-11-13", "..."],
  "rows": [{"code":"510300","name":"沪深300ETF","flows":[1.2,null],"amounts":[30.1,null]}],
  "total": [{"d":"2026-11-13","v":5.2,"cum":5.2}],
  "hs300": [{"d":"2026-11-13","v":3.1,"cum":3.1}],
  "hs300Codes": ["510300"], "hs300Names": ["沪深300ETF(华泰柏瑞)"]
}
```

- 窗口 20 个交易日；`null` 表示该 ETF 当日无数据（页面断线处理）。
- `hs300` 目前只含 `510300`，扩展时在 `export_data.py` 的 `HS300_CODES` 追加（510310 易方达 / 159919 嘉实 / 510330 华夏）。

---

## 5. 口径与业务规则

1. **一级行业列表（`BLACK`）**：31 个申万一级行业名（电子、通信、计算机、医药生物……综合、电力），用于把「全市场」从板块里剥离。计算市场总量时排除 `电力`（避免与「公用事业」重复）。
2. **市场总量**：`sum(flow[一级行业][d])`，不是所有板块相加（否则二三级板块会重复计入）。
3. **板块榜**：`uni = flow 中不在 BLACK 的板块`，按当日净流入排序取 TOP12/BOTTOM12。
4. **去重**：东财存在「白酒Ⅱ/白酒Ⅲ」这类同源分级板块，榜单与累计榜统一用正则 `[ⅡⅢⅣ]+$` 去后缀，同名只保留第一个。
5. **同日校验（重要）**：
   - `sentiment.date != date` → `sentiment = null`（页面不显示情绪徽章）
   - `ths.date != date` → `themesStale = true`，清空 `themes/boardTheme/dtBoards`
   - `board_strength.date`、`breadth.date` 与 `date` 不一致 → 对应块置空
   - 原因：盘中重跑时板块 daykline 还是上一交易日，情绪/题材却是当日盘中，混在一起会「串日」。
6. **情绪展示**：炸板率取整百分比（`>1` 视为已是百分数，`<=1` 乘 100）；最高连板取整。
7. **题材合并**：子题材与已接受题材的涨停股重合 ≥70% → 记为 `subThemes`，不单独占主线名额。
8. **玄学**：只在公告原文出现「羊年/字辈/谐音/生肖/重名」等字样时标记，不臆测。
9. **龙头**：连板最高 → 首封最早 → 封单最大，且行业必须匹配题材映射；多题材通用票不当单一龙头。
10. **ETF 申赎**：`(当日份额 − 前一日份额) × 收盘价`，份额为交易所 T 日规模、T+1 确认；与二级市场主力净流入不是同一指标。
11. **涨跌家数**：同花顺行业页 90 个板块逐板块汇总，与全市场扫描有少量误差（停牌、北交所）。
12. **旋转指标**：相邻两日 TOP10 板块的 Jaccard 系数，衡量轮动速度。

---

## 6. 前端实现

### 6.1 页面清单

| 文件 | 标题 | 主要内容 |
|---|---|---|
| `index.html` | A股资金流 · 今日整体 | 4 个 KPI（今日/近5日/流入流出板块数/第一主线）、近 30 日柱状、市场状态与宽度、全市涨跌家数（板块榜）、今日流入/流出 TOP12 |
| `huisu.html` | 近几日回顾 · 大盘资金流向 | 近 10 日净流入柱 + 累计线、逐日明细表、近 5/10 日板块累计 TOP12（chip 切换） |
| `duanxian.html` | 短线情绪 · 涨停题材 | 情绪分与阶段、连板高度分布、题材主线榜、板块强度与龙头、玄学炒作、涨停板块 TOP10、连板板块、高位板梯队、跌停/退潮板块 |
| `ladder.html` | 连板梯队 · 逐日高度 | 日期 × 板数矩阵（斜线＝同一只票的连板路径）、头部「日期 / 高度·龙头 / 一句话」、涨停·连板·昨日连板留存·断板、在板链条与昨日断板 |
| `fishpond.html` | 养鱼池 · 板块活跃度 TOP20 | 板块排名 + 每板块鱼池格（最强 3 只、红绿强度牌、连涨标记） |
| `qushi.html` | 趋势波段 · 主线与板块资金 | 主线监控（题材 × 行业印证）、今日与 12 日板块资金榜、旧口径行业候选、已退潮 |
| `guojia.html` | 国家队 · ETF 申赎与宽基资金 | ETF 净申购 4 个页签（全A/宽基/行业/黄金）、沪深300ETF 主力净流入、每支 ETF 缩略图与热力图、监控 ETF 明细、个股 TOP10 |

每个页面结构统一：

```html
<script src="data.js"></script>
<script src="assets/base.js"></script>
<script>
  const body = APP.mount({ page: 'index.html', title: 'A股资金流 · 今日整体' });
  // 然后用 APP.$ / APP.fmt / APP.rows / APP.barLine 渲染
</script>
```

`fishpond.html` 额外加载 `fishpond.js`，用 `window.FISH`，并传 `suffix:''`（数据时间与主力资金不同源）。

### 6.2 `assets/base.js` 提供的能力

- `APP.D`：`window.DATA`
- `APP.$(id)`：`getElementById`
- `APP.fmt(v,d)` / `APP.fmt0`：带正负号的数字格式化，`null` 显示 `-`
- `APP.cls(v)`：`up/dn` 类名（红涨绿跌）
- `APP.esc(s)`：HTML 转义
- `APP.nav(active)`：顶部 6 页导航
- `APP.mount({page,title,badges,suffix,foot})`：注入 `nav + header + #body + footer`，写日期、徽章、主题按钮，返回 `#body` 元素
- `APP.barLine(el, rows, opt)`：SVG 柱 + 累计折线，`rows` 元素 `{d,v,cum}`，自适应零轴、刻度、每 4 日一个 x 标签
- `APP.rows(el, list, withPct)`：横向条形榜，红涨绿跌，可选显示涨跌幅
- `APP.defaultFoot()`：默认页脚口径说明

### 6.3 主题系统（2026-12-08 新增）

- 默认深色：`:root { --bg:#0b0e14; --bg2:#121722; --card:#151b27; --card2:#1a2231; --line:#232c3d; --txt:#e6ebf5; --dim:#8a95a8; --dim2:#5d6879; --up:#f0483e; --dn:#22b573; --acc:#4a8cff; --warn:#f5a623; --r:14px }`
- 浅色：`:root[data-theme="light"] { ... }` 覆盖同一组变量（背景 `#f7f9fc`、卡片白、文字 `#1c2635`、涨 `#d93a30`、跌 `#128a55`、主色 `#2f6fd0`）
- 因为页面大量用变量，覆盖 `:root` 即可整体换肤；少数硬编码的灰字/标签/热力图底色另有 `[data-theme="light"] .xxx` 逐条覆盖（见 `site.css` 第 1 节末尾）
- 按钮：`base.js` 在 header 右侧注入 `<button id="themeBtn">`，点击切换 `document.documentElement.dataset.theme`，写 `localStorage['ff-theme']`；页面加载时先读 localStorage 再渲染，避免闪白
- 页面内联颜色已改为 CSS 变量（`var(--warn)`、`var(--dim)`、`var(--dim2)`、`var(--ok)`、`var(--card2)`）

### 6.4 图表

- 全部手写 SVG，无图表库。
- 柱状：`barLine` 用 `viewBox="0 0 900 250"`，`preserveAspectRatio` 自适应宽度；零轴居中，左轴为当日值，右轴为累计值。
- 热力图：`guojia.html` 用单元格背景 `rgba(240,72,62,a)` / `rgba(34,181,115,a)`，透明度按绝对值归一化。
- 移动端：`.wrap` 最大宽 980px，卡片单列；表格外层 `overflow-x:auto`。

---

## 7. 导出层：`export_data.py`

执行顺序与要点：

1. 读 `flow_history.json`、`daily_flow_raw.json`、`etf_daily.json`、`etf_history.json`、`mainline_watch.json`、`sentiment.json`、`ths_sentiment.json`、`board_strength.json`、`breadth.json`、`sub_flow.json`。
2. 计算 `dates`（所有板块日期并集排序），`today = dates[-1]`。
3. 同日校验（情绪/题材/强度/宽度），不一致置空。
4. 市场序列：近 30 日一级行业合计。
5. 今日榜：二级板块 TOP12/BOTTOM12，拼 `pct/rate/cap`（来自 `daily_flow_raw.meta`）。
6. 12 日累计榜。
7. `history`：近 10 日逐日明细 + 5/10 日累计（去重）。
8. `mainline`：题材门槛、子题材合并、板块映射、10 日序列、代表股、证据/升级/失效条件。
9. `flowCandidates`：旧口径行业组。
10. ETF：今日列表 + `cum5` + 量比；`etfSeries` 20 日矩阵；沪深300 合计。
11. 轮动、个股 TOP10、regime。
12. 写出 `data.js`（`window.DATA = ...;`，`ensure_ascii=False, indent=1`）与 `data.json`。
13. 打印 `date / market points / mainline / etf / bytes` 供日志核对。

重建时最容易漏的三件事：**单位换算（元→亿）**、**一级行业合计口径**、**同日校验**。

---

## 8. 发布流程：`update_site.ps1`

```powershell
$WS   = "...\workspace-stockexpert"
$SITE = "...\project\fundflow"
$env:PYTHONIOENCODING = "utf-8"

node scripts\collect_node2.js          # 板块资金流 + ETF 行情
# 校验 daily_flow_raw.flowCount >= 400，否则 exit 2（不发布）
node scripts\collect_sentiment.js      # 情绪
python scripts\collect_ths.py          # 同花顺题材/玄学/跌停板块
python scripts\build_board_strength.py # 强度/龙头/梯队
python scripts\collect_breadth.py      # 全市涨跌家数
node scripts\collect_etf_share.js      # ETF 份额快照
python scripts\collect_etf_share_hist.py <今天-12天> <今天>
python scripts\build_etf_subflow.py    # 净申购
python build_fishpond.py               # 养鱼池
python build_ladder.py                 # 连板梯队矩阵（近 23 个交易日）
python export_data.py                  # data.js / data.json
git add -A
git commit -m "data: <日期> fund flow update"
git push origin main
git push -f origin main:gh-pages
```

- 日志逐行写 `update.log`（`[时间] 步骤: 输出`）。
- 任一采集失败不阻断后续（`$ErrorActionPreference = "Continue"`），但 `flowCount` 校验会阻断发布。
- `gh-pages` 用强制推送保持与 `main` 完全一致，避免历史分叉。
- GitHub Pages 静态资源有约 10 分钟 CDN 缓存；刚推送后刷新可能还是旧 `data.js`，加 `?v=时间戳` 可绕过。

首次建站需要：仓库 Settings → Pages → Source 选 `gh-pages` 分支根目录；根目录放 `.nojekyll`。

---

## 9. 定时任务

| 时间（Asia/Shanghai） | Job | 作用 |
|---|---|---|
| 工作日 15:35 | `6343b376-9c84-425f-8311-58d081a613dc`「每日资金流向复盘」 | 采集资金流，写 `data/report.md`（只产报告） |
| 工作日 15:45 | `5bc2fc9b-56b6-4b09-ab17-765a110f5801`「A股每日收盘复盘」 | 跑 `daily_review/daily_review.py`，写 `reports/report_YYYYMMDD.md`（只产报告） |
| 工作日 16:00 | `e3c7711d-4c9b-4e89-8dae-cc7dcd28e777`「资金流看板每日更新+推送」 | 跑 `update_site.ps1` → 发布 → 读 `data.json` 推 200 字简报 |

16:00 job 配置要点：

```json
{
  "schedule": {"kind":"cron","expr":"0 16 * * 1-5","tz":"Asia/Shanghai"},
  "sessionTarget": "current",
  "payload": {"kind":"agentTurn","timeoutSeconds":1800,"message":"...运行 update_site.ps1，失败报错不编数据，成功读 data.json 出简报..."},
  "delivery": {"mode":"announce"}
}
```

**历史教训**：早期的 15:35/15:45 两个 job 只「采集 + 写报告」，从不执行 `export_data.py`，也从不 git push，所以站点数据长期停在 11-25。重建时务必把「发布」纳入同一个 job，或单独设一个发布 job。

### 9.1 本地 Windows 计划任务（`fundflow-dashboard-update`）

- 触发器：工作日（周一~周五）16:00，`StartWhenAvailable` 开启（错过开机可补跑），电池不限。
- 动作：系统 `C:\WINDOWS\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -ExecutionPolicy Bypass -File update_site.ps1`，工作目录为站点根目录。
- **关键坑（2026-12-23 修复）**：pwsh/node/python 只在飞书沙箱 `sandbox_runtime\bases\<hash>\` 下，不在系统 PATH；计划任务是沙箱外会话，裸调 `pwsh.exe` 会报 `0x80070002（文件找不到）`、脚本根本不启动。`update_site.ps1` 启动时自动探测最新 base，把其 `node/python/pwsh` 目录加进 `$env:PATH`；git 一律用 `git -C $SITE` 显式指定仓库目录，不依赖当前工作目录。
- 交易日取最新 `zt_ths_YYYYMMDD.json` 的日期（节假日不会造新文件），传给 `build_pool_local.js` / `build_sentiment_local.js`，不再用脚本里写死的默认日期。
- 无人值守拿不到 Wind/妙想连接器：宽基快照由 `scripts/emit_em_index.py` 走东财延时行情兜底（`push2delay`，4 个宽基/大小盘指数）；跌停家数取 `ths_sentiment.emDtCount`（东财 DTPool 口径，不含 ST/北交所/20cm，会偏少，阈值 ≥40 不受影响）。
- **限制**：任务以 Interactive 登录态运行，电脑关机或未登录不会执行；沙箱 base 哈希若随运行时版本更换，脚本按最新目录自动适配，但若整目录被清理需重跑探测。脱离电脑的云端定时（GitHub Actions）尚未落地，属后续待办。

---

## 10. 已知坑与排障

1. **东财域名不稳定**：本机长期屏蔽/重置 `push2.eastmoney.com`、`push2delay`、`push2his`，但可用性会波动；`collect_node2.js` 已做多 host 轮询 + 缓存兜底。若 `flowCount` 长期 < 400，优先查这三个域名的连通性。
2. **盘中重跑串日**：板块日 K 资金流在盘中仍是上一交易日，情绪/题材却是当日实时。导出层的同日校验会把不一致的块置空，页面表现为「今天只有资金流，没有情绪/题材」，属预期行为；收盘后重跑即恢复。
3. **Pages 缓存**：推送成功 ≠ 线上立即生效，约 10 分钟；验证时加 `?v=` 参数，并检查 `data.js` 里的 `generatedAt`。
4. **ETF 份额 T+1**：当日份额要次日早上才确认，16:00 跑出来的「今日净申购」可能是前一日口径；`sub_flow.json` 的 `note` 已注明。
5. **同花顺 token 过期**：`collect_ths.py` 报鉴权失败时，先跑 `_ths_token.py` 刷新 `ths_token.json`。
6. **板块名截断**：东财涨停池的 `hybk` 是截断名（如「汽车零部」），导出层 `board_to_flow()` 用前缀匹配映射回完整板块名。
7. **分级板块重复**：`白酒Ⅱ/Ⅲ`、`证券Ⅱ/Ⅲ` 等必须去后缀，否则榜单被同源板块刷屏。
8. **GBK/编码**：Windows 下跑 Python 前设 `PYTHONIOENCODING=utf-8`；写文件统一 `utf-8`、`ensure_ascii=False`。
9. **`file://` 跨域**：`data.js`/`fishpond.js` 用 `window.DATA`/`window.FISH` 赋值而不是 `fetch`，保证本地双击也能看。
10. **删除/覆盖原始库**：`flow_history.json` 是唯一历史资产（约 1.2 MB），任何脚本都只应 merge，不应重建。重建项目时先把它整份复制过去。

---

## 11. 在新项目重做一版的步骤

### 阶段一：骨架（半天）

1. 建目录 `fundflow/`，放 `index.html`、`assets/site.css`、`assets/base.js`、`.nojekyll`。
2. 写 `base.js` 的 `mount/nav/fmt/rows/barLine`，先用假数据把首页跑通。
3. 定 CSS 变量（深色 + `[data-theme="light"]`），把主题按钮接上 localStorage。
4. 建 GitHub 仓库，开 Pages（`gh-pages` 分支），确认能访问。

### 阶段二：数据管线（1-2 天）

5. 复制 `flow_history.json`；写 `collect_node2.js`（多 host + 缓存兜底 + `flowCount` 校验）。
6. 写 `collect_sentiment.js`、`collect_ths.py`、`build_board_strength.py`、`collect_breadth.py`。
7. 写 `export_data.py`，先只导出 `date/market/today/cum`，页面能显示今日与 30 日趋势。
8. 加 `history` 与 `huisu.html`，验证近 10 日累计与逐日明细。
9. 加情绪/题材/强度/宽度，完成 `duanxian.html`。
10. 加 ETF（`collect_etf_share*.js/py`、`build_etf_subflow.py`）与 `guojia.html`。
11. 加 `build_fishpond.py` 与 `fishpond.html`。
12. 加 `qushi.html`（主线 + 旧口径候选 + 退潮）。

### 阶段三：自动化（半天）

13. 写 `update_site.ps1`，本地手动跑通一次，检查 `update.log` 每步都有输出。
14. 建 16:00 定时任务（agentTurn，`timeoutSeconds: 1800`，`delivery: announce`），首次用 `run` 强制触发验证。
15. 验证：线上 `data.js` 的 `generatedAt` 是当天、`date` 是最近交易日、`history.days` 长度 10、`cum5.up` 无 Ⅱ/Ⅲ 重复。

### 验收清单

- 首页 4 个 KPI 与 `data.json` 对得上；30 日柱状无断点。
- `huisu.html` 近 10 日累计与逐日求和一致；chip 切换 5/10 日正常。
- 情绪徽章只在 `sentiment.date == date` 时出现。
- 题材页的龙头不属于多个题材（通用票已排除）。
- 浅色/深色切换后刷新仍保持；表格、热力图、SVG 坐标轴都可读。
- 手机上 375px 宽无横向溢出。
- 定时任务连续 2 个交易日成功，`update.log` 有 `=== done ===`。

---

## 12. 维护备忘

- 新增页面：在 `base.js` 的 `PAGES` 数组加一行，`mount({page,title})` 时 `page` 与文件名一致即可高亮导航。
- 新增板块口径：改 `export_data.py` 的 `BLACK` / `THEME_BOARDS`，不要改前端。
- 新增 ETF：改 `data/etf_watch.json` 的 `items`（`secid` 形如 `1.510300`），历史会自动从下次采集开始累积。
- 扩展沪深300 家族：改 `export_data.py` 的 `HS300_CODES`。
- 改累计窗口：`history.cum5/cum10` 与页面 chip 同步改；`cum`（12 日）是趋势页在用，别混。
- 数据回补：直接把缺失日期的板块资金写入 `flow_history.json`（元），再跑 `export_data.py`，前端无需改。

---

*本文档由项目现状反向整理，字段与脚本行为以 2026-12-11 版本为准。*

## 13. 2026-12-11 改版记录（v2 口径）

- **题材/主线**：新增 `theme_logic.py`。题材成员取当日涨停池；成员 Jaccard ≥ 0.5（或小集合被覆盖 ≥ 0.72）合并为一条主线，涨停数去重；`REGION_KW` 命中的地域/政策概念（西部大开发、一带一路等）单独归入 `regionThemes`，不占主线名额。行业画像、纯度、资金印证只用组头自身成员。
- **评分**：题材分 = 62% 情绪强度 + 18% 行业族纯度 + 20% 资金印证；情绪 68 分（六因子：涨停/连板/最高板/封板质量/跌停/上涨占比），阶段阈值 84/70/55/40，炸板率 ≥45% 或跌停 ≥18 家直接判「退潮」。
- **板块**：`_dedup` 去 Ⅲ/Ⅳ 分级与同源包含名（玻璃玻纤/玻纤制造、IT服务Ⅱ/Ⅲ 等），12 日累计同样去重。
- **养鱼池**：热度 = 60% 成交额分位 + 40% 涨跌幅方向分位（旧版用绝对值，下跌板块会被放量顶到第一）。
- **前端**：`assets/site.css` + `assets/base.js` 全量重写（深/浅双主题、吸顶胶囊导航、题材卡、手写 SVG 柱线图与半圆仪表），6 个 HTML 全部重写。
- **可复现**：题材的行业聚合改为确定性排序（tie 按名称），同一份原始数据多次导出结果一致。
- **本次发布**：`0d8e86b`，已同步 main 与 gh-pages。

## 14. 2026-12-12～15 底部启动甄别系统 + 移动端排版

**新增数据底座（此前没有板块日线）**
- `scripts/fetch_board_kline.js`（在 `workspace-stockexpert`）：东财 `push2his` 板块日线，`secid=90.<BKcode>`，`klt=101`，`lmt=700`，落盘 `data/board_kline.json`，当前 493/496 个板块（棉纺、配电设备、黄金 三个 code 长期 `fetch failed`，放弃）。支持断点续跑与 `--refresh`（每板块取 40 根按日期合并）。
- 限流坑：并发 3 + 每板块 `sleep(120ms)` + 5 次退避；`push2/push2delay` 的 kline 返回空；`Invoke-WebRequest` / `curl.exe` 打 `push2*` 必 SSL 失败，**只能用 node fetch**（带 UA + `Referer: https://data.eastmoney.com/`）。

**甄别系统 `build_bottom.py`**（输入 `board_kline.json` + `flow_history.json`，输出 `bottom_watch.json/.js`）
- 硬门槛（任一不满足直接淘汰）：250 根以上日线；20 日均成交 ≥ 15 亿；距 250 日高回撤 ≥ 25%；250 日价格分位 ≤ 35%；60 日分位 ≤ 45%；距 250 日低点抬升 2%–20%（**温和**，不是反弹一大截）。
- 否决：20 日已涨 > 35%；近 3 日单日跌 > 6%；MA60 下行且价在其下（中期仍在跌）；250 日分位 > 45%。
- 评分 100：位置 40 + 结构 25 + 抬升质量 25 + 资金 15。抬升质量看 10 日涨幅、收阳天数、单日最大涨幅、斜率拟合 R²、量比。
- 触发：**通过全部门槛 + 当日收盘 ≥ 前 20 个交易日最高价（右侧确认）+ 评分 ≥ 75**。只因"低位+温和抬升"不够，必须有一根突破。
- 观察池 ≥65；提示 55–65。止损 = 近 20 日最低 × 0.97（最宽 -8%）；目标 = 250 日区间 38.2% 修复位；**盈亏比 < 1.5 不算买点**（防"止损太远、目标太近"的伪买点）。
- 盘中保护：15:05 之前跑脚本会丢弃未收完的当日 K 线，避免用半根日线出信号。
- 回测（逐日重算 300 交易日、base 名 20 日去重）：5 日 胜 30% 均 -0.64%；10 日 胜 40% 均 -0.20%；20 日 胜 60% 均 +2.04%、跑赢全板块基准 80%。**结论只支持 3–4 周波段，不支持短线**，页面已如实写明。
- 单位坑：`evaluate()` 返回的 `dd/p250/lift/r10` 是百分数、`amt20` 是亿元，cfg 用小数/元，混用会得到"0 触发"的假象；`min_day3` 是百分数，比较时要 `*100`。

**前端**
- `dibu.html`：信号条 → 买入信号卡（评分 + 30 日 spark + 10 日涨幅/收阳/5 日主力/斜率 R² + 买点止损目标盈亏比 + 逐条理由）→ 观察池四列 → 回测卡 + 最近触发样本 → 甄别口径卡。
- `index.html` 顶部 `botAlert` 只在有买点时出现；"继续看"改为六个子页。
- 移动端（≤460px）：导航改 **4 列 2 行**（7 个标签不再排 3 行）；`.bchart` 纵向堆叠；`.sigbar` 文案拆成 nowrap 片段避免词中折行。

**验收方法（关键）**：无头 Chrome `--window-size` 有 **500px 最小视口**，直接截 390 图会被裁切而误判布局。正确做法：起本地 `http.server`，用 `computer_use_tool(plane="bu")` + `bu.cdp("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=2, mobile=True)`（**必须关键字传参**），再 `bu.js` 读 `innerWidth/scrollWidth` 与 `getComputedStyle`。
- 改 CSS 后必须 `bu.cdp("Network.setCacheDisabled", cacheDisabled=True)`，否则读到的是旧样式（会误以为改动没生效）。

**管线**：`update_site.ps1` 里 `fetch_board_kline.js --refresh`（每日增量 40 根）→ `build_bottom.py` 已接入，随 16:00 定时任务一起跑。


## 15. 2026-12-20 题材引擎 v3（不再用个股标签）

**为什么要推倒旧口径**
- 旧 `theme_logic.py` 靠"同花顺给个股打的概念标签"：一只票挂 5–7 个概念，题材榜前排被同一批票刷满。
- 候选池只有 `ths_sentiment.json` 的 12 个当日热门概念，池子外的题材（量子这类）**永远进不了榜**。
- 更致命的是数据陈旧：`flow_history.json` / `ths_sentiment.json` 全停在 **2026-12-14**，16:00 定时任务也已消失，页面实际在用一周前的快照评"今天"的题材。

**数据源勘探结论**
- 东财 `push2his` / `push2`（kline + clist）**被 IP 级限流封锁**：node fetch / `push2delay` / 各 CDN 前缀 / 改 UA / `Connection: close` 全部 `fetch failed`；`Invoke-WebRequest`、`curl.exe` 打 push2* 必 SSL 失败（只能用 node fetch）。**恢复时间未知**。
- 东财 `fflow/daykline`（`push2his` / `push2delay`）2026-12-21 复测也已 `fetch failed`，板块资金历史日线同样取不到；仅公告主机 `np-anotice-stock` 与妙想后台代理可用。
- **淘股吧不可行**：`taoguba.com.cn` / `tgb.cn` 首页 200 但正文全靠 JS 渲染，`/api/*`、`/feeds/*` 全 404。不做登录态逆向，放弃。
- 韭研公社 `jystock-app/api/v1/article/list` 返回 `errCode 9 服务繁忙`；雪球热股 400。均放弃。
- **同花顺是主数据源（全部可用）**：概念清单+当日行情（`q.10jqka.com.cn/gn/index/...`，294 个概念，gb18030）、概念指数历史（`d.10jqka.com.cn/v6/line/48_<88xxxx>/01/last.js`，中位数 476 根）、涨停池（`data.10jqka.com.cn/dataapi/limit_up/limit_up_pool?...&date=YYYYMMDD`，按日期可回补，含 `high_days` 与 **`reason_type`＝涨停原因原文**）、概念人气榜（`dq.10jqka.com.cn/fuyao/hot_list_data/out/hot_list/v1/plate?type=concept`）。

**新数据**
- `scripts/fetch_ths_concepts.js`（ws）：294 个概念的 `code/name/cid/pct/netflow/upN` + 476 根日线，落 `data/ths_concepts.json`（7.3MB）；人气榜落 `data/ths_hot_plate.json`。
- `scripts/fetch_ths_zt.js`（ws）：`node scripts\fetch_ths_zt.js [YYYYMMDD] [days]`，落 `data/zt_ths_YYYYMMDD.json`（明细，含 lbc/炸板标记）与 `data/zt_reason_YYYYMMDD.json`（词频）。已回补 20261209–20261218。

**引擎 `build_themes3.py`**（站点目录，输出 `themes3.json` / `themes3.js` → `window.THEMES3`）
- 双证据源：① 文本层＝当日涨停股 `reason_type` 原文按 `+`/`，` 切词，统计"几家涨停提到它"（不用个股标签、不预设题材池）；② 指数层＝同花顺概念指数给出板块涨幅、放量倍数、资金净流入占成交比、250 日位置、5/20 日涨幅。
- 归族：`FAMILY` 关键词表把同义说法并成题材族（海南自贸港/海南自贸区/免税店 → 海南自贸），**族内涨停按个股去重相加**；`JUNK` 正则丢弃纯公司事件（出售/转让/计提/中标…）；`BLACK` 丢弃指数成分与交易机制类概念；`ALIAS` 做说法→板块名映射。
- 评分 100 ＝ 涨停家数 32（min(n/10,1)）+ 高度 10 + 板块涨幅 15 + 放量 15 + 资金 13 + 人气榜 15；**位置不进总分，只判阶段**（底部启动 / 主升发酵 / 发酵中 / 高位滞涨 / 跟随），避免"越涨越靠前"。
- 另出 `series`（近 8 日 涨停/连板/最高板/炸板率，可复现）、`ladder`（按真实 `high_days` 解析的连板梯队）、`words`（词频 TOP30）。

**前端**
- `duanxian.html` 整页重做：赚钱效应（4 KPI + 8 日柱 + 一句判断）→ 今日题材榜（每条含 涨停家数/最高板/板块涨幅/放量/资金/位置 + 理由 + 说法 chips + 代表股）→ 新题材雷达（底部启动，且不重复榜首）→ 高位滞涨警示 → 连板梯队 → 涨停原因词频 → 口径卡。
- `index.html`：KPI「题材第一」与「今日题材榜」改读 `THEMES3`；页头加数据版本 chip（题材 12-18 / 行业资金 12-14）。
- `assets/base.js`：`mount()` 新增 `minimal`（不自动挂旧情绪 badge）与 `dateText`（整行日期可覆盖）。

**管线改造**：`update_site.ps1` 拆成两条互不阻塞的链 —— A 同花顺链（涨停池/概念/题材，必跑）；B 东财链（行业资金/情绪/涨跌家数/板块日线，`flowCount<400` 时只告警不中断）。**这是 12-14 之后站点停更的直接原因（旧脚本在 B 失败时 `exit 1/2`，连 A 和发布一起跳过）**。已重建计划任务 `fundflow-dashboard-update`（周一至周五 16:00）。

**遗留（未在本次解决）**：板块资金历史 12-15..18 空窗（见第 18 节）；294 个概念未覆盖「人形机器人」「人工智能」等新概念（目前靠人气榜 20 条 + 涨停原因词兜住，代表板块会退化为「减速器」这类近邻板块）。

**手机验收（本轮改法）**：`bu` 通道不可用时改用 **纯 CDP** —— `chrome --headless=new --remote-debugging-port=9333 --user-data-dir=_chromeprof`，Node 22 原生 `WebSocket` 直连 `/json/list`，发 `Emulation.setDeviceMetricsOverride{width:390,height:844,deviceScaleFactor:2,mobile:true}` + `Network.setCacheDisabled` + `Page.captureScreenshot{captureBeyondViewport:true}`，脚本 `_shot.js`（已 gitignore）。同时用 `Runtime.evaluate` 扫 `right > clientWidth` 找溢出元素。

## 16. 2026-12-21 题材引擎 v3.1（独立复检后修正）

**复检**：子 Agent 另起一套独立口径（分位法、自建分组、不加兜底分）重算 12-18 盘面，与引擎逐位对账，报告落 `THEME_AUDIT.md`。前 8 名有 5 条名次完全重合，骨架可信；分歧集中在「无指数兜底分」「拼盘归族」「板块池覆盖」「持续性未进分」四处。

**P0 修正（已落地 `build_themes3.py`）**
- **兜底分归零**：匹配不到概念指数时，板块涨幅/放量/资金三项记 0，不再白送 5/5/5 中位兜底；条目打 `noBoard` 标记，页面显示「无指数」chip。
- **板块池补齐**：`fetch_ths_concepts.js` 补录分支加重试并落日志；人气榜缺失的 11 个概念（人形机器人/机器人概念/人工智能/AI应用/商业航天/芯片概念/核电/CPO/创新药/存储芯片/高股息精选/军工）已入池，池子 294 → **305**，末根统一到 2026-12-21。
- **国企改革降为背景属性**：族内只收中央口径（央企/中字头/国企改革）；`xx国资`、国资云、无偿划转等治理词不进题材榜；删错配 ALIAS（`国企改革→上海国企改革`、`国资→国资云`）。
- **新增「安全/信创」族**：网络安全/数据安全/数据要素/数据确权/数字身份/密码/鸿蒙/信创/AI安全；昇腾/鲲鹏/盘古/欧拉/阿里云归算力；核电归电力；可控核聚变只留核聚变。
- **族名回退匹配板块**：子词都匹配不到时，用族名再 `pick_board` 一次（修 AI应用→多模态AI 这类失效）。
- **名字梗/事件词入黑名单**：`“羊”字辈`、国资后缀、增持/回购/划转等不参与排名；词频卡同步过滤。
- **持续性进分**：`prevN`（前一交易日同族家数）从文案备注改为显式权重项。

**评分权重调整**：涨停家数 28 + 高度 9 + 板块涨幅 13 + 放量 13 + 资金 11 + 人气 13 + 持续性 13 ＝ 100。

**口径修正**：涨停池 `change_tag=LIMIT_BACK` 是「回封」不是炸板，KPI 由「炸板率 %」改为「回封 只」；梯队 chip 同步改「回 N」。

**12-21 当期结果**：涨停 86 / 连板 12 / 最高 6 板；主线 8 条 —— 人形机器人 71.0（21 家）、安全/信创 70.8（22 家）、AI应用 69.5（18 家，最高 6 板）、算力/AIDC 60.7（16 家）、量子科技 57.7（7 家）、医药 51.0（10 家）、半导体 31.8（3 家）、商业航天 30.9（2 家）。国企改革、羊字辈均未进主榜。

**遗留（未解决）**
- 行业资金流/情绪/涨跌家数仍停 2026-12-14；东财 clist 仍被封，待换稳定源（通达信官方连接器未授权；Wind Alice / 东财妙想 已授权待实测板块层能力）。
- 题材层 P1 待办：半导体族清洗 LED 封装/IT 集采/洁净室工程；核电与核聚变家数口径；整词优先于子串（AI眼镜/免税店/存储芯片）；tag 口径与 reason 口径双列；高股息/红利单列防御组。
- 方法论待接入：扩散指标（220 日流通市值加权上涨占比）+ RRG 四象限替代单一位置分；产业链环节分布；证据版本化（源/日期/降级状态随条目带出）。




## 17. 2026-12-21 个股风险警示（公告口径）

**起因**：百傲化学（603360）2 连板当天白天涨停，晚间公告收到大连证监局《行政处罚事先告知书》（2024 年报虚假记载），12-22 停牌一天、12-23 起戴帽「ST百傲」；未看到晚间公告的买入者次日承压。看板此前没有任何风险标识。

**数据源**：东财公告接口 `np-anotice-stock.eastmoney.com/api/security/ann`（与被限流的 push2 不同主机，已验证 200）。按当日涨停池逐只拉公告标题，按类别分窗回看；不依赖同花顺涨停池字段（该接口无任何风险/ST/立案/减持字段）。截止日锚定涨停池日期（非墙上时钟），晚间补扫与次日回补口径一致。

**分类规则**（标题命中，正向词除外）
- `high` 高危（回看 60 天）：退市风险（终止上市/面值退市/低于面值）、ST/风险警示、停牌、处罚/立案（行政处罚/事先告知书/立案/调查/监管措施/警示函/监管函/通报批评/纪律处分/罚款/信披违法）。
- `mid` 注意（回看 30 天）：减持/冻结（减持/冻结/司法拍卖/强制卖出/平仓/被动减持）、限售解禁、股权变动（权益变动/实控人/控制权变更）、诉讼/仲裁、监管问询、业绩风险（首亏/续亏/预亏/预减/亏损/商誉减值/业绩下滑/非标/减值准备/会计差错）。
- `low` 关注（回看 4 天）：风险提示/澄清/传闻核查。
- **不计入**：例行「股票交易异常波动」；增持/回购/摘帽/解除质押/未实施减持/减持届满/中标；纯股份质押（常规融资）；高管个人/非公司事项处罚；定增/发行审核问询；激励计划解禁；已执行/实施完毕事项；胜诉/和解。

**双源校验**（2026-12-21，详见 `RISK_CROSSCHECK.md`）：Wind `get_stock_events` 结构化事件抽检 8 只样本。双源一致：百傲化学、三星新材（公司立案 11-03）；原漏报已补：协鑫集成（12-15 公司及实控人立案，4 天窗切掉 → 高危类放长到 60 天）、宁科生物（12-18 解禁 5.26 亿股 → 补解禁规则）；原误判已修：亚信集团（财务总监个人非公司事项处罚，降 low）；真阴性：泛微网络（减持未实施，Wind 无事件）；Wind 覆盖缺口：广田集团（Wind 无记录，标题源独立成立）。

**产物**：`scripts/fetch_risk.js`（WS 目录）→ `data/risk_<YYYYMMDD>.json`（items: code/name/level/note/tags[{tag,title,date,count}]）；引擎 `build_themes3.py` 读入，挂到题材个股 `risk`、连板梯队 `risk`，顶层 `res.risk` 输出。管线 `update_site.ps1` A 链在 `fetch_ths_zt.js` 之后调用；晚间二次刷新用 `refresh_risk.ps1`（只重扫风险 + 重建页面 + 发布，不重采行情）。

**页面**：短线页头部「风险预警 N」badge + 独立「个股风险警示」卡片（高危红 / 注意黄 / 关注灰，列标签与最新公告标题、日期）；题材代表股与梯队个股带 ⚠ 与等级 chip，悬停看 note。首页风险入口条优先列高危个股，链 `duanxian.html#risk`。

**12-21 当期扫描**：86 只涨停中 19 只预警 —— 高危 4（百傲化学 ST/处罚立案/被动减持；三星新材 立案/诉讼；协鑫集成 立案；广田集团 面值退市风险）、注意 11（股权变动 3、诉讼仲裁 4、减持冻结 1、限售解禁 1、监管问询 1、…）、关注 4（交易风险提示）。

**边界与遗留**
- 公告标题归类只能捕捉标题显性信号；处罚细节、立案进展需点公告原文核对，卡片 note 已提示「出手前核对原文」。
- 16:00 例行管线抓不到 18:00 之后发的公告；盘后跑 `refresh_risk.ps1`（建议 20:30 后）二次刷新。
- Wind 事件只在 agent 运行时可取，进不了无人值守管线；当前交叉校验为人工抽检，下一版候选：收盘后由 agent 会话批量回补 Wind 事件，或接东财妙想公司事件结构化字段做第二源。
- 诉讼未取涉案金额/占净资产比例，子公司诉讼与公司重大诉讼目前同级；减持/解禁比例阈值待结构化字段接入后再分级。
- 历史日期的 risk 文件未回补；失败时引擎沿用上一份 risk 文件（不阻塞发布）。

## 18. 2026-12-21 B 链备用口径（脱离被封的东财直连）

**背景**：12-15 起东财 `push2/push2ex/push2delay/push2his` 在本机 IP 级全被封，`collect_sentiment.js`（涨停/跌停/炸板池 + 指数涨跌家数）与 `collect_node2.js`（clist 板块快照 + 资金）都取不到，页面日期停在 12-14。本轮把能换的源换掉，当日快照回到 12-21。

**可用备用源（已验证 200）**
- 涨跌家数：同花顺行业页 `q.10jqka.com.cn/thshy/`（`collect_breadth.py`，90 个行业 up/down/pct/领涨股，合计≈全市场；12-21 为 4714 涨 / 777 跌，与妙想全A口径一致）。
- 题材榜：同花顺 `dataapi/limit_up/block_top`，**免 hexin-v cookie 直连**；`collect_ths.py` 已改为 token 可选（旧 playwright 刷新路径删除，本机无 playwright）。
- 涨停/连板/高度/回封：复用 `zt_ths_20261221.json`；`build_pool_local.js` 转成旧主题逻辑需要的 `zt_pool_<date>.json` 数组（hybk 行业归属缺失，置空降级）。
- 情绪卡：`build_sentiment_local.js` 本地重建 `sentiment.json`——涨停/连板/高度取同花顺池，涨跌家数读 `breadth.json`，跌停家数命令行传入（妙想全A口径 19 家）；**炸板池无备用源，zbCount/zbr 置 null，封板质量按中性半档计，不臆造**。
- 当日板块资金榜：妙想 `mx_stocks_screener` 后台代理可取行业主力净额/涨跌幅/成交额；`patch_flow_today.js` 把命中本地池名的板块并入 `flow_history.json` 当日列与 raw meta（未命中的概念/地区名跳过）。**此步依赖连接器会话，不进无人值守管线**。

**管线改动**：`update_site.ps1` B 链顺序改为 breadth → collect_ths → build_pool_local → build_sentiment_local；`collect_node2.js` 仍跑但 `flowCount<400` 只告警不阻塞；旧 `collect_sentiment.js` 不再调用。

**仍缺（未解决）**
- 板块资金历史 12-15..12-18 空窗：fflow 日线主机也被封，`flow_history` 这几日无值，5/12 日累计与轮动重合度基于残缺序列。
- 跌停家数无人值守来源：例行 16:00 跑时 `dtCount` 默认 0；炸板率持续缺失。
- 旧 `theme_logic` 主线（`data.js.mainline`）仍吃 block_top 概念列表，口径粗于 themes3 引擎；行业归属 hybk 为空，板块印证减弱。duanxian/index 顶部题材以 `THEMES3` 为准。
- **底部启动信号滞后**：`board_kline.json` 日线来自东财 `push2his`（已被封），K 线停 2026-12-15，`bottom_watch` 信号停 2026-12-14。`dibu.html` 与首页入口在数据日期与当日不一致时显示「数据滞后」警示，**旧信号/买点/止损/目标暂勿据此下单**；待接入 Wind 指数日线或同花顺行业日线（493 个东财 BK 板块需先做名称→指数代码映射）后重算 `build_bottom.py`。
- **ETF / 国家队资金滞后**：ETF 份额与二级市场主力净额源同样不可用，`etfSeries` 停 2026-12-14。
- 下一版候选：Wind `search_stocks` / 板块指数口径补行业资金与涨跌停；妙想综合工具取市场级涨跌停/炸板统计进无人值守链路。

**已恢复（本轮）**
- 养鱼池：新浪行业 `vip.stock.finance.sina.com.cn` 可达，`build_fishpond.py` 当日重建 20 个板块池，已在例行管线内（`update_site.ps1` 第 64 行）。

## 19. 行业资金稳定源：Wind Alice 接入（P0，2026-12-21 实测）

**结论**：东财 clist 直连被封后，行业级资金改用 **Wind 申万一级行业指数**，妙想筛选器仅作代码清单与交叉核对；**暂不需要授权通达信**。

**已验证可用字段**（`get_index_price_indicators`，批量 8 只/次可返回）
- 快照：最新交易日、中文简称、涨跌幅、成交额、当日主力净流入额、上涨/下跌家数。
- 累计：近 5 / 10 / 20 日主力净流入额（含占比、天数，未取）。
- 历史：`get_index_kline` 可取申万行业指数日 K（开/收/高/低/成交额/量/换手），可支撑后续 RRG 四象限与底部启动重算。
- 代码：妙想 `mx_stocks_screener` 取 31 个申万一级 `801xxx.SWI`；Wind 内部转 `801xxx.SI`。纯中文名无法解析到板块指数，必须带代码。

**落地**
- 会话内拉数 → `scripts/emit_wind_sector.py` 落盘 `data/wind_sector.json`（31 项，单位元）。
- `export_data.py`：`wind_ok`（日期对齐当日）时，`level1` / `flowMain` / `today.top·bottom` 全部改用 Wind 行；旧东财 `flow` 仅在 Wind 缺失时兜底。payload 新增 `flowSource:{src,label,date,ok}`，前端据此切换表头与来源角标。
- 前端：`qushi.html` Wind 口径下列头为「今日/5日/10日」；`duanxian.html` 角标「行业资金 日期 · Wind 一级」，不再显示「待补」。

**口径与边界（务必保留）**
- Wind「主力净流入」与东财/妙想主力净额定义不同（大单阈值口径差异）：12-21 计算机 Wind +219.5 亿 vs 妙想 +104.7 亿；电力 Wind +1.0 亿 vs 妙想 -6.1 亿。**两套数不可混算、不可相减**；页面已标注「Wind 主力口径，与市场总口径不同源，不作加减」。
- 31 个申万一级当日合计 +823.5 亿（Wind 主力口径），而市场总口径 +211.3 亿（妙想全A）；`today.total` 仍用市场总口径，行业榜只作结构对比。
- Wind 只给累计窗口（5/10/20 日），**不给逐日资金序列**；12 日累计、轮动重合度仍基于残缺旧序列。
- 概念板块（人形机器人/AI 等）资金印证仍走旧 `flow`，与 Wind 一级行业不互通；`mainline` 的资金共振在概念侧仍偏弱。
- Wind MCP 仅 agent 运行时可调用，`emit_wind_sector.py` 是把会话结果结构化落盘，**不能进无人值守 PowerShell 管线**；例行跑批沿用上一份 `wind_sector.json`，下次会话刷新。
- 概念级资金流、ETF 份额/二级净额、底部启动日线仍未接（见第 18 节遗留）。

## 20. 题材引擎 v3.2 细化（P1，2026-12-21）

- **半导体族清洗**：族内排除 LED / 洁净室 / 集采 / 工程 / 装饰 / 装修 / 照明；正向量补 键合 / 混合键合 / 封装基板 / Chiplet；LED 封装、洁净室工程、IT 集采不再计入半导体。
- **整词优先匹配**：缩写/代码类关键词（AI、MR、EDA、CPO、BC、AIDC 等）按词边界整词匹配，避免子串误命中；中文仍按子串。抗量子/后量子密码从安全族剔出，归量子科技。
- **双口径并列**：`subs` = 涨停原因原文说法（solid chip），`tags` = 命中的概念指数/人气榜名称（dashed chip），前端分「说法 / 板块」两行展示，不再把个股标签当题材。
- **防御组单列**：高股息/红利（高股息、红利、股息、分红、央企红利、破净）标记 `defense=True`，不进成长主榜/雷达/退潮，单独 `defense` 列表渲染。
- 补族关键词：安全/信创（国产操作系统、麒麟软件、国产CPU、托管安全服务）、量子（抗量子、后量子、量子SIM）、算力（光器件、硅光、铌酸锂、智算云）、医药（原料药、体外诊断、细胞免疫、生物试剂、ADC、CDMO、mRNA）、低空（Robotaxi、无人驾驶）。

## 21. 方法论升级 v3.3（P3，2026-12-21）

- **RRG 四象限**：以全部概念指数等权平均为基准，算板块 RS 比值（相对基准 20 日中位）与近 5 日动量，分 领先（强且升）/ 改善（弱但回升）/ 滞后（弱且降）/ 走弱（强但转弱）；与 250 日位置并列展示，不再只看单一位置分。`Board.rrg(bench)`，条目 `rrg={q,rs,mom}`。
- **产业链环节分布**：`LINKS` 按族把原因说法归到环节（机器人：减速器传动/电机/感知交互/本体集成；半导体：设备/存储/材料衬底/封装键合/设计制造；算力：服务器算力/光模块光器件/液冷基础设施；AI：大模型Agent/内容营销/AI+行业；医药：创新药BD/CXO原料/生物制品），条目 `chain=[{link,n}]`，未匹配记「其他」。
- **扩散度（受限口径）**：概念成分股涨跌家数无稳定源，`spread` 以涨停覆盖家数 + 命中环节数近似，并在 note 标注口径，不冒充成分 breadth。
- **源 / 日期 / 降级状态**：每条目带 `dataDate`、`source`、`degraded[]`（无概念指数 / 板块资金缺失 / 指数序列偏短）；前端「降级」行黄色 chip 明示，缺什么标什么，不用中位兜底分掩盖。
- 仍未解决：成分股涨跌家数、概念级主力资金、板块资金历史序列（见第 18 节遗留）；RRG 基准为概念等权，非宽基指数，后续可换 Wind 行业指数校准。

## 22. 普跌 / 指数失真预警（收盘复盘版，2026-12-22）

**目标**：识别两类盘面恶化——① 真普跌（权重小票一起跌）；② 护盘失真（权重托住指数、多数股票在跌、大小盘剪刀差走扩）。只做**恶化确认 + 结构背离提示**，不预测拐点、不判断护盘主体与撤出时点。

**数据口径**
- 普跌轨道：情绪分 / 涨停 / 跌停 / 连板 / 炸板率（`sentiment`）、全A主力净额（`market[-1]`）、涨跌家数与下跌占比（`breadthStock`）。
- 失真轨道：Wind 宽基快照 `data/index_market.json`（上证50 `000016.SH`、沪深300 `000300.SH`、中证1000 `000852.SH`、创业板指 `399006.SZ`、万得全A `881001.WI` 广度），由会话内 `scripts/emit_wind_index.py` 落盘（Wind MCP 不能进无人值守管线，同第 19 节边界）。
- 快照日期与站点资金/情绪日期不一致时，指数背离判定标降级，不硬算。

**分级规则（阈值待样本积累后校准）**
- L1 结构偏弱：涨停 <40 家，或炸板率 ≥35%（单信号，不单独报警）。
- L2 普跌转弱：情绪分 <35，或跌停 ≥40 家，或下跌占比 ≥75%，或全A主力 < -300 亿。
- L3 恐慌：全A主力 < -500 亿；或跌停 ≥40 且跌停 ≥涨停 且连板 <8。
- 失真结构：上证50 ≥ -0.3% 且（中证1000 ≤ -1.0% 或创业板 ≤ -1.5%）且（50-创业板剪刀差 ≥2.0pp 或 300-1000 ≥1.0pp）。
- 失真确认（升 L3）：情绪分 <50，或跌停 ≥涨停，或全A主力 < -300 亿；未确认只按 L2 结构背离提示。
- 总级别 = 两轨道取高；`tracks` 分别标「普跌 / 失真」。

**落地**
- `export_data.py` `compute_alert()` 输出 `alert:{level,tracks,title,signals,degraded,phase,score,flow,breadth,indices,spread,date,src}`，写入 payload。
- 前端 `base.js` `alertBar()` 渲染分级横幅（L1 黄 / L2 黄底 / L3 红底），`index.html` 顶部、`duanxian.html` 赚钱效应卡上方各一处；L0 平稳不显示横幅。
- 回测：28 个交易日，退潮/冰点坏日 7/7 被 L2 及以上捕获、零漏报；误报集中在「资金先跑、情绪未退潮」的分歧日，故资金单信号不直接升 L3，需情绪确认。12-22 实况：全A 1081 涨 / 4402 跌（跌占 79%），上证50 -0.04%、创业板 -3.40%、50-创业板剪刀差 +3.36pp，命中 L2 普跌+失真。

**遗留**：涨跌家数广度历史此前未存，本版用涨跌停结构 + 剪刀差代理；Wind 全A广度从本轮起每日累计，样本扩大后再校准阈值。盘中轮询与主动推送受静态 Pages 限制，未做。


