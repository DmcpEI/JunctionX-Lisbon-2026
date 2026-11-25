// Run with the server on :8766 (python cifra/server.py), then: node cifra/tests/smoke.mjs [screenshot-dir]
// Drives headless Chrome over the DevTools protocol (no dependencies) and checks the main Cifra flows.
import { spawn } from "node:child_process";
import { mkdtempSync, writeFileSync } from "node:fs";
const shots = process.argv[2];
const chrome = spawn("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  ["--headless=new", "--remote-debugging-port=9334", "--window-size=1360,900", `--user-data-dir=${mkdtempSync("/tmp/cifra-smoke-")}`, "about:blank"], { stdio: "ignore" });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let targets = [];
for (let k = 0; k < 40 && !targets.length; k++) {
  await sleep(500);
  try { targets = (await (await fetch("http://127.0.0.1:9334/json")).json()).filter((t) => t.type === "page"); } catch { /* starting */ }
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
const until = async (expr, ms = 15000) => { for (let t = 0; t < ms; t += 200) { if (await js(expr)) return true; await sleep(200); } return false; };

await send("Page.enable");
await send("Runtime.enable");
await send("Page.navigate", { url: "http://127.0.0.1:8766/" });
await sleep(1500);
await shot("1-scan");
check("scan screen shows the drop card", await js(`!document.getElementById("empty").hidden`));
await js(`document.getElementById("sample").click()`);
check("sample scan opens the overview", await until(`!document.getElementById("overview").hidden && document.getElementById("ov-critical").textContent !== ""`));
check("overview counts match the summary", await until(`+document.getElementById("ov-critical").textContent > 100 && document.querySelectorAll("#ov-first li").length === 5`));
await shot("2-overview");
await js(`document.querySelector('[data-tab="findings"]').click()`); await sleep(300);
await js(`document.querySelector('.seg [data-tier="critical"]').click()`); await sleep(300);
check("critical filter shows only critical rows", await js(`[...document.querySelectorAll("#rows .tag")].every(t => t.classList.contains("critical")) && document.querySelectorAll("#rows tr").length > 50`));
await js(`document.getElementById("search").value = "license_token"; document.getElementById("search").dispatchEvent(new Event("input"))`); await sleep(300);
await js(`document.querySelector("#rows tr").click()`); await sleep(400);
check("a finding opens its detail with a fix", await js(`!document.getElementById("detail").hidden && !!document.querySelector("#detail-body pre .add")`));
await shot("3-findings");
await js(`document.dispatchEvent(new KeyboardEvent("keydown", {key: "Escape"}))`); await sleep(200);
check("Escape closes the detail", await js(`document.getElementById("detail").hidden`));
await js(`document.querySelector('[data-tab="plan"]').click()`); await sleep(300);
check("plan has the three waves", await js(`document.querySelectorAll(".wave-head").length === 3`));
await js(`document.querySelector("#waves .item summary").click()`); await sleep(300);
check("first plan item opens with an action", await js(`document.querySelector("#waves .item[open] .action") !== null`));
check("code items offer Fix with Claude", await js(`document.querySelectorAll("#waves [data-fix]").length >= 3`));
await shot("4-plan");
await js(`document.getElementById("crqc").value = "2030"; document.getElementById("crqc").dispatchEvent(new Event("change"))`);
check("changing the assumption re-plans", await until(`document.getElementById("plan-assume").textContent.includes("2030")`));
await js(`document.querySelector('[data-tab="history"]').click()`);
check("history lists the scan", await until(`document.querySelectorAll("#hist-rows tr").length >= 1`));
await shot("5-history");
await js(`document.querySelector('[data-tab="probe"]').click()`); await sleep(300);
await shot("6-probe");
await send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: "dark" }] });
await js(`document.querySelector('[data-tab="overview"]').click()`); await sleep(400);
await shot("7-overview-dark");
check(`no script errors${errors.length ? ": " + errors[0] : ""}`, !errors.length);
chrome.kill();
process.exit(failed ? 1 : 0);
