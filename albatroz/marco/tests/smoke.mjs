// Run with the server on :8768 over a scratch library (MARCO_HOME=/tmp/x python marco/server.py), then:
//   node marco/tests/smoke.mjs [screenshot-dir]
// Drives headless Chrome over the DevTools protocol (no dependencies) through the main Marco flows. It loads the
// JunctionX sets into that library and changes answers there, so never point it at a library you care about.
// Screenshots show the organisers' photos: keep them local, they are not for publishing.
import { spawn } from "node:child_process";
import { mkdtempSync, writeFileSync } from "node:fs";
const shots = process.argv[2];
const chrome = spawn("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  ["--headless=new", "--remote-debugging-port=9335", "--window-size=1440,920", "--use-angle=metal", `--user-data-dir=${mkdtempSync("/tmp/marco-smoke-")}`, "about:blank"], { stdio: "ignore" });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let targets = [];
for (let k = 0; k < 40 && !targets.length; k++) {
  await sleep(500);
  try { targets = (await (await fetch("http://127.0.0.1:9335/json")).json()).filter((t) => t.type === "page"); } catch { /* starting */ }
}
const ws = new WebSocket(targets[0].webSocketDebuggerUrl);
await new Promise((r) => (ws.onopen = r));
let id = 0; const pending = {};
const errors = [];
ws.onmessage = (m) => {
  const d = JSON.parse(m.data);
  if (d.id && pending[d.id]) pending[d.id](d);
  if (d.method === "Runtime.exceptionThrown") errors.push(d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text);
};
const send = (method, params = {}) => new Promise((r) => { pending[++id] = r; ws.send(JSON.stringify({ id, method, params })); });
const js = async (expr) => (await send("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true })).result.result?.value;
let failed = 0;
const check = (name, ok) => { console.log(`${ok ? "PASS" : "FAIL"} ${name}`); failed += !ok; };
const shot = async (name) => {
  if (!shots) return;
  const { result } = await send("Page.captureScreenshot", { format: "png", captureBeyondViewport: false });
  writeFileSync(`${shots}/${name}.png`, Buffer.from(result.data, "base64"));
};
const until = async (expr, ms = 20000) => { for (let t = 0; t < ms; t += 200) { if (await js(expr)) return true; await sleep(200); } return false; };
const base = "http://127.0.0.1:8768/";

await send("Page.enable");
await send("Runtime.enable");
await send("Page.navigate", { url: base });
await sleep(1500);
await js(`localStorage.clear(); localStorage.setItem("showKey", "true"); localStorage.setItem("filter", '"solve"')`);
await send("Page.navigate", { url: base });
await sleep(1500);
if (await js(`!document.getElementById("empty").hidden`)) {
  await shot("1-empty");
  await js(`document.getElementById("junctionx").click()`);
}
check("the JunctionX sets load into the library", await until(`document.querySelectorAll("#gallery .pano").length >= 20`, 60000));
check("totals show an answer-key score", await js(`/\\d/.test(document.querySelector("#totals .card:last-child .big").textContent)`));
await shot("2-library");
await js(`document.querySelector('#filter [data-f="known"]').click()`); await sleep(300);
check("the located filter shows the training panoramas", await js(`document.querySelectorAll("#gallery .pano").length >= 70`));
await js(`document.querySelector('#filter [data-f="solve"]').click()`); await sleep(300);

// a scoring-run panorama with text read on it
const target = await js(`fetch("/api/cases").then(r => r.json()).then(async cs => {
  for (const c of cs.filter(c => !c.known)) { const d = await (await fetch("/api/cases/" + c.id)).json(); if (d.texts.some(t => t.conf >= .5)) return c.id; }
  return cs.find(c => !c.known).id; })`);
await js(`Promise.all([fetch("/api/cases/${target}/pin", { method: "DELETE", headers: { "X-Marco": "1" } }),
  fetch("/api/cases/${target}", { method: "POST", headers: { "X-Marco": "1", "Content-Type": "application/json" }, body: '{"choice": null}' })]).then(() => true)`);
await js(`document.querySelector('.pano[data-id="${target}"]').click()`);
check("a panorama opens in the viewer", await until(`viewer.ready && !document.getElementById("solve").hidden`));
check("the side panel shows the expected score", await until(`/\\d/.test(document.querySelector(".scorecard .big")?.textContent || "")`));
check("the map shows candidates and the answer", await js(`document.querySelectorAll("#map .leaflet-interactive").length >= 2 && !!document.querySelector("#map .answer-icon")`));
const pixel = await js(`(() => { viewer.draw(); const gl = document.getElementById("gl").getContext("webgl2"); const p = new Uint8Array(4);
  gl.readPixels(gl.drawingBufferWidth >> 1, gl.drawingBufferHeight >> 1, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, p); return [...p]; })()`);
check("the panorama is drawn", pixel && pixel[3] === 255);
if (await js(`!!document.querySelector(".texts button")`)) {
  await js(`document.querySelector(".texts button").click()`); await sleep(300);
  check("clicking a text turns the view to it", await js(`viewer.fov === 30 && document.querySelectorAll("#markers .marker").length >= 1`));
}
await shot("3-solve");
await js(`document.querySelector(".cands .use").click()`);
check("a candidate can be chosen as the answer", await until(`document.querySelector(".scorecard")?.textContent.includes("your choice") || document.querySelector(".factor")?.textContent.includes("back to")`));
await js(`document.getElementById("undo").click()`);
check("and the choice undone", await until(`!document.getElementById("undo")`));
await js(`document.getElementById("pin-mode").click(); map.fire("click", { latlng: L.latLng(38.7223, -9.1393) }); true`);
check("a point placed on the map costs x0.5", await until(`document.querySelector(".factor")?.textContent.includes("×0.500")`));
await shot("4-pin");
await js(`document.getElementById("undo").click()`);
check("and can be removed", await until(`document.querySelector(".factor")?.textContent.includes("No human help")`));
const log = await js(`fetch("/api/cases/${target}/log.json").then(r => r.json())`);
check("the interaction log records the human actions", log.events.some((e) => e.kind === "text_location") && log.events.some((e) => e.kind === "choice"));
await js(`document.querySelector('[data-tab="twins"]').click()`);
check("look-alikes lists far-apart pairs", await until(`document.querySelectorAll("#twins-list .twin").length >= 5`));
await shot("5-twins");
await send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: "dark" }] });
await js(`document.querySelector('[data-tab="solve"]').click(); true`); await sleep(1200);
await shot("6-solve-dark");
check(`no script errors${errors.length ? ": " + errors[0] : ""}`, !errors.length);
chrome.kill();
process.exit(failed ? 1 : 0);
