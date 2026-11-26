// Records a scripted walkthrough of a local web app as an MP4: headless Chrome's screencast frames, timed, encoded
// by ffmpeg. A small "director" is injected into every page: a visible cursor that glides and clicks, captions,
// full-screen title cards, typing. No dependencies beyond Chrome, Node and an ffmpeg binary (env FFMPEG).
//
//   import { record } from "./recorder.mjs";
//   await record("out.mp4", async (d) => { await d.go("http://127.0.0.1:8768/"); await d.caption("Hello"); ... });
import { spawn, spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { join } from "node:path";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const W = 1600, H = 1000, DPR = 1.2;  // 1920 x 1200 video

const DIRECTOR = `(() => {
  if (window.__demo) return;
  const css = document.createElement("style");
  css.textContent = \`
    #__cur { position: fixed; z-index: 2147483647; left: 0; top: 0; width: 26px; height: 26px; pointer-events: none;
      transition: transform .75s cubic-bezier(.45,.05,.25,1); transform: translate(var(--x, 50vw), var(--y, 60vh)); filter: drop-shadow(0 2px 3px rgba(0,0,0,.45)); }
    #__cur svg { width: 26px; height: 26px; }
    .__ripple { position: fixed; z-index: 2147483646; width: 44px; height: 44px; margin: -22px 0 0 -22px; border-radius: 50%; pointer-events: none;
      border: 3px solid rgba(79,205,189,.95); animation: __rip .6s ease-out forwards; }
    @keyframes __rip { from { transform: scale(.3); opacity: 1; } to { transform: scale(1.6); opacity: 0; } }
    #__cap { position: fixed; z-index: 2147483645; left: 50%; bottom: 34px; transform: translate(-50%, 20px); opacity: 0; pointer-events: none;
      max-width: 1100px; padding: 14px 26px; border-radius: 14px; background: rgba(12,18,20,.86); color: #fff; backdrop-filter: blur(8px);
      font: 600 24px/1.35 system-ui, -apple-system, sans-serif; letter-spacing: -.01em; text-align: center; box-shadow: 0 10px 40px rgba(0,0,0,.35);
      transition: opacity .35s ease, transform .35s ease; }
    #__cap.on { opacity: 1; transform: translate(-50%, 0); }
    #__cap small { display: block; margin-top: 4px; font-weight: 500; font-size: 17px; color: #b9c7c9; }
    #__card { position: fixed; inset: 0; z-index: 2147483644; display: grid; place-items: center; opacity: 0; pointer-events: none;
      background: radial-gradient(1200px 700px at 50% 40%, var(--c1, #12302d), var(--c2, #070b0c)); transition: opacity .5s ease; }
    #__card.on { opacity: 1; }
    #__card .in { display: grid; justify-items: center; gap: 18px; text-align: center; color: #fff; font-family: system-ui, -apple-system, sans-serif;
      transform: translateY(14px); transition: transform .8s cubic-bezier(.2,.8,.2,1); }
    #__card.on .in { transform: none; }
    #__card img { width: 116px; height: 116px; border-radius: 26px; box-shadow: 0 16px 50px rgba(0,0,0,.5); }
    #__card h1 { margin: 0; font-size: 72px; font-weight: 750; letter-spacing: -.03em; }
    #__card p { margin: 0; max-width: 980px; font-size: 28px; line-height: 1.4; color: #c9d6d7; }
    #__card .stats { display: flex; gap: 22px; margin-top: 14px; }
    #__card .stats div { padding: 16px 22px; border-radius: 14px; background: rgba(255,255,255,.07); border: 1px solid rgba(255,255,255,.12); min-width: 220px; }
    #__card .stats b { display: block; font-size: 36px; font-weight: 750; color: var(--accent, #4fcdbd); }
    #__card .stats span { font-size: 16px; color: #b9c7c9; }
    #__card .fine { font-size: 15px; color: #8a9a9d; max-width: 1200px; }
    #__key { position: fixed; z-index: 2147483645; right: 34px; top: 84px; padding: 10px 18px; border-radius: 12px; background: rgba(12,18,20,.86); color: #fff;
      font: 700 26px system-ui, -apple-system, sans-serif; opacity: 0; transform: scale(.9); transition: all .25s ease; }
    #__key.on { opacity: 1; transform: none; }
    #__ghost { position: fixed; z-index: 2147483643; width: 260px; border-radius: 10px; overflow: hidden; box-shadow: 0 20px 60px rgba(0,0,0,.5);
      transition: transform 1.1s cubic-bezier(.45,.05,.25,1), opacity .3s; transform: translate(1700px, 700px) rotate(8deg); pointer-events: none; }
    #__ghost img { display: block; width: 100%; }
  \`;
  document.documentElement.appendChild(css);
  const el = (id, html = "") => { const e = document.createElement("div"); e.id = id; e.innerHTML = html; document.documentElement.appendChild(e); return e; };
  const cur = el("__cur", '<svg viewBox="0 0 24 24"><path d="M4 2l15 9-7 1.5L8.5 20z" fill="#fff" stroke="#111" stroke-width="1.4" stroke-linejoin="round"/></svg>');
  const cap = el("__cap"); const card = el("__card"); const key = el("__key");
  const tick = el("__tick"); tick.style.cssText = "position:fixed;left:0;top:0;width:2px;height:2px;z-index:2147483647;pointer-events:none";
  let x = innerWidth * 0.55, y = innerHeight * 0.62;
  const place = () => { cur.style.setProperty("--x", x + "px"); cur.style.setProperty("--y", y + "px"); };
  place();
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const target = (s) => typeof s === "string" ? document.querySelector(s) : s;
  window.__demo = {
    async move(s, dx = 0.5, dy = 0.5) {
      const e = target(s); if (!e) throw new Error("no element " + s);
      e.scrollIntoView({ block: "nearest", behavior: "smooth" }); await wait(150);
      const r = e.getBoundingClientRect(); x = r.left + r.width * dx; y = r.top + r.height * dy; place(); await wait(800);
    },
    async moveTo(px, py) { x = px; y = py; place(); await wait(800); },
    async click(s, dx, dy) {
      await this.move(s, dx, dy);
      const rp = document.createElement("div"); rp.className = "__ripple"; rp.style.left = x + "px"; rp.style.top = y + "px";
      document.documentElement.appendChild(rp); setTimeout(() => rp.remove(), 700);
      await wait(120); target(s).click(); await wait(250);
    },
    async type(s, text, cps = 22) {
      const e = target(s); e.focus();
      for (const ch of text) { e.value += ch; e.dispatchEvent(new Event("input", { bubbles: true })); await wait(1000 / cps); }
    },
    async caption(text, sub = "") { cap.classList.remove("on"); await wait(text ? 200 : 0); if (!text) return; cap.innerHTML = text + (sub ? "<small>" + sub + "</small>" : ""); cap.classList.add("on"); },
    async card(html, vars = {}) { card.innerHTML = '<div class="in">' + html + "</div>"; for (const [k, v] of Object.entries(vars)) card.style.setProperty("--" + k, v); card.classList.add("on"); await wait(600); },
    async uncard() { card.classList.remove("on"); await wait(600); },
    async key(text, ms = 1400) { key.textContent = text; key.classList.add("on"); await wait(ms); key.classList.remove("on"); },
    async ghost(src, toX, toY) {
      const g = document.createElement("div"); g.id = "__ghost"; g.innerHTML = '<img src="' + src + '">'; document.documentElement.appendChild(g);
      await wait(60); g.style.transform = "translate(" + toX + "px," + toY + "px) rotate(-2deg)"; x = toX + 130; y = toY + 80; place(); await wait(1150);
      g.style.opacity = "0"; setTimeout(() => g.remove(), 400);
    },
    hideCursor(on = true) { cur.style.opacity = on ? "0" : "1"; },
    tick() { tick.style.background = tick.style.background === "rgba(0, 0, 0, 0.01)" ? "rgba(0, 0, 0, 0.02)" : "rgba(0, 0, 0, 0.01)"; },
  };
})();`;

export async function record(out, script, { url = "about:blank", ffmpeg = process.env.FFMPEG, keepFrames = false, crf = 26, width = 1600 } = {}) {
  const dir = mkdtempSync("/tmp/rec-");
  const frames = join(dir, "frames");
  mkdirSync(frames);
  const port = await new Promise((r) => { const srv = createServer().listen(0, "127.0.0.1", () => { const p = srv.address().port; srv.close(() => r(p)); }); });
  const chrome = spawn("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ["--headless=new", `--remote-debugging-port=${port}`, `--window-size=${W},${H}`, "--use-angle=metal", "--hide-scrollbars",
     "--force-color-profile=srgb", `--user-data-dir=${dir}/chrome`, url], { stdio: "ignore", detached: true });
  const killChrome = () => { try { process.kill(-chrome.pid, "SIGKILL"); } catch { /* already gone */ } };
  process.once("exit", killChrome);
  let targets = [];
  for (let k = 0; k < 40 && !targets.length; k++) {
    await sleep(500);
    try { targets = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).filter((t) => t.type === "page"); } catch { /* starting */ }
  }
  const ws = new WebSocket(targets[0].webSocketDebuggerUrl);
  await new Promise((r) => (ws.onopen = r));
  let id = 0; const pending = {}; const errors = []; const shots = [];
  let paused = null, offset = 0;  // time cut out of the video (loading, waiting)
  const pendingShots = [];
  const send = (method, params = {}) => new Promise((r) => { pending[++id] = r; ws.send(JSON.stringify({ id, method, params })); });
  ws.onmessage = (m) => {
    const d = JSON.parse(m.data);
    if (d.id && pending[d.id]) { pending[d.id](d); delete pending[d.id]; }
    if (d.method === "Page.screencastFrame") {
      if (paused !== null) { send("Page.screencastFrameAck", { sessionId: d.params.sessionId }); return; }
      const n = shots.length;
      writeFileSync(join(frames, `${String(n).padStart(6, "0")}.jpg`), Buffer.from(d.params.data, "base64"));
      shots.push(performance.now() - offset);
      send("Page.screencastFrameAck", { sessionId: d.params.sessionId });
    }
    if (d.method === "Runtime.exceptionThrown") errors.push(d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text);
  };
  await send("Page.enable");
  await send("Runtime.enable");
  await send("Page.setDownloadBehavior", { behavior: "allow", downloadPath: join(dir, "downloads") });  // exports must not stall
  await send("Emulation.setDeviceMetricsOverride", { width: W, height: H, deviceScaleFactor: DPR, mobile: false });
  await send("Page.addScriptToEvaluateOnNewDocument", { source: `addEventListener("DOMContentLoaded", () => { ${DIRECTOR} });` });
  const js = async (expr) => {
    const r = await send("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true });
    if (r.result?.exceptionDetails) throw new Error(`${expr.slice(0, 80)}: ${r.result.exceptionDetails.exception?.description}`);
    return r.result?.result?.value;
  };
  const d = {
    js, sleep, send,
    async go(u, settle = 1500) { await send("Page.navigate", { url: u }); await sleep(settle); await js(DIRECTOR + "; true"); },
    until: async (expr, ms = 30000) => { for (let t = 0; t < ms; t += 150) { if (await js(expr)) return true; await sleep(150); } throw new Error("timed out: " + expr); },
    // director helpers, run in the page
    move: (s, dx = 0.5, dy = 0.5) => js(`__demo.move(${JSON.stringify(s)}, ${dx}, ${dy}).then(() => true)`),
    moveTo: (x, y) => js(`__demo.moveTo(${x}, ${y}).then(() => true)`),
    click: (s, dx = 0.5, dy = 0.5) => js(`__demo.click(${JSON.stringify(s)}, ${dx}, ${dy}).then(() => true)`),
    type: (s, text, cps) => js(`__demo.type(${JSON.stringify(s)}, ${JSON.stringify(text)}, ${cps || 22}).then(() => true)`),
    caption: (t, sub = "") => js(`__demo.caption(${JSON.stringify(t)}, ${JSON.stringify(sub)}).then(() => true)`),
    card: (html, vars = {}) => js(`__demo.card(${JSON.stringify(html)}, ${JSON.stringify(vars)}).then(() => true)`),
    uncard: () => js(`__demo.uncard().then(() => true)`),
    key: (t, ms) => js(`__demo.key(${JSON.stringify(t)}, ${ms || 1400}).then(() => true)`),
    ghost: (src, x, y) => js(`__demo.ghost(${JSON.stringify(src)}, ${x}, ${y}).then(() => true)`),
    hideCursor: (on = true) => js(`__demo.hideCursor(${on}); true`),
    cut() { if (paused === null) paused = performance.now(); },          // what follows is left out of the video...
    resume() {  // ...until here; a static page sends no new frame, so the screen as it is now is taken as one
      if (paused === null) return;
      offset += performance.now() - paused;
      paused = null;
      const n = shots.length;  // the slot is taken now, in order; the picture arrives a moment later
      shots.push(Math.max(performance.now() - offset, shots.at(-1) ?? 0));
      const file = join(frames, `${String(n).padStart(6, "0")}.jpg`);
      pendingShots.push(send("Page.captureScreenshot", { format: "jpeg", quality: 88 }).then((r) => {
        writeFileSync(file, Buffer.from(r.result?.data || "", "base64"));
      }));
    },
  };
  await send("Page.startScreencast", { format: "jpeg", quality: 88, maxWidth: W * DPR, maxHeight: H * DPR, everyNthFrame: 1 });
  const t0 = performance.now();
  try {
    await script(d);
  } finally {
    await sleep(400);
    d.resume();
    var tEnd = performance.now() - offset;  // a static page sends no frames: the last one lasts until here
    await Promise.all(pendingShots);
    await send("Page.stopScreencast");
    killChrome();
  }
  if (process.env.DEBUG_REC) {
    console.log(`first frame ${((shots[0] - t0) / 1000).toFixed(1)} s after start, last ${((shots.at(-1) - t0) / 1000).toFixed(1)} s`);
    shots.forEach((t, i) => { if (i && t - shots[i - 1] > 1500) console.log(`gap of ${((t - shots[i - 1]) / 1000).toFixed(1)} s before frame ${i} at ${((t - t0) / 1000).toFixed(1)} s`); });
  }
  // each frame lasts until the next one
  const list = shots.map((t, i) => `file '${join(frames, String(i).padStart(6, "0") + ".jpg")}'\nduration ${(((shots[i + 1] ?? tEnd) - t) / 1000).toFixed(4)}`);
  list.push(`file '${join(frames, String(shots.length - 1).padStart(6, "0") + ".jpg")}'`);
  writeFileSync(join(dir, "list.txt"), "ffconcat version 1.0\n" + list.join("\n") + "\n");
  const r = spawnSync(ffmpeg, ["-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", join(dir, "list.txt"),
    "-vf", `fps=30,scale=${width}:-2:flags=lanczos,format=yuv420p`, "-c:v", "libx264", "-preset", "slow", "-crf", String(crf),
    "-movflags", "+faststart", out], { stdio: "inherit" });
  if (!keepFrames) rmSync(dir, { recursive: true, force: true });
  console.log(`${out}: ${shots.length} frames over ${((tEnd - t0) / 1000).toFixed(1)} s${errors.length ? `; page errors: ${errors.join(" | ")}` : ""}`);
  if (r.status) throw new Error("ffmpeg failed");
}
