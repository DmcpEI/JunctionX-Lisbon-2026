// Run with the server on :8768 over a scratch library (MARCO_HOME=/tmp/x python marco/server.py), then:
//   node marco/tests/smoke.mjs [screenshot-dir]
// Drives headless Chrome over the DevTools protocol (no dependencies) through Marco's main flows: an ordinary photo
// with GPS (check, confirm, exports, a pin), the link guard, and the JunctionX challenge (360º replay, scores,
// look-alikes). It adds photos and loads the challenge set into that library: never point it at one you care about.
// Screenshots can show the organisers' photos: keep them local, they are not for publishing.
import { execFileSync, spawn } from "node:child_process";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
const shots = process.argv[2];
const base = "http://127.0.0.1:8768";
const here = dirname(fileURLToPath(import.meta.url));
const tmp = mkdtempSync("/tmp/marco-smoke-");

// a test photo: 1600x1200, with a GPS position written into it (Praça do Comércio, Lisbon)
const photoPath = join(tmp, "test-photo.jpg");
execFileSync(join(here, "../../.venv/bin/python"), ["-c", `
import sys; sys.path.insert(0, ${JSON.stringify(join(here, "../.."))})
from PIL import Image, ImageDraw
import photo
img = Image.new("RGB", (1600, 1200), (120, 170, 210)); d = ImageDraw.Draw(img)
d.rectangle((0, 800, 1600, 1200), fill=(180, 160, 120)); d.rectangle((600, 420, 1000, 800), fill=(200, 190, 170))
img.save(${JSON.stringify(join(tmp, "plain.jpg"))}, quality=90)
open(${JSON.stringify(photoPath)}, "wb").write(photo.geotag(${JSON.stringify(join(tmp, "plain.jpg"))}, 38.7076, -9.1365))
`]);

const chrome = spawn("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  ["--headless=new", "--remote-debugging-port=9335", "--window-size=1440,920", "--use-angle=metal", `--user-data-dir=${tmp}/chrome`, "about:blank"], { stdio: "ignore" });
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

await send("Page.enable");
await send("Runtime.enable");
await send("Page.navigate", { url: base });
await sleep(1500);
await js(`localStorage.clear(); localStorage.setItem("auto", "false"); true`);
await send("Page.navigate", { url: base });
await sleep(1500);
check("the start screen invites a photo", await js(`!document.getElementById("home").hidden && !!document.getElementById("link")`));
await shot("1-start");

// an ordinary photo with GPS, added the way a drop or paste adds it
const added = await (await fetch(`${base}/api/cases`, { method: "POST", headers: { "X-Marco": "1", "X-Name": "test-photo.jpg" }, body: readFileSync(photoPath) })).json();
check("a photo is added", !!added.id);
await js(`added(["${added.id}"]).then(() => true)`);
check("it opens in the photo viewer", await until(`flat.ready && !document.getElementById("flat").hidden && document.getElementById("gl").hidden`));
check("its own GPS is the answer until investigated", await until(`document.querySelector(".result .eyebrow")?.textContent.includes("photo's GPS")`));
check("the map shows where", await js(`!!document.querySelector("#map .mk.answer") || !!document.querySelector("#map .mk.gps")`));
await shot("2-photo");
await js(`document.querySelector('[data-act="confirm"]').click(); true`);
check("the location can be confirmed", await until(`state.current.known && !!document.querySelector('[data-act="unconfirm"]')`));
const gj = await (await fetch(`${base}/api/cases/${added.id}/geojson`)).json();
check("GeoJSON export has the point", gj.features?.some((f) => f.properties.role === "answer"));
const tagged = await fetch(`${base}/api/cases/${added.id}/geotagged.jpg`);
check("a geotagged copy downloads", tagged.ok && tagged.headers.get("content-type") === "image/jpeg");
const report = await (await fetch(`${base}/api/cases/${added.id}/report.html`)).text();
check("the report is a page with the answer", report.includes("<h1>") && report.includes("38.7076"));
await js(`document.querySelector('[data-act="unconfirm"]').click(); true`);
await until(`!state.current.known`);
await js(`document.getElementById("pin-mode").click(); map.fire("click", { latlng: L.latLng(41.1496, -8.6109) }); true`);
check("a point placed on the map becomes the answer", await until(`state.current.answer?.source === "your pin"`));
await js(`document.querySelector('[data-act="undo"]').click(); true`);
check("and can be taken back", await until(`state.current.answer?.source === "photo metadata"`));
const guard = await (await fetch(`${base}/api/import/url`, { method: "POST", headers: { "X-Marco": "1", "Content-Type": "application/json" }, body: JSON.stringify({ url: "http://127.0.0.1:8768/icon.svg" }) })).json();
check("a pasted link cannot reach this computer's network", /inside your network/.test(guard.error || ""));
const foreign = await fetch(`${base}/api/cases`, { method: "POST", headers: { "X-Name": "x.jpg" }, body: "x" });
check("writes without Marco's header are refused", foreign.status === 403);

// the JunctionX challenge
if (await js(`state.status.junctionx`)) {
  await js(`document.getElementById("junctionx").click(); true`);
  check("the challenge panoramas load into History", await until(`!document.getElementById("history").hidden && document.querySelectorAll("#gallery .pano").length >= 100`, 90000));
  await js(`localStorage.setItem("showKey", "true"); state.showKey = true; renderHistory(); true`);
  check("History totals show the answer-key score", await until(`/\\d/.test(document.querySelector("#totals .card:last-child .big")?.textContent || "")`));
  await shot("3-history");
  const run = await js(`state.cases.find((c) => c.mode === "challenge" && !c.known && c.has.agent)?.id`);
  await js(`openCase("${run}").then(() => true)`);
  check("a challenge panorama opens in the 360º viewer", await until(`pano.ready && !document.getElementById("gl").hidden`));
  check("with its expected and answer-key scores", await until(`document.querySelector(".scorecard .truth") !== null`));
  check("and Claude's investigation as a feed", await js(`document.querySelectorAll("#feed li").length >= 3`));
  const yaw0 = await js(`pano.yaw`);
  await js(`replay(); true`);
  check("replay turns the camera and plays the steps", await until(`document.querySelectorAll("#feed li.in").length >= 2 && Math.abs(pano.yaw - ${yaw0}) > 1`, 30000));
  await shot("4-replay");
  await js(`stopPlayer(); true`);
  await js(`document.querySelector('[data-tab="twins"]').click(); true`);
  check("look-alikes lists far-apart pairs", await until(`document.querySelectorAll("#twins-list .twin").length >= 5`));
  await shot("5-twins");
}
await send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: "light" }] });
await js(`openCase("${added.id}").then(() => true)`); await sleep(1200);
await shot("6-photo-light");
check(`no script errors${errors.length ? ": " + errors[0] : ""}`, !errors.length);
chrome.kill();
process.exit(failed ? 1 : 0);
