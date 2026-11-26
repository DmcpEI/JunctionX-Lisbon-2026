// Banca's demo video. Needs Banca on :8769 (sensei/.venv/bin/python sensei/banca/server.py, after banca/day.py) with
// a fresh BANCA_HOME, then:  FFMPEG=/path/to/ffmpeg node media/banca.mjs media/banca.mp4
// The images are Sensei's challenge data: Banca shows them with the aisles blurred, so no person can be recognised.
import { record } from "./recorder.mjs";

const B = "http://127.0.0.1:8769";
const look = { c1: "#3a1530", c2: "#0b0709", accent: "#f07ab8" };
await record(process.argv[2] || "banca.mp4", async (d) => {
  d.cut();
  await d.go(`${B}/#t=06:20`, 2500);
  await d.until(`[...document.querySelectorAll(".cam img")].every(i => i.complete && i.naturalWidth)`, 30000);
  await d.hideCursor();
  const ready = d.card(`<img src="${B}/icon.svg"><h1>Banca</h1><p>The shelf monitor for fresh produce.<br>A 3 MB model reads every shelf from the store's ceiling cameras.</p>`, look);
  await d.sleep(700);
  d.resume();
  await ready;
  await d.sleep(3200);
  await d.uncard();
  await d.hideCursor(false);
  await d.caption("Start of the shift: 14 cameras, 152 shelf areas", "red: empty · amber: running low · green: full");
  await d.moveTo(560, 420);
  await d.sleep(3200);
  await d.caption("To do now: empty shelves first, then what has been low longest");
  await d.move("#tasks .task");
  await d.sleep(3000);
  await d.caption("Replay the day: shelves run low, run out, get restocked", "everything outside the shelves is blurred: nobody in the aisles can be recognised");
  await d.js(`state.speed = 42; togglePlay(); true`);
  await d.moveTo(1180, 26);
  await d.until(`state.T >= 780`, 90000);
  await d.js(`state.playing = false; setTime(780); true`);
  await d.sleep(800);
  await d.caption("Every shelf area, its whole day, and what the model saw");
  await d.click('.cam[data-cam="6371"]');
  await d.sleep(1200);
  await d.js(`(async () => { const p = document.querySelector(".sheet-panel"); for (let y = 0; y < 520; y += 6) { p.scrollTop = y; await new Promise(r => setTimeout(r, 16)); } return true; })()`);
  await d.sleep(2600);
  await d.click("#sheet-close");
  await d.sleep(500);
  await d.caption("Done: logged on this computer, and the list moves on");
  await d.click("#tasks .task .done-btn");
  await d.sleep(2600);
  await d.caption("The day: where shelves stood empty longest");
  await d.click('[data-tab="day"]');
  await d.sleep(2400);
  await d.js(`(async () => { for (let y = 0; y < 560; y += 6) { scrollBy(0, 6); await new Promise(r => setTimeout(r, 16)); } return true; })()`);
  await d.sleep(2200);
  await d.caption("Measured against Sensei's own labels", "353 of 578 on the challenge's validation set; the event winner scored 527");
  await d.click('[data-tab="model"]');
  await d.js(`scrollTo(0, 0); true`);
  await d.sleep(4200);
  await d.caption("");
  await d.hideCursor();
  await d.card(`<img src="${B}/icon.svg"><h1>Banca</h1>
    <div class="stats"><div><b>3 MB</b><span>classifier, on the laptop CPU;<br>no GPU, no cloud</span></div>
    <div><b>15 s</b><span>to read a whole day:<br>209 images, 2 266 shelf areas</span></div>
    <div><b>Blurred</b><span>aisles in every image shown;<br>only the shelves are visible</span></div></div>
    <p class="fine">Images: Sensei's challenge data (JunctionX Lisbon 2026, fruit and vegetables section), shown with the aisles blurred.</p>`, look);
  await d.sleep(5200);
});
