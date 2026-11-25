// Marco's demo video. Needs Marco on :8768 over the public demo library (albatroz/marco/demo/setup.py --investigate),
// then:  FFMPEG=/path/to/ffmpeg node media/marco.mjs media/marco.mp4
// The investigations shown are the real ones in that library, replayed at the pace they were made.
import { record } from "./recorder.mjs";

const B = "http://127.0.0.1:8768";
const icon = `${B}/icon.svg`;
const get = async (id) => (await fetch(`${B}/api/cases/${id}`)).json();
const porto = await get("porto-route-map"), edited = await get("porto-route-map-gps-edited"), evora = await get("evora-360");
const km = (m) => m < 1000 ? `${m} m` : `${Math.round(m / 1000)} km`;
await record(process.argv[2] || "marco.mp4", async (d) => {
  d.cut();
  await d.go(`${B}/#`, 2500);
  await d.js(`localStorage.setItem("auto", "false"); true`);
  await d.hideCursor();
  await d.js(`document.documentElement.style.background = "#070b0c"; true`);
  const ready = d.card(`<img src="${icon}"><h1>Marco</h1><p>Where was this photo taken?<br>Claude investigates any photo like a detective, and you watch it work.</p>`);
  await d.sleep(700);
  d.resume();
  await ready;
  await d.sleep(3400);
  await d.uncard();
  await d.hideCursor(false);
  await d.caption("Drop a photo, paste one, or paste a link", "JPEG, iPhone HEIC, PNG, 360º panoramas");
  await d.move("#pick");
  await d.sleep(1200);
  await d.js(`document.getElementById("dropveil").hidden = false; true`);
  await d.ghost(`${B}/api/cases/porto-route-map/thumb.jpg`, 670, 380);
  await d.js(`document.getElementById("dropveil").hidden = true; openCase("porto-route-map", 1.15).then(() => true)`);
  await d.caption("");
  await d.moveTo(1500, 960);
  await d.caption("Claude zooms into the sign…");
  await d.sleep(5000);
  await d.caption("…finds the “you are here” dot on the route map…");
  await d.sleep(6000);
  await d.caption("…and checks the square on OpenStreetMap and satellite");
  await d.until(`!player.playing`, 90000);
  await d.sleep(800);
  await d.caption(porto.place, `${km(porto.check.distance_m)} from where the photo's own GPS says. Claude never saw that GPS`);
  await d.move(".verify");
  await d.sleep(3500);
  await d.caption("Share the evidence", "a report with every step, Apple or Google Maps, GeoJSON, or the photo with its location written in");
  await d.click(".menu:last-of-type summary");
  await d.sleep(1600);
  await d.move('.menu[open] a[target="_blank"]');
  await d.sleep(900);
  d.cut();
  await d.go(`${B}/api/cases/porto-route-map/report.html`, 1800);
  d.resume();
  await d.hideCursor();
  await d.js(`(async () => { for (let y = 0; y < 1500; y += 12) { scrollTo(0, y); await new Promise(r => setTimeout(r, 16)); } return true; })()`);
  await d.sleep(800);
  d.cut();
  await d.go(`${B}/#case=porto-route-map-gps-edited`, 2600);
  await d.until(`flat.ready && !!document.querySelector(".verify")`);
  d.resume();
  await d.hideCursor(false);
  await d.caption("Metadata that lies is caught", `the same photo with its GPS edited to Madrid: the investigation disagrees by ${km(edited.check.distance_m)}`);
  await d.move(".verify");
  await d.sleep(4200);
  await d.js(`openCase("evora-360", 2.2).then(() => true)`);
  await d.moveTo(1500, 960);
  await d.caption("360º panoramas too", "the camera turns where Claude looks");
  await d.sleep(7000);
  await d.caption("It reads the street plaques and matches the old town gate…");
  await d.until(`!player.playing`, 90000);
  await d.sleep(600);
  await d.caption(`Évora: ${km(evora.check.distance_m)} from the panorama's GPS`, `${evora.agent.answer.seconds} seconds, ${evora.agent.steps.length} steps, on the user's own Claude subscription`);
  await d.sleep(4000);
  await d.caption("");
  await d.click('[data-tab="history"]');
  await d.sleep(2200);
  await d.hideCursor();
  await d.card(`<img src="${icon}"><h1>Marco</h1>
    <div class="stats"><div><b>4×</b><span>the local solver's score on the JunctionX<br>Albatroz scoring run (55 200 vs 13 966 per team)</span></div>
    <div><b>21 m</b><span>median error on urban panoramas,<br>no human help</span></div>
    <div><b>Local</b><span>photos stay on the Mac;<br>Claude runs on your own login</span></div></div>
    <p class="fine">Photos: Panoramax contributors (CC BY-SA 4.0), Rémi_ on Panoramax (CC BY-SA 4.0), Alvesgaspar on Wikimedia Commons (CC BY-SA 3.0). The Madrid GPS was edited for the demo.</p>`);
  await d.sleep(5200);
});
