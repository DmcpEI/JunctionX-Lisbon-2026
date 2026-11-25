// Rasura's demo video, in English. Needs Rasura on :8765 (nos/.venv/bin/python nos/rasura/server.py) with Ollama and
// gemma4:e4b, then:  FFMPEG=/path/to/ffmpeg node media/rasura.mjs media/rasura.mp4
// The document is fictitious (nos/data/example-en.pdf); everything runs on this computer.
import { record } from "./recorder.mjs";

const B = "http://127.0.0.1:8765";
const look = { c1: "#16301f", c2: "#070b08", accent: "#7ccf9a" };
await record(process.argv[2] || "rasura.mp4", async (d) => {
  d.cut();
  await d.go(`${B}/`, 800);
  await d.js(`localStorage.setItem("rasura.lang", "en"); true`);
  await d.go(`${B}/`, 1500);
  // warm the local model once, out of the video, so it shows its normal speed
  await d.js(`document.getElementById("sample").click(); true`);
  await d.until(`!document.getElementById("review").hidden`, 180000);
  await d.go(`${B}/`, 1500);
  await d.hideCursor();
  const ready = d.card(`<img src="${B}/icon.svg"><h1>Rasura</h1><p>Removes the personal data from your documents<br>with a local AI model. Nothing leaves your computer.</p>`, look);
  await d.sleep(700);
  d.resume();
  await ready;
  await d.sleep(3200);
  await d.uncard();
  await d.hideCursor(false);
  await d.caption("Drop a PDF, a Word file or a scanned page", "here, a fictitious hospital discharge summary");
  await d.click("#sample");
  await d.sleep(1200);
  await d.caption("Numbers, contacts and addresses go at once, by rules…");
  await d.moveTo(1100, 500);
  await d.sleep(2600);
  await d.caption("…then a local model, Gemma 4, finds the names", "it runs on this Mac: you could unplug the internet");
  await d.until(`!document.getElementById("review").hidden`, 120000);
  await d.sleep(600);
  await d.caption("Review every piece before anything is exported", "what it is, and whether a rule or the model found it");
  await d.click("#pages mark.c-person");
  await d.sleep(2400);
  await d.js(`document.body.click(); true`);
  await d.caption("Preview: exactly what will be removed");
  await d.click("#preview");
  await d.sleep(3000);
  await d.click("#preview");
  await d.sleep(500);
  await d.caption("The text is taken out of the PDF, not covered over", "plus an audit log of what was hidden and why, without the data itself");
  await d.click("#export-file");
  d.cut();
  await d.until(`!document.getElementById("done").hidden`, 60000);
  d.resume();
  await d.sleep(3000);
  await d.click("#done-back");
  await d.sleep(400);
  await d.caption("Use ChatGPT or Gemini without handing them the personal data");
  await d.click('[data-tab="gateway"]');
  await d.sleep(500);
  await d.click("#g-input");
  await d.type("#g-input", "Draft a kind reply to Eleanor Whitfield (eleanor.whitfield62@gmail.com, +44 7700 900218) confirming her follow-up chest X-ray on 2 April.", 40);
  await d.click("#g-protect");
  await d.until(`/PERSON_1/.test(document.getElementById("g-safe").textContent)`, 60000);
  await d.sleep(2200);
  await d.caption("Send the safe version; paste the AI's answer back", "the real names and numbers return on this computer only");
  await d.click("#g-copy");
  await d.until(`document.getElementById("g-answer").offsetParent !== null`, 10000);
  await d.sleep(600);
  await d.click("#g-answer");
  await d.type("#g-answer", "Dear [PERSON_1], your follow-up chest X-ray is confirmed for 2 April. If you need to change it, we will call you on [PHONE_1].", 45);
  await d.click("#g-restore");
  await d.sleep(3200);
  await d.caption("");
  await d.hideCursor();
  await d.card(`<img src="${B}/icon.svg"><h1>Rasura</h1>
    <div class="stats"><div><b>0 / 170</b><span>personal words leaked on our held-out<br>test set (Gemma 4, local)</span></div>
    <div><b>10 ms</b><span>per document in Fast mode<br>(a 40 MB multilingual detector)</span></div>
    <div><b>Offline</b><span>PDF, Word, scans (on-device OCR),<br>batches, audit logs</span></div></div>
    <p class="fine">NOS challenge, JunctionX Lisbon 2026. The document shown is fictitious.</p>`, look);
  await d.sleep(5200);
});
