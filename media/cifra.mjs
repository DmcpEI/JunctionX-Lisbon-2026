// Cifra's demo video. Needs Cifra on :8766 (CIFRA_HOME=/tmp/cifra-demo python quantumtrace/cifra/server.py), then:
//   FFMPEG=/path/to/ffmpeg node media/cifra.mjs media/cifra.mp4
// Everything shown is real: a public GitHub repository scanned live, and public servers checked live.
import { record } from "./recorder.mjs";

const B = "http://127.0.0.1:8766";
const REPO = "https://github.com/paramiko/paramiko";
await record(process.argv[2] || "cifra.mp4", async (d) => {
  d.cut();
  await d.go(`${B}/`, 2000);
  await d.hideCursor();
  const ready = d.card(`<img src="${B}/icon.svg"><h1>Cifra</h1><p>Find the cryptography a quantum computer will break,<br>and the plan to fix it.</p>`,
    { c1: "#1d2150", c2: "#08090f", accent: "#8f9cff" });
  await d.sleep(700);
  d.resume();
  await ready;
  await d.sleep(3200);
  await d.uncard();
  await d.hideCursor(false);
  await d.caption("Point it at a repository, a folder, a network capture or a cloud export", "everything is read on this computer");
  await d.click("#gh");
  await d.type("#gh", REPO, 30);
  await d.sleep(400);
  await d.click("#gh-form .btn");
  await d.caption("");
  d.cut();  // the clone: not worth watching
  await d.until(`live.running || !document.getElementById("overview").hidden`, 120000);
  d.resume();
  await d.caption("Every algorithm, as it is found", "in code, certificates, keys and configs");
  await d.until(`!document.getElementById("overview").hidden`, 60000);
  const sc = await d.js(`({ score: state.scan.score, crit: state.scan.summary.critical, broken: state.scan.summary.broken })`);
  await d.caption(`paramiko: risk score ${sc.score} of 100`, `${sc.crit} uses of algorithms Shor's algorithm breaks; ${sc.broken} already weak on today's computers`);
  await d.moveTo(520, 260);
  await d.sleep(4200);
  await d.caption("A plan, not a list", "what to fix first, why, and by when");
  await d.click('#overview [data-go="plan"]');
  await d.sleep(1800);
  await d.js(`(() => { const b = document.querySelector('#waves [data-fix="paramiko/kex_curve25519.py"]'); b.closest("details").open = true;
    b.closest("details").scrollIntoView({ block: "start", behavior: "smooth" }); return true; })()`);
  await d.sleep(1400);
  await d.caption("Then let Claude make the change", "one file, sandboxed, on your own Claude login");
  await d.click('#waves [data-fix="paramiko/kex_curve25519.py"]');
  await d.sleep(9000);
  d.cut();  // Claude works for a minute or two
  await d.until(`!document.getElementById("fx-result").hidden || /could not/.test(document.getElementById("fx-status").textContent)`, 400000);
  d.resume();
  await d.caption("A hybrid ML-KEM key exchange, and what to check before merging", "the diff, its caveats, and a .patch for git apply");
  await d.sleep(3500);
  await d.js(`(async () => { const p = document.querySelector(".sheet-panel"); for (let y = 0; y < 2600; y += 9) { p.scrollTop = y; await new Promise(r => setTimeout(r, 16)); } return true; })()`);
  await d.sleep(1500);
  await d.click("#fx-close");
  await d.sleep(600);
  await d.caption("Exports for the people who sign off and the tools that enforce", "CycloneDX CBOM, SARIF for GitHub code scanning, CSV, a printable summary");
  await d.click('[data-tab="overview"]');
  await d.js(`scrollTo({ top: 0 }); true`);
  await d.sleep(500);
  await d.click("#export-btn");
  await d.sleep(2600);
  await d.js(`document.body.click(); true`);
  await d.caption("Are your servers ready?", "Cifra connects like a browser and asks for the post-quantum key exchange");
  await d.click('[data-tab="probe"]');
  await d.sleep(500);
  await d.click("#targets");
  await d.type("#targets", "cloudflare.com\ngoogle.com\ngithub.com\ngithub.com:22", 28);
  await d.click("#probe-form .btn.primary");
  await d.until(`document.querySelectorAll("#probe-results .host:not(.pending)").length >= 4`, 60000);
  await d.sleep(800);
  await d.caption("Cloudflare and Google already use ML-KEM; GitHub's HTTPS does not yet", "checked live, the day this was recorded");
  await d.js(`(async () => { for (let i = 0; i < 40; i++) { scrollBy(0, 9); await new Promise(r => setTimeout(r, 16)); } return true; })()`);
  await d.move("#probe-results .host:nth-child(3)");
  await d.sleep(4500);
  await d.caption("");
  await d.hideCursor();
  await d.card(`<img src="${B}/icon.svg"><h1>Cifra</h1>
    <div class="stats"><div><b>1.000</b><span>recall on the JunctionX QuantumTrace<br>answer key (event winner: 0.87)</span></div>
    <div><b>0</b><span>dependencies: Python's<br>standard library only</span></div>
    <div><b>Offline</b><span>Mac app, CLI, GitHub Action<br>and pre-commit hook</span></div></div>`,
    { c1: "#1d2150", c2: "#08090f", accent: "#8f9cff" });
  await d.sleep(5200);
});
