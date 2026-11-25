// Run with Banca on :8769 (python banca/server.py, after banca/day.py), then: node banca/tests/smoke.mjs [screenshot-dir]
// Headless Chrome over the DevTools protocol, no dependencies: the store at a given minute, a camera, the replay,
// marking a task done, the day and the model views. Screenshots show Sensei's images: keep them private.
import { spawn } from "node:child_process";
import { mkdtempSync, writeFileSync } from "node:fs";
const shots = process.argv[2];
const chrome = spawn("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  ["--headless=new", "--remote-debugging-port=9336", "--window-size=1500,940", `--user-data-dir=${mkdtempSync("/tmp/banca-smoke-")}`, "about:blank"], { stdio: "ignore" });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let targets = [];
for (let k = 0; k < 40 && !targets.length; k++) { await sleep(500); try { targets = (await (await fetch("http://127.0.0.1:9336/json")).json()).filter((t) => t.type === "page"); } catch { /* starting */ } }
const ws = new WebSocket(targets[0].webSocketDebuggerUrl);
await new Promise((r) => (ws.onopen = r));
let id = 0; const pending = {}; const errors = [];
ws.onmessage = (m) => { const d = JSON.parse(m.data); if (d.id && pending[d.id]) pending[d.id](d); if (d.method === "Runtime.exceptionThrown") errors.push(d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text); };
const send = (method, params = {}) => new Promise((r) => { pending[++id] = r; ws.send(JSON.stringify({ id, method, params })); });
const js = async (e) => (await send("Runtime.evaluate", { expression: e, awaitPromise: true, returnByValue: true })).result.result?.value;
let failed = 0;
const check = (name, ok) => { console.log(`${ok ? "PASS" : "FAIL"} ${name}`); failed += !ok; };
const until = async (e, ms = 15000) => { for (let t = 0; t < ms; t += 200) { if (await js(e)) return true; await sleep(200); } return false; };
const shot = async (n) => { if (!shots) return; const { result } = await send("Page.captureScreenshot", { format: "png" }); writeFileSync(`${shots}/${n}.png`, Buffer.from(result.data, "base64")); };
await send("Runtime.enable");
await send("Page.navigate", { url: "http://127.0.0.1:8769/#t=13:00" });
check("the store shows the 14 gondolas", await until(`document.querySelectorAll(".cam").length === 14 && [...document.querySelectorAll(".cam img")].every(i => i.complete && i.naturalWidth)`));
check("shelf areas are drawn on each image", await js(`document.querySelectorAll(".cam polygon").length === 152`));
check("the clock is at 13:00", await js(`document.getElementById("clock").textContent === "13:00"`));
check("the to-do list ranks empty shelves first", await js(`(() => { const t = [...document.querySelectorAll("#tasks .task")]; return t.length > 3 && t[0].classList.contains("empty") && !t.some((x, k) => k && x.classList.contains("empty") && !t[k - 1].classList.contains("empty")); })()`));
await shot("1-store");
const before = await js(`document.querySelectorAll("#tasks .task").length`);
await js(`document.querySelector("#tasks .task .done-btn").click(); true`);
check("marking a task done removes it", await until(`document.querySelectorAll("#tasks .task:not(.out)").length === ${before - 1}`));
await js(`openCamera("6215"); true`);
check("a camera opens with every area, its history and probabilities", await until(`document.querySelectorAll("#area-list .area").length >= 8 && document.querySelectorAll("#area-list .strip i").length > 50`));
await shot("2-camera");
await js(`document.getElementById("sheet-close").click(); setTime(400); true`);
const early = await js(`document.querySelector(".cam .time").textContent`);
await js(`state.speed = 5; togglePlay(); true`);
check("the replay moves the clock and the images", await until(`document.querySelector(".cam .time").textContent !== "${early}" && state.T > 500`));
await js(`state.playing = false; true`);
check("events are listed as the day goes", await js(`document.querySelectorAll("#events li").length > 5`));
await js(`document.querySelector('[data-tab="day"]').click(); true`);
check("the day view has the heatmap and the longest-empty list", await until(`document.querySelectorAll("#heat td.c").length > 1000 && document.querySelectorAll("#day-bars li").length >= 5`));
await shot("3-day");
await js(`document.querySelector('[data-tab="model"]').click(); true`);
check("the model view shows the validation score", await until(`/353/.test(document.getElementById("model-cards").textContent)`));
check(`no script errors${errors.length ? ": " + errors[0] : ""}`, !errors.length);
chrome.kill();
process.exit(failed ? 1 : 0);
