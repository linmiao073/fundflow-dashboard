// _probe2.js — 查看指定单元格结构与样式
const { spawn } = require('child_process');
const path = require('path');
const CHROME = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const url = process.argv[2];
const OUT = path.resolve(__dirname), PORT = 9336;
const sleep = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  const child = spawn(CHROME, ['--headless=new', `--remote-debugging-port=${PORT}`, `--user-data-dir=${path.join(OUT, '_chromeprof2')}`,
    '--hide-scrollbars', '--no-first-run', '--disable-gpu', 'about:blank'], { stdio: 'ignore' });
  let list = null;
  for (let i = 0; i < 40; i++) { await sleep(250); try { list = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json(); } catch (e) { } if (list && list.length) break; }
  const ws = new WebSocket(list.find(t => t.type === 'page').webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
  let id = 0; const pend = new Map();
  ws.onmessage = e => { const m = JSON.parse(e.data); if (m.id && pend.has(m.id)) { pend.get(m.id)(m); pend.delete(m.id); } };
  const send = (method, params = {}) => new Promise(res => { const i = ++id; pend.set(i, res); ws.send(JSON.stringify({ id: i, method, params })); });
  await send('Runtime.enable'); await send('Page.enable');
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 1200, deviceScaleFactor: 1, mobile: true });
  await send('Page.navigate', { url }); await sleep(1500);
  const r = await send('Runtime.evaluate', { returnByValue: true, expression: `(()=>{
    const tr=document.querySelectorAll('.lad tbody tr')[0];
    return [...tr.children].map(td=>({cls:td.className,html:td.innerHTML.slice(0,60),bg:getComputedStyle(td).backgroundColor}));
  })()` });
  console.log(JSON.stringify(r.result.result.value, null, 1));
  ws.close(); child.kill();
})().catch(e => { console.error('FAIL', e.message); process.exit(1); });
