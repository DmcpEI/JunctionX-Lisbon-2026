// Run with the server on :8765 (python rasura/server.py), then: node rasura/tests/smoke.mjs  (needs Google Chrome)
// Drives headless Chrome over the DevTools protocol (no dependencies) and checks the main Rasura flows.
import { spawn } from "node:child_process";
const chrome = spawn("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  ["--headless=new", "--remote-debugging-port=9333", "--window-size=1320,900", `--user-data-dir=${(await import("node:fs")).mkdtempSync("/tmp/rasura-smoke-")}`, "about:blank"], { stdio: "ignore" });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let targets = [];
for (let k = 0; k < 40 && !targets.length; k++) {
  await sleep(500);
  try { targets = (await (await fetch("http://127.0.0.1:9333/json")).json()).filter((t) => t.type === "page"); } catch { /* starting */ }
}
const [target] = targets;
const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((r) => (ws.onopen = r));
let id = 0; const pending = {};
ws.onmessage = (m) => { const d = JSON.parse(m.data); if (d.id && pending[d.id]) pending[d.id](d); };
const send = (method, params = {}) => new Promise((r) => { pending[++id] = r; ws.send(JSON.stringify({ id, method, params })); });
const js = async (expr) => (await send("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true })).result.result.value;
const check = (name, ok) => console.log(`${ok ? "PASS" : "FAIL"} ${name}`);
await send("Page.enable");
await send("Browser.setDownloadBehavior", { behavior: "deny" });
// the checks below use the Portuguese interface; the English one is checked at the end
let lang = (await send("Page.addScriptToEvaluateOnNewDocument", { source: `localStorage.setItem("rasura.lang", "pt")` })).result.identifier;
await send("Page.navigate", { url: "http://127.0.0.1:8765/#exemplo=rules" });
await sleep(5000);
check("review opens with highlights", await js(`document.querySelectorAll("mark").length >= 20 && !document.getElementById("review").hidden`));
await js(`document.querySelector("mark").click()`); await sleep(200);
check("click opens the card", await js(`!document.getElementById("card").hidden`));
await js(`document.querySelector('#card [data-act="toggle"]').click()`); await sleep(200);
check("card keeps one visible", await js(`document.querySelectorAll("mark.kept").length === 1 && +document.getElementById("count-hidden").textContent === +document.getElementById("count-total").textContent - 1`));
await js(`document.dispatchEvent(new KeyboardEvent("keydown", {key: "j"}))`); await sleep(200);
check("J moves to next piece", await js(`document.getElementById("position").textContent.startsWith("2/")`));
await js(`document.dispatchEvent(new KeyboardEvent("keydown", {key: " "}))`); await sleep(200);
check("Space toggles current", await js(`document.querySelectorAll("mark.kept").length === 2`));
await js(`document.dispatchEvent(new KeyboardEvent("keydown", {key: "p"}))`); await sleep(200);
check("P shows preview", await js(`document.getElementById("pages").classList.contains("preview")`));
await js(`document.querySelector('#categories input[data-group="contact"]').click()`); await sleep(200);
check("category switch keeps all contacts visible", await js(`[...document.querySelectorAll("mark.c-contact")].every(m => m.classList.contains("kept"))`));
// manual selection: select "Sacavém" on the address line
await js(`document.dispatchEvent(new KeyboardEvent("keydown", {key: "p"}))`); await sleep(200);
await js(`(() => { const ln = [...document.querySelectorAll(".ln")].find(l => l.textContent.includes("Sacavém")); const node = [...ln.childNodes].find(n => n.nodeType === 3 && n.textContent.includes("Sacavém"));
  const r = document.createRange(); const i = node.textContent.indexOf("Sacavém"); r.setStart(node, i); r.setEnd(node, i + 7); getSelection().removeAllRanges(); getSelection().addRange(r); })()`);
await sleep(300);
check("selection shows 'Ocultar seleção'", await js(`!document.getElementById("add-selection").hidden && document.getElementById("add-selection").textContent === "Ocultar seleção"`));
await js(`document.getElementById("add-selection").click()`); await sleep(200);
check("manual piece added", await js(`[...document.querySelectorAll("mark.c-other")].some(m => m.textContent === "Sacavém")`));
await js(`document.getElementById("export-file").click()`); await sleep(1200);
check("export shows success receipt", await js(`!document.getElementById("done").hidden && document.getElementById("done-sub").textContent.includes("rasurado.pdf")`));
await js(`document.getElementById("done-back").click()`);
// AI gateway
await send("Page.navigate", { url: "http://127.0.0.1:8765/#ia" }); await sleep(1500);
await js(`document.getElementById("settings").click(); document.getElementById("model").value = "rules"; document.getElementById("model").dispatchEvent(new Event("change"))`);
await js(`document.getElementById("g-input").value = "Contacte o cliente pelo 912 345 678 ou ana.lopes@gmail.com (NIF 234567890)."; document.getElementById("g-protect").click()`);
await sleep(1200);
check("protect shows placeholder chips", await js(`document.querySelectorAll("#g-safe .ph").length === 3`));
await js(`document.getElementById("g-step3").hidden = false; document.getElementById("g-answer").value = "Ligue para [TELEFONE_1] e envie a fatura para EMAIL_1."; document.getElementById("g-restore").click()`);
await sleep(200);
check("restore puts real data back", await js(`document.getElementById("g-final").textContent === "Ligue para 912 345 678 e envie a fatura para ana.lopes@gmail.com."`));
// English interface
await send("Page.removeScriptToEvaluateOnNewDocument", { identifier: lang });
lang = (await send("Page.addScriptToEvaluateOnNewDocument", { source: `localStorage.setItem("rasura.lang", "en")` })).result.identifier;
await send("Page.navigate", { url: "about:blank" }); await sleep(300);
await send("Page.navigate", { url: "http://127.0.0.1:8765/#exemplo=rules" });
await sleep(5000);
check("English interface: start screen and category names", await js(`document.querySelector("#empty h1").textContent === "Drag a document here" && document.documentElement.lang === "en"
  && ["Contacts", "Addresses and dates of birth", "Numbers and codes"].every((n) => document.getElementById("categories").textContent.includes(n))`));
ws.close(); chrome.kill();
