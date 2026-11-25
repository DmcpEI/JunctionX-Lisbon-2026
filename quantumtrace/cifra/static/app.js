"use strict";
const $ = (id) => document.getElementById(id);
const icon = (name) => `<svg class="i"><use href="#i-${name}"/></svg>`;
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const store = { get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } },
                set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private window */ } } };

const TIER_ORDER = { critical: 0, medium: 1, none: 2, unknown: 3, safe: 4, info: 5 };
const TIER_LABEL = { critical: "Critical", medium: "Medium", safe: "Safe", none: "Weak", info: "Info", unknown: "Unknown" };
const SIZED = new Set(["AES", "RSA", "DH", "DSA", "ML-KEM", "ML-DSA"]);
const algName = (f) => !f.param ? f.asset : SIZED.has(f.asset) ? `${f.asset}-${f.param}` : `${f.asset} ${f.param}`;
const KIND_ICON = { code: "code", network: "network", cloud: "cloud", certificates: "cert", configs: "cog", builds: "box",
                    dependencies: "box", "live servers": "radar" };
const WHY = {
  critical: "Shor's algorithm breaks this on a cryptographically relevant quantum computer: keys can be recovered, signatures forged.",
  medium: "Grover's algorithm halves its security. It stays usable for now but falls under 128-bit security against a quantum attacker.",
  safe: "Holds up against known quantum attacks.",
  none: "A weakness on today's computers, before any quantum computer.",
  info: "A library or platform: what matters is whether its version can do post-quantum cryptography.",
};
const STANDARD = { "ML-KEM": "FIPS 203", "ML-DSA": "FIPS 204", "SLH-DSA": "FIPS 205", X25519MLKEM768: "FIPS 203 (hybrid)" };

const state = { status: {}, scan: null, plan: [], tier: "all", kind: "", query: "", selected: null, history: [],
                crqc: store.get("crqc", 2035), secret: store.get("secret", 10), compare: [] };

function toast(message) {
  const t = $("toast");
  t.textContent = message;
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { t.hidden = true; }, 3200);
}

async function api(path, options = {}) {
  const write = options.method && options.method !== "GET";
  const res = await fetch(path, { ...options, headers: { ...(options.headers || {}), ...(write ? { "X-Cifra": "1" } : {}) } });
  const data = res.headers.get("Content-Type")?.includes("json") ? await res.json() : await res.text();
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}
const post = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

/* ------------------------------------------------------------ header */
function togglePop(button, pop) {
  const open = pop.hidden;
  document.querySelectorAll(".pop").forEach((p) => { p.hidden = true; });
  document.querySelectorAll("[aria-expanded]").forEach((b) => b.setAttribute("aria-expanded", "false"));
  pop.hidden = !open;
  button.setAttribute("aria-expanded", String(open));
}
$("trust").onclick = (e) => { e.stopPropagation(); togglePop($("trust"), $("trust-pop")); };
$("settings").onclick = (e) => { e.stopPropagation(); togglePop($("settings"), $("settings-pop")); };
$("plan-settings").onclick = (e) => { e.stopPropagation(); togglePop($("settings"), $("settings-pop")); };
$("export-btn").onclick = (e) => { e.stopPropagation(); togglePop($("export-btn"), $("export-menu")); };
document.addEventListener("click", (e) => {
  if (!e.target.closest?.(".pop")) document.querySelectorAll(".pop").forEach((p) => { p.hidden = true; });
});
for (let y = 2028; y <= 2045; y++) $("crqc").add(new Option(String(y), y, false, y === state.crqc));
for (const y of [1, 2, 5, 10, 15, 20, 25, 30]) $("secret").add(new Option(`${y} year${y > 1 ? "s" : ""}`, y, false, y === state.secret));
$("crqc").onchange = $("secret").onchange = async () => {
  state.crqc = +$("crqc").value; state.secret = +$("secret").value;
  store.set("crqc", state.crqc); store.set("secret", state.secret);
  if (state.scan) { await loadPlan(); renderOverview(); }
};

function showTab(name) {
  document.querySelectorAll(".tabs button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === name)));
  document.querySelectorAll(".panel").forEach((p) => { p.hidden = p.id !== name; });
  if (name === "history") loadHistory();
  window.scrollTo(0, 0);
}
document.querySelectorAll(".tabs button").forEach((b) => { b.onclick = () => showTab(b.dataset.tab); });
document.addEventListener("click", (e) => { const g = e.target.closest?.("[data-go]"); if (g) showTab(g.dataset.go); });
function enableScanTabs(on) { document.querySelectorAll("[data-needs-scan]").forEach((b) => { b.disabled = !on; }); }

async function loadStatus() {
  try {
    state.status = await api("/api/status");
    $("pop-home").textContent = state.status.home;
    $("pop-model").textContent = state.status.explain_model ? `local model ${state.status.explain_model}` : "off (no local model installed)";
    const c = state.status.claude || {};
    $("pop-claude").textContent = !c.installed ? "Claude Code not installed (optional)" : !c.logged_in ? "not logged in"
      : c.method === "claude.ai" ? "your claude.ai subscription" : `logged in (${c.method})`;
    $("sample").hidden = !state.status.samples;
  } catch { /* server restarting */ }
}

/* ------------------------------------------------------------ scanning */
const STAGES = { upload: "Copy files into Cifra", clone: "Clone the repository", scan: "Read and classify", plan: "Build the migration plan",
                 probe: "Check the servers" };

function stageList(list, el, current) {
  const at = list.indexOf(current);
  el.innerHTML = list.map((s, i) => `<li class="${i < at ? "done" : i === at ? "now" : ""}"><span class="s">${i < at ? icon("check") : ""}</span>${STAGES[s]}</li>`).join("");
}

/* the live view of a scan: every finding counts as it is found; a sample scrolls by, paced so that even a scan
   that takes a second can be followed (about three seconds whatever the size) */
const LIVE_KINDS = ["code", "network", "cloud", "certificates", "configs", "builds", "dependencies"];
const live = { queue: [], counts: {}, kinds: {}, running: false };
function liveReset() {
  Object.assign(live, { queue: [], counts: { critical: 0, medium: 0, none: 0, safe: 0 }, kinds: {}, running: false });
  $("ticker").innerHTML = "";
  for (const k of ["critical", "medium", "none", "safe"]) $(`lc-${k}`).textContent = "0";
  $("lkinds").innerHTML = LIVE_KINDS.map((k) => `<span data-k="${k}">${icon(KIND_ICON[k] || "file")}${k}</span>`).join("");
}
function liveFeed(items) {
  live.queue.push(...items);
  live.batch = Math.max(1, Math.ceil(live.queue.length / 40));  // what is waiting is shown in about 40 steps
  liveDrain();
}
async function liveDrain() {
  if (live.running) return;
  live.running = true;
  while (live.queue.length) {
    const items = live.queue.splice(0, live.batch);
    for (const f of items) {
      if (!f.offered && f.tier in live.counts) live.counts[f.tier]++;
      live.kinds[f.kind] = (live.kinds[f.kind] || 0) + 1;
    }
    const show = items.find((f) => f.tier === "critical") || items.find((f) => f.tier !== "safe") || items[0];
    const li = document.createElement("li");
    li.className = show.broken ? "broken" : "";
    li.innerHTML = `<span class="tag ${show.tier}">${TIER_LABEL[show.tier] || show.tier}</span><b>${esc(algName(show))}</b>
      <span class="mono">${esc(show.where || (show.line ? `${show.file}:${show.line}` : show.file))}</span>`;
    $("ticker").prepend(li);
    while ($("ticker").children.length > 9) $("ticker").lastChild.remove();
    for (const k of ["critical", "medium", "none", "safe"]) {
      const el = $(`lc-${k}`);
      if (el.textContent !== String(live.counts[k])) { el.textContent = live.counts[k]; el.parentElement.classList.remove("bump"); void el.offsetWidth; el.parentElement.classList.add("bump"); }
    }
    document.querySelectorAll("#lkinds span").forEach((sp) => sp.classList.toggle("on", !!live.kinds[sp.dataset.k]));
    await new Promise((r) => setTimeout(r, 75));
  }
  live.running = false;
}
async function liveFlush() {
  while (live.running || live.queue.length) await new Promise((r) => setTimeout(r, 50));
  await new Promise((r) => setTimeout(r, 700));
}

function countUp(el, to, ms = 900) {
  const t0 = performance.now();
  const frame = (now) => {
    const k = Math.min(1, (now - t0) / ms);
    el.textContent = Math.round(to * (1 - Math.pow(1 - k, 3)));
    if (k < 1) requestAnimationFrame(frame);
  };
  requestAnimationFrame(frame);
}

function busy(name, meta, stages) {
  liveReset();
  $("empty").hidden = true; $("busy").hidden = false;
  $("busy-name").textContent = name; $("busy-meta").textContent = meta; $("busy-file").textContent = "";
  stageList(stages, $("stages"), stages[0]); $("meter").style.width = "0";
  showTab("scan");
}
function idle() { $("empty").hidden = false; $("busy").hidden = true; }

async function pollJob(jid, stages, stagesEl, meterEl, fileEl, liveView = false, onState = null) {
  let since = 0;
  for (;;) {
    const j = await api(`/api/jobs/${jid}?since=${since}`);
    onState?.(j);
    if (liveView && j.feed?.length) { since += j.feed.length; liveFeed(j.feed); }
    if (j.state === "error") throw new Error(j.error);
    if (j.state === "done") {
      if (liveView) { meterEl.style.width = "100%"; await liveFlush(); state.fresh = true; }
      return j.scan;
    }
    stageList(stages, stagesEl, j.stage === "start" ? stages[0] : j.stage);
    if (j.total) meterEl.style.width = `${Math.round((100 * j.done) / j.total)}%`;
    if (fileEl) fileEl.textContent = j.file || "";
    await new Promise((r) => setTimeout(r, 250));
  }
}

async function scanJob(body, name, meta, first) {
  const stages = [first, "scan", "plan"].filter(Boolean);
  busy(name, meta, stages);
  try {
    const { job } = await post("/api/scan", body);
    const id = await pollJob(job, stages, $("stages"), $("meter"), $("busy-file"), true);
    await openScan(id);
  } catch (e) {
    toast(`Could not scan: ${e.message}`);
  } finally { idle(); }
}

async function uploadAndScan(items, name) {
  if (!items.length) return;
  const bytes = items.reduce((n, it) => n + it.file.size, 0);
  const stages = ["upload", "scan", "plan"];
  busy(name, `${items.length} file${items.length > 1 ? "s" : ""} · ${(bytes / 1e6).toFixed(1)} MB`, stages);
  try {
    const { upload } = await post("/api/uploads", {});
    let sent = 0;
    for (const it of items) {
      $("busy-file").textContent = it.path;
      await api(`/api/uploads/${upload}`, { method: "POST", headers: { "X-Path": encodeURIComponent(it.path) }, body: it.file });
      sent += it.file.size;
      $("meter").style.width = `${Math.round((100 * sent) / Math.max(bytes, 1))}%`;
    }
    const { job } = await post("/api/scan", { upload, name });
    const id = await pollJob(job, stages, $("stages"), $("meter"), $("busy-file"), true);
    await openScan(id);
  } catch (e) {
    toast(`Could not scan: ${e.message}`);
  } finally { idle(); }
}

$("pick-folder").onclick = async () => {
  if (window.pywebview?.api?.pick_folder) {  // the Mac app: scan the folder where it is, nothing is copied
    const path = await window.pywebview.api.pick_folder();
    if (path) scanJob({ path }, path.split("/").pop(), path);
    return;
  }
  $("folder-input").click();
};
$("pick-files").onclick = () => $("files-input").click();
$("folder-input").onchange = (e) => {
  const files = [...e.target.files];
  const root = files[0]?.webkitRelativePath.split("/")[0] || "Folder";
  uploadAndScan(files.map((f) => ({ file: f, path: f.webkitRelativePath || f.name })), root);
  e.target.value = "";
};
$("files-input").onchange = (e) => {
  const files = [...e.target.files];
  uploadAndScan(files.map((f) => ({ file: f, path: f.name })), files.length === 1 ? files[0].name : `${files.length} files`);
  e.target.value = "";
};
$("sample").onclick = () => scanJob({ sample: true }, "JunctionX challenge data", "code, capture and AWS exports from the organisers");
$("gh-form").onsubmit = (e) => {
  e.preventDefault();
  const url = $("gh").value.trim();
  if (!/^https:\/\/(github\.com|gitlab\.com|bitbucket\.org|codeberg\.org)\/[\w.-]+\/[\w.-]+|^https:\/\/\S+\.git\/?$/.test(url)) return toast("Paste a public repository link: GitHub, GitLab, Bitbucket, Codeberg or any https://….git");
  scanJob({ github: url }, url.replace("https://github.com/", ""), "public GitHub repository", "clone");
};

async function walk(entry, prefix, out) {
  if (entry.isFile) {
    out.push({ file: await new Promise((res, rej) => entry.file(res, rej)), path: prefix + entry.name });
  } else if (entry.isDirectory) {
    const reader = entry.createReader();
    for (;;) {
      const batch = await new Promise((res, rej) => reader.readEntries(res, rej));
      if (!batch.length) break;
      for (const child of batch) await walk(child, `${prefix}${entry.name}/`, out);
    }
  }
}
const drop = $("drop");
["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((t) => drop.addEventListener(t, () => drop.classList.remove("over")));
drop.addEventListener("drop", async (e) => {
  e.preventDefault();
  const entries = [...e.dataTransfer.items].map((i) => i.webkitGetAsEntry?.()).filter(Boolean);
  const items = [];
  if (entries.length) for (const en of entries) await walk(en, "", items);
  else for (const f of e.dataTransfer.files) items.push({ file: f, path: f.name });
  const name = entries.length === 1 ? entries[0].name : `${items.length} files`;
  uploadAndScan(items, name);
});

/* ------------------------------------------------------------ open a scan */
async function openScan(id, tab = "overview") {
  state.scan = await api(`/api/scans/${id}`);
  state.selected = null;
  await loadPlan();
  enableScanTabs(true);
  state.tier = "all"; state.kind = ""; state.query = ""; $("search").value = "";
  document.querySelectorAll(".seg button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.tier === "all")));
  renderOverview(); renderFindings(); renderPlan();
  if (state.scan.source.kind === "probe") renderProbe(state.scan);
  showTab(tab);
}

async function loadPlan() {
  state.plan = await api(`/api/scans/${state.scan.id}/plan?crqc=${state.crqc}&secret=${state.secret}`);
  renderPlan();
}

const kindOf = (f) => {
  const file = f.file.toLowerCase();
  if (file === "probe") return "live servers";
  if (/\.(py|java|go)$/.test(file)) return "code";
  if (/\.(pcap|pcapng|cap)$/.test(file)) return "network";
  if (file.endsWith(".json") && f.where) return "cloud";
  if (/\.(pem|crt|cer|der|csr|key|pub)$/.test(file) || file.includes("authorized_keys")) return "certificates";
  if (f.asset === "library") return "dependencies";
  if (/\.(jar|class|war)$/.test(file) || !file.split("/").pop().includes(".")) return "builds";
  return "configs";
};
const place = (f) => f.where || (f.lines?.length ? `line ${f.lines.slice(0, 3).join(", ")}` : "");
const used = (f) => !f.offered && f.tier !== "info";

function ring(score, from = score) {
  const r = 24, c = 2 * Math.PI * r, color = score >= 75 ? "var(--safe)" : score >= 50 ? "var(--medium)" : "var(--critical)";
  return `<svg viewBox="0 0 56 56" class="ring"><circle cx="28" cy="28" r="${r}" fill="none" stroke="var(--hair-2)" stroke-width="6"/>
    <circle class="arc" cx="28" cy="28" r="${r}" fill="none" stroke="${color}" stroke-width="6" stroke-linecap="round" data-to="${c * (1 - score / 100)}"
      stroke-dasharray="${c} ${c}" stroke-dashoffset="${c * (1 - from / 100)}" transform="rotate(-90 28 28)"/></svg>`;
}

const SOURCE_LABEL = { upload: "Uploaded", github: "GitHub repository", sample: "Sample data", folder: "Folder", probe: "Live check" };
const when = (iso) => new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

async function renderOverview() {
  const s = state.scan, sum = s.summary;
  $("ov-source").textContent = SOURCE_LABEL[s.source.kind] || s.source.kind;
  $("ov-name").textContent = s.name;
  $("ov-date").textContent = `${when(s.created)} · ${sum.findings} findings in ${sum.places} places${sum.offered ? ` · ${sum.offered} offered by servers but not used` : ""}`;
  $("export-fixes").hidden = !Object.keys(s.fixes || {}).length;
  const fresh = state.fresh;  // just scanned: the numbers count up and the score ring sweeps in
  state.fresh = false;
  $("ring").outerHTML = `<div id="ring">${ring(s.score, fresh ? 0 : s.score)}</div>`;
  if (fresh) requestAnimationFrame(() => requestAnimationFrame(() => { const a = document.querySelector("#ring .arc"); a.setAttribute("stroke-dashoffset", a.dataset.to); }));
  $("ov-score").textContent = `${s.score}/100`;
  $("ov-grade").textContent = `quantum risk score · grade ${s.grade}`;
  for (const k of ["critical", "medium", "safe", "broken", "harvest"]) fresh ? countUp($(`ov-${k}`), sum[k]) : ($(`ov-${k}`).textContent = sum[k]);
  $("ov-first").innerHTML = state.plan.slice(0, 5).map((i) => `<li data-rank="${i.rank}">
      <span class="n">${i.rank}</span>
      <span><b>${esc(shortPlace(i))}</b><span class="caption">${esc(i.why || i.kind)}</span></span>
      <span>${waveTag(i.wave)}</span></li>`).join("") || `<li><span></span><span class="caption">Nothing to fix: everything found is quantum-safe.</span></li>`;
  document.querySelectorAll("#ov-first li[data-rank]").forEach((li) => { li.onclick = () => { showTab("plan"); openItem(+li.dataset.rank); }; });
  const kinds = {};
  for (const f of s.findings.filter(used)) {
    const k = kindOf(f);
    kinds[k] ??= { critical: 0, medium: 0, none: 0, safe: 0, unknown: 0 };
    kinds[k][f.tier] = (kinds[k][f.tier] || 0) + 1;
  }
  const max = Math.max(1, ...Object.values(kinds).map((k) => Object.values(k).reduce((a, b) => a + b, 0)));
  $("ov-kinds").innerHTML = Object.entries(kinds).sort((a, b) => sumOf(b[1]) - sumOf(a[1])).map(([k, t]) => `<li>
      <span class="row">${icon(KIND_ICON[k] || "file")}${k}</span>
      <span class="bar" style="width:${(100 * sumOf(t)) / max}%">${["critical", "medium", "none", "safe"].map((x) => t[x] ? `<i style="flex:${t[x]};background:var(--${x === "none" ? "weak" : x})"></i>` : "").join("")}</span>
      <span class="n">${sumOf(t)}</span></li>`).join("") +
    `<li class="legend" style="display:flex"><span><i style="background:var(--critical)"></i>critical</span><span><i style="background:var(--medium)"></i>medium</span><span><i style="background:var(--weak)"></i>weak today</span><span><i style="background:var(--safe)"></i>safe</span></li>`;
  const libs = s.findings.filter((f) => f.asset === "library");
  $("ov-libs-block").hidden = !libs.length;
  $("ov-libs").innerHTML = libs.map((f) => `<li><b>${esc(f.param)}</b>${f.pq_ready ? `<span class="tag safe">PQ ready</span>` : `<span class="tag medium">upgrade</span>`}
      <span class="caption">${esc(f.evidence)} · ${esc(f.file)}</span></li>`).join("");
  // trend against the previous scan of the same target
  $("ov-trend-block").hidden = true;
  try {
    const hist = await api("/api/scans");
    const prev = hist.filter((h) => h.name === s.name && h.created < s.created)[0];
    if (prev) {
      const d = await api(`/api/diff?a=${prev.id}&b=${s.id}`);
      const delta = s.score - prev.score;
      $("ov-trend").innerHTML = `<div class="delta"><span><b class="${delta >= 0 ? "t-safe" : "t-critical"}">${delta >= 0 ? "+" : ""}${delta}</b>score</span>
        <span><b class="t-critical">${d.new.length}</b>new</span><span><b class="t-safe">${d.fixed.length}</b>fixed</span></div>
        <p class="caption">Compared with ${when(prev.created)}. <button class="link" data-go="history">See history</button></p>`;
      $("ov-trend-block").hidden = false;
    }
  } catch { /* history is optional */ }
}
const sumOf = (t) => Object.values(t).reduce((a, b) => a + b, 0);
const WAVE = { now: ["critical", "Now"], "by 2030": ["medium", "By 2030"], "by 2035": ["info", "By 2035"] };
const waveTag = (w) => `<span class="tag ${WAVE[w][0]}">${WAVE[w][1]}</span>`;
function shortPlace(i) {
  if (i.endpoints?.length > 1) return `${i.label} (${i.file})`;
  return i.label || i.file;
}

/* ------------------------------------------------------------ findings */
document.querySelectorAll(".seg button").forEach((b) => {
  b.onclick = () => {
    state.tier = b.dataset.tier;
    document.querySelectorAll(".seg button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    renderRows();
  };
});
$("kind-filter").onchange = () => { state.kind = $("kind-filter").value; renderRows(); };
$("search").oninput = () => { state.query = $("search").value.toLowerCase(); renderRows(); };

function renderFindings() {
  const kinds = [...new Set(state.scan.findings.map(kindOf))].sort();
  $("kind-filter").innerHTML = `<option value="">All sources</option>` + kinds.map((k) => `<option value="${k}">${k}</option>`).join("");
  renderRows();
  closeDetail();
}

function filtered() {
  const q = state.query, t = state.tier;
  return state.scan.findings.filter((f) => {
    if (t === "offered" ? !f.offered : f.offered) return false;
    if (t === "broken" && !f.broken) return false;
    if (!["all", "broken", "offered"].includes(t) && f.tier !== t) return false;
    if (state.kind && kindOf(f) !== state.kind) return false;
    return !q || `${algName(f)} ${f.file} ${f.where || ""} ${f.evidence || ""}`.toLowerCase().includes(q);
  });
}

function renderRows() {
  const rows = filtered();
  $("rows").innerHTML = rows.slice(0, 1500).map((f) => `<tr data-id="${f.id}" class="${state.selected === f.id ? "sel" : ""}">
    <td><span class="tag ${f.tier}">${TIER_LABEL[f.tier] || f.tier}</span></td>
    <td class="alg">${esc(algName(f))}${f.broken ? `<span class="flag broken">broken</span>` : ""}</td>
    <td class="loc">${f.label && f.label !== f.where ? `<b>${esc(f.label)}</b><br>` : ""}<code>${esc(f.file)}</code><br><span class="caption">${esc(place(f))}</span></td>
    <td class="ev hide-sm">${esc(f.evidence)}</td></tr>`).join("");
  $("row-count").textContent = rows.length > 1500 ? `First 1,500 of ${rows.length}` : `${rows.length} shown`;
  document.querySelectorAll("#rows tr").forEach((tr) => { tr.onclick = () => openDetail(tr.dataset.id); });
}

function planAction(f) {
  for (const item of state.plan) {
    const here = item.file === f.file && (item.where === (f.where || "") || item.endpoints?.includes(f.where));
    if (!here) continue;
    const a = item.actions.find((x) => x.asset === f.asset && (x.param || null) === (f.param || null)) || item.actions.find((x) => x.asset === f.asset);
    if (a) return { item, action: a };
  }
  return null;
}

function closeDetail() { $("detail").hidden = true; document.querySelector(".split").classList.add("closed"); }

function openDetail(id) {
  const f = state.scan.findings.find((x) => x.id === id);
  if (!f) return;
  state.selected = id;
  document.querySelectorAll("#rows tr").forEach((tr) => tr.classList.toggle("sel", tr.dataset.id === id));
  const p = planAction(f);
  const std = STANDARD[f.asset] || (f.tier === "critical" ? (["DH", "ECDH", "X25519", "X448"].includes(f.asset) ? "replace with ML-KEM (FIPS 203)" : "replace with ML-DSA (FIPS 204) / ML-KEM (FIPS 203)") : "");
  $("detail-body").innerHTML = `
    <div class="row between"><span class="row"><span class="tag ${f.tier}">${TIER_LABEL[f.tier]}</span>${f.broken ? `<span class="flag broken">broken today</span>` : ""}${f.offered ? `<span class="flag">offered, not used</span>` : ""}</span>
      <button class="icon-btn" id="close-detail" aria-label="Close">${icon("x")}</button></div>
    <h2>${esc(algName(f))}</h2>
    <p class="why">${esc(WHY[f.tier] || "")}</p>
    <dl class="kv">
      <dt>File</dt><dd><code>${esc(f.file)}</code></dd>
      ${f.where ? `<dt>Where</dt><dd>${esc(f.where)}</dd>` : ""}
      ${f.lines?.length ? `<dt>Lines</dt><dd>${f.lines.join(", ")}</dd>` : ""}
      <dt>Evidence</dt><dd>${esc(f.evidence)}</dd>
      ${f.count > 1 ? `<dt>Seen</dt><dd>${f.count} times</dd>` : ""}
      ${std ? `<dt>Standard</dt><dd>${esc(std)}</dd>` : ""}
      ${p ? `<dt>Plan</dt><dd><button class="link" id="to-plan">#${p.item.rank} · ${WAVE[p.item.wave][1]}</button></dd>` : ""}
    </dl>
    ${p || f.fix ? `<div class="fixbox"><h3>How to fix</h3>${actionHtml(p ? p.action : { advice: f.fix })}${fixButton(f.file)}</div>` : ""}
    ${state.status.explain_model && f.tier !== "info" ? `<div class="fixbox"><button class="btn small" id="explain">${icon("sparkle")}Explain with the local model</button><p class="explain" id="explain-out"></p></div>` : ""}`;
  $("detail").hidden = false;
  document.querySelector(".split").classList.remove("closed");
  $("close-detail").onclick = closeDetail;
  if ($("to-plan")) $("to-plan").onclick = () => { showTab("plan"); openItem(p.item.rank); };
  if ($("explain")) $("explain").onclick = async () => {
    $("explain").disabled = true; $("explain-out").textContent = "Thinking on this computer… (the first answer takes about a minute while the model loads)";
    try { const r = await post("/api/explain", { scan: state.scan.id, id: f.id }); $("explain-out").textContent = `${r.text}\n\n— ${r.model}, run locally`; }
    catch (e) { $("explain-out").textContent = e.message; }
    $("explain").disabled = false;
  };
  bindCopy($("detail-body"));
}

function actionHtml(a) {
  let out = a.advice ? `<p>${esc(a.advice)}</p>` : "";
  if (a.diff) {
    const lines = a.diff.split("\n").map((l) => `<span class="${l.startsWith("---") ? "hd" : l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : ""}">${esc(l)}</span>`).join("");
    out += `<pre>${lines}<button class="icon-btn copy" data-copy="${esc(a.diff.split("\n").find((l) => l.startsWith("+"))?.slice(1).trim() || "")}" aria-label="Copy the new line">${icon("copy")}</button></pre>`;
  }
  if (a.snippet) out += `<pre>${esc(a.snippet)}<button class="icon-btn copy" data-copy="${esc(a.snippet)}" aria-label="Copy">${icon("copy")}</button></pre>`;
  return out;
}

function bindCopy(root) {
  root.querySelectorAll("[data-copy]").forEach((b) => {
    b.onclick = async (e) => {
      e.preventDefault(); e.stopPropagation();
      try { await navigator.clipboard.writeText(b.dataset.copy); toast("Copied"); } catch { toast("Copy is not available here"); }
    };
  });
}

document.addEventListener("keydown", (e) => {
  if ($("findings").hidden || e.target.closest?.("input, textarea, select")) return;
  const rows = [...document.querySelectorAll("#rows tr")];
  const at = rows.findIndex((r) => r.dataset.id === state.selected);
  if (e.key === "j" || e.key === "ArrowDown") { const r = rows[Math.min(at + 1, rows.length - 1)]; if (r) { openDetail(r.dataset.id); r.scrollIntoView({ block: "nearest" }); } e.preventDefault(); }
  if (e.key === "k" || e.key === "ArrowUp") { const r = rows[Math.max(at - 1, 0)]; if (r) { openDetail(r.dataset.id); r.scrollIntoView({ block: "nearest" }); } e.preventDefault(); }
  if (e.key === "Escape") closeDetail();
});

/* ------------------------------------------------------------ plan */
const WAVE_TEXT = {
  now: "Broken on today's computers. Fix regardless of quantum timelines.",
  "by 2030": "Can be recorded today and decrypted later, or signatures that must stay trusted for years. EU roadmap: high-risk systems by the end of 2030; NIST IR 8547 deprecates RSA/ECC-112 after 2030.",
  "by 2035": "Shor- or Grover-weak but with short-lived data. NIST IR 8547 disallows RSA and elliptic curves after 2035.",
};
const EFFORT = { S: "small: a setting or a policy", M: "medium: code, certificates or servers", L: "large: keys and the data they protect" };

function renderPlan() {
  if (!state.scan) return;
  $("plan-title").textContent = state.scan.name;
  $("plan-assume").textContent = `${state.plan.length} items · assuming a quantum computer by ${state.crqc} and data that must stay secret for ${state.secret} years`;
  const waves = ["now", "by 2030", "by 2035"];
  $("waves").innerHTML = waves.map((w) => {
    const items = state.plan.filter((i) => i.wave === w);
    if (!items.length) return "";
    return `<section><div class="wave-head">${waveTag(w)}<h3>${items.length} item${items.length > 1 ? "s" : ""}</h3><span class="caption">${WAVE_TEXT[w]}</span></div>
      <div class="items">${items.map(itemHtml).join("")}</div></section>`;
  }).join("") || `<div class="empty-note">Nothing to migrate: everything found is quantum-safe.</div>`;
  bindCopy($("waves"));
}

function itemHtml(i) {
  const m = i.mosca;
  return `<details class="item" id="item-${i.rank}">
    <summary><span class="rank">${i.rank}</span>
      <span class="title"><b>${esc(shortPlace(i))}</b><span class="caption">${esc(i.kind)} · ${esc(i.why || `${i.findings} finding${i.findings > 1 ? "s" : ""}`)}</span></span>
      <span class="meta">${i.harvest ? `<span class="flag hndl">record now, decrypt later</span>` : ""}${i.broken ? `<span class="flag broken">${i.broken} broken</span>` : ""}
        <span class="effort" title="${EFFORT[i.effort]}">${i.effort}</span></span></summary>
    <div class="body">
      <p class="mosca">Mosca: secret for <b>${m.x} y</b> + migration <b>${m.y} y</b> ${m.at_risk ? "&gt;" : "≤"} <b>${m.z} y</b> until ${state.crqc}${m.at_risk ? " → already at risk" : ""}. Effort ${EFFORT[i.effort]}.</p>
      ${i.endpoints?.length > 1 ? `<div class="endpoints">${i.endpoints.map(esc).join(" · ")}</div>` : ""}
      ${i.actions.map((a) => `<div class="action"><h4>${(a.covers || [a]).map((c) => `<span class="tag ${c.tier}">${esc(algName(c))}</span>`).join("")}${a.line ? `<span class="caption">line ${a.line}</span>` : ""}</h4>${actionHtml(a)}</div>`).join("")}
      ${i.kind === "code" ? fixButton(i.file) : ""}
    </div></details>`;
}
function openItem(rank) { const d = $(`item-${rank}`); if (d) { d.open = true; d.scrollIntoView({ block: "start", behavior: "smooth" }); } }

/* ------------------------------------------------------------ exports */
async function download(path, fallbackName) {
  const res = await fetch(path);
  if (!res.ok) return toast("Export failed");
  const name = (res.headers.get("Content-Disposition") || "").match(/filename="([^"]+)"/)?.[1] || fallbackName;
  const blob = await res.blob();
  if (window.pywebview?.api?.save) {  // the Mac app: native "Save as"
    const b64 = await new Promise((r) => { const fr = new FileReader(); fr.onload = () => r(fr.result.split(",")[1]); fr.readAsDataURL(blob); });
    const saved = await window.pywebview.api.save(name, b64);
    if (saved) toast(`Saved ${saved}`);
    return;
  }
  const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(blob), download: name });
  a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
document.querySelectorAll("[data-export]").forEach((b) => {
  b.onclick = () => { $("export-menu").hidden = true; download(`/api/scans/${state.scan.id}/export/${b.dataset.export}?crqc=${state.crqc}&secret=${state.secret}`, "cifra-export"); };
});
$("plan-csv").onclick = () => download(`/api/scans/${state.scan.id}/export/csv?crqc=${state.crqc}&secret=${state.secret}`, "plan.csv");
$("print").onclick = () => {
  if (window.pywebview) return download(`/api/scans/${state.scan.id}/export/html`, "report.html");
  window.open(`/api/scans/${state.scan.id}/export/html`, "_blank");
};

/* ------------------------------------------------------------ live check */
document.querySelectorAll("[data-target]").forEach((b) => {
  b.onclick = () => { const t = $("targets"); t.value = (t.value.trim() ? `${t.value.trim()}\n` : "") + b.dataset.target; };
});
$("probe-form").onsubmit = async (e) => {
  e.preventDefault();
  const targets = $("targets").value.split(/[\s,]+/).map((t) => t.trim()).filter(Boolean);
  if (!targets.length) return toast("Add at least one server");
  const stages = ["probe", "plan"];
  $("probe-busy").hidden = false;
  // one row per server, "connecting" until it answers
  $("probe-results").innerHTML = targets.map((t, i) => `<div class="host pending" id="host-${i}"><div class="host-head"><b>${esc(t)}</b>
    <span class="verdict off"><span class="spin"></span>Connecting…</span></div></div>`).join("");
  stageList(stages, $("probe-stages"), "probe"); $("probe-meter").style.width = "0";
  const shown = new Set();
  const onState = (j) => {
    for (const h of j.hosts || []) {
      if (shown.has(h.i)) continue;
      shown.add(h.i);
      const el = $(`host-${h.i}`);
      if (el) el.outerHTML = hostCard(h.findings[0]?.where || h.target, h.findings, `host-${h.i}`);
    }
  };
  try {
    const { job } = await post("/api/probe", { targets });
    const id = await pollJob(job, stages, $("probe-stages"), $("probe-meter"), null, false, onState);
    state.scan = await api(`/api/scans/${id}`);
    await loadPlan(); enableScanTabs(true); renderOverview(); renderFindings();
    $("probe-results").insertAdjacentHTML("beforeend", `<div class="row"><button class="btn" data-go="findings">${icon("list")}All findings</button><button class="btn" data-go="plan">${icon("route")}Plan</button></div>`);
  } catch (err) { toast(`Check failed: ${err.message}`); }
  $("probe-busy").hidden = true;
};

const PQ = ["X25519MLKEM768", "SecP256r1MLKEM768", "SecP384r1MLKEM1024", "sntrup761x25519"];
function renderProbe(scan) {
  const hosts = {};
  for (const f of scan.findings) (hosts[f.where] ??= []).push(f);
  $("probe-results").innerHTML = Object.entries(hosts).map(([host, fs]) => hostCard(host, fs)).join("") +
    `<div class="row"><button class="btn" data-go="findings">${icon("list")}All findings</button><button class="btn" data-go="plan">${icon("route")}Plan</button></div>`;
}
function hostCard(host, fs, id = "") {
    const live = fs.filter((f) => !f.offered);
    let verdict;
    if (fs.some((f) => f.asset === "unreachable")) verdict = `<span class="verdict off">No answer</span>`;
    else if (live.some((f) => PQ.includes(f.asset))) verdict = `<span class="verdict good">${icon("check")}Post-quantum key exchange</span>`;
    else if (fs.some((f) => PQ.includes(f.asset))) verdict = `<span class="verdict meh">Supports ML-KEM, does not prefer it</span>`;
    else verdict = `<span class="verdict bad">${icon("alert")}Classical key exchange only</span>`;
    const status = fs.find((f) => f.probe_status)?.probe_status || "";
    const chips = [...new Map(live.filter((f) => f.tier !== "info").map((f) => [algName(f), f])).values()]
      .sort((a, b) => TIER_ORDER[a.tier] - TIER_ORDER[b.tier])
      .map((f) => `<span class="tag ${f.tier}" title="${esc(f.evidence)}">${esc(algName(f))}</span>`).join("");
    return `<div class="host in" ${id ? `id="${id}"` : ""}><div class="host-head"><b>${esc(host)}</b>${verdict}<span class="caption">${esc(status)}</span></div>
      <div class="chips">${chips}</div></div>`;
}

/* ------------------------------------------------------------ history */
async function loadHistory() {
  state.history = await api("/api/scans");
  const h = state.history;
  $("hist-empty").hidden = !!h.length; $("hist-table").hidden = !h.length;
  $("hist-rows").innerHTML = h.map((s) => `<tr>
    <td><input type="checkbox" data-pick="${s.id}" aria-label="Select for comparison" ${state.compare.includes(s.id) ? "checked" : ""}></td>
    <td><button class="link" data-open="${s.id}">${esc(s.name)}</button></td>
    <td class="caption">${esc(SOURCE_LABEL[s.source.kind] || s.source.kind)}</td>
    <td class="caption">${when(s.created)}</td>
    <td class="num"><b>${s.score}</b> <span class="caption">${s.grade}</span></td>
    <td class="num">${s.summary.critical}</td><td class="num">${s.summary.broken}</td>
    <td><button class="icon-btn" data-del="${s.id}" aria-label="Delete">${icon("trash")}</button></td></tr>`).join("");
  document.querySelectorAll("[data-open]").forEach((b) => { b.onclick = () => openScan(b.dataset.open); });
  document.querySelectorAll("[data-del]").forEach((b) => {
    b.onclick = async () => { await api(`/api/scans/${b.dataset.del}`, { method: "DELETE" }); state.compare = state.compare.filter((x) => x !== b.dataset.del); loadHistory(); };
  });
  document.querySelectorAll("[data-pick]").forEach((c) => {
    c.onchange = () => {
      state.compare = c.checked ? [...state.compare, c.dataset.pick].slice(-2) : state.compare.filter((x) => x !== c.dataset.pick);
      document.querySelectorAll("[data-pick]").forEach((x) => { x.checked = state.compare.includes(x.dataset.pick); });
      $("compare").disabled = state.compare.length !== 2;
    };
  });
  $("compare").disabled = state.compare.length !== 2;
  renderTrend(h);
}

function renderTrend(h) {
  const points = [...h].reverse().slice(-24);
  $("trend").hidden = points.length < 2;
  if (points.length < 2) return;
  const W = 1000, H = 160, P = 28, x = (i) => P + (i * (W - 2 * P)) / (points.length - 1), y = (v) => H - P - ((H - 2 * P) * v) / 100;
  const path = points.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.score).toFixed(1)}`).join("");
  $("trend").innerHTML = `<h3>Score over time</h3><svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Score over time">
    ${[0, 50, 100].map((v) => `<line class="axis" x1="${P}" x2="${W - P}" y1="${y(v)}" y2="${y(v)}"/><text x="0" y="${y(v) + 4}">${v}</text>`).join("")}
    <path class="line" d="${path}"/>${points.map((p, i) => `<circle class="dot" cx="${x(i)}" cy="${y(p.score)}" r="4"><title>${esc(p.name)} · ${p.score}</title></circle>`).join("")}</svg>`;
}

$("compare").onclick = async () => {
  const [a, b] = state.compare.map((id) => state.history.find((s) => s.id === id)).sort((p, q) => p.created.localeCompare(q.created));
  const d = await api(`/api/diff?a=${a.id}&b=${b.id}`);
  const list = (fs) => fs.slice(0, 60).map((f) => `<li><span class="tag ${f.tier}">${TIER_LABEL[f.tier]}</span><b>${esc(algName(f))}</b><span class="caption">${esc(f.file)} ${esc(f.where || "")}</span></li>`).join("");
  $("diff").innerHTML = `<h3>${esc(a.name)} (${when(a.created)}) → ${esc(b.name)} (${when(b.created)})</h3>
    <div class="delta"><span><b>${b.score - a.score >= 0 ? "+" : ""}${b.score - a.score}</b>score</span><span><b class="t-critical">${d.new.length}</b>new</span><span><b class="t-safe">${d.fixed.length}</b>fixed</span></div>
    ${d.new.length ? `<h3>New</h3><ul class="difflist">${list(d.new)}</ul>` : ""}
    ${d.fixed.length ? `<h3>Fixed</h3><ul class="difflist">${list(d.fixed)}</ul>` : ""}`;
  $("diff").hidden = false;
  $("diff").scrollIntoView({ behavior: "smooth" });
};

/* ------------------------------------------------------------ start */
enableScanTabs(false);
closeDetail();
loadStatus();
api("/api/scans").then((h) => { if (h.length) openScan(h[0].id, "scan"); }).catch(() => {});

/* ------------------------------------------------------------ fix with Claude */
// One code file, rewritten to quantum-safe cryptography by a sandboxed Claude session on the user's own login.
// Its steps appear as it works; the change then arrives as a diff, line by line, with its caveats.
const FX_ICON = { read: "file", search: "radar", fetch: "cloud", edit: "code", note: "sparkle", write: "check" };
function fixButton(file) {
  if (!state.scan?.fixable?.includes(file)) return "";
  const done = state.scan.fixes?.[file];
  const claude = state.status.claude || {};
  return `<div class="claudefix">${done ? `<span class="fixready">${icon("check")}Claude's fix is ready</span><button class="btn small" data-fix="${esc(file)}" data-show="1">${icon("code")}Show the change</button>`
    : `<button class="btn small claude" data-fix="${esc(file)}" ${claude.logged_in ? "" : "disabled"}>${icon("sparkle")}Fix with Claude</button>`}
    <span class="caption">${done ? `made in ${done.seconds} s · review it before applying` : claude.logged_in ? "sends this one file to Claude, on your own login" : "needs Claude Code, logged in"}</span></div>`;
}
document.addEventListener("click", (e) => {
  const b = e.target.closest?.("[data-fix]");
  if (b) { e.preventDefault(); e.stopPropagation(); openFix(b.dataset.fix, !b.dataset.show); }
});
$("fx-close").onclick = () => { $("fixsheet").hidden = true; fixRun.token++; };
$("fixsheet").onclick = (e) => { if (e.target === $("fixsheet")) $("fx-close").click(); };
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("fixsheet").hidden) $("fx-close").click(); });
$("export-fixes").onclick = () => { $("export-menu").hidden = true; download(`/api/scans/${state.scan.id}/fixes.patch`, "quantum-safe.patch"); };

const fixRun = { token: 0 };
const md = (text) => esc(text).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>");
const clip = (t, n = 6) => { const l = String(t || "").split("\n"); return l.length > n ? [...l.slice(0, n), `… ${l.length - n} more lines`].join("\n") : t; };
function fxStep(s) {
  const li = document.createElement("li");
  li.className = s.kind;
  li.innerHTML = `<span class="ic">${icon(FX_ICON[s.kind] || "sparkle")}</span><span class="t">${md(s.text)}</span>` +
    (s.kind === "edit" ? `<div class="mini">${s.old ? `<div class="del">${esc(clip(s.old))}</div>` : ""}<div class="add">${esc(clip(s.new))}</div></div>` : "");
  $("fx-steps").appendChild(li);
  li.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

async function openFix(file, start) {
  const token = ++fixRun.token;
  const algs = [...new Map(state.scan.findings.filter((f) => f.file === file && used(f) && f.tier !== "safe").map((f) => [algName(f), f])).values()];
  $("fx-file").textContent = file;
  $("fx-algs").innerHTML = algs.map((f) => `<span class="tag ${f.tier}">${esc(algName(f))}</span>`).join("");
  if ($("fx-steps").parentElement !== document.querySelector(".sheet-panel")) $("fx-result").before($("fx-steps"));
  $("fx-steps").innerHTML = ""; $("fx-result").hidden = true; $("fx-status").innerHTML = "";
  $("fixsheet").hidden = false;
  if (!start && state.scan.fixes?.[file]) return showFix(state.scan.fixes[file], false);
  const t0 = Date.now();
  $("fx-status").innerHTML = `<div class="fx-run"><span class="radar"></span><div><b>Claude is rewriting this file</b><span class="caption" id="fx-time">starting…</span></div></div>`;
  try {
    const { job } = await post("/api/fix", { scan: state.scan.id, file });
    let shown = 0;
    for (;;) {
      if (fixRun.token !== token) return;
      const j = await api(`/api/jobs/${job}?since=0`);
      for (const s of (j.steps || []).slice(shown)) fxStep(s);
      shown = Math.max(shown, (j.steps || []).length);
      if ($("fx-time")) $("fx-time").textContent = `${Math.round((Date.now() - t0) / 1000)} s · ${shown} step${shown === 1 ? "" : "s"}`;
      if (j.state === "error") throw new Error(j.error);
      if (j.state === "done") { state.scan.fixes = { ...(state.scan.fixes || {}), [file]: j.fix }; showFix(j.fix, true); break; }
      await new Promise((r) => setTimeout(r, 1000));
    }
  } catch (e) {
    $("fx-status").innerHTML = `<div class="fx-run"><div><b>Claude could not finish</b><span class="caption">${esc(e.message)}</span></div></div>`;
  }
  renderPlan(); renderOverview();
  if (state.selected) openDetail(state.selected);
}

function showFix(fix, animate) {
  const n = fix.notes || {};
  const lines = fix.diff.split("\n").filter((l, i, a) => l || i < a.length - 1);
  $("fx-status").innerHTML = `<div class="fx-run"><span style="color:var(--safe)">${icon("check")}</span><div><b>${lines.filter((l) => l.startsWith("+") && !l.startsWith("+++")).length} lines added, ${lines.filter((l) => l.startsWith("-") && !l.startsWith("---")).length} removed</b>
    <span class="caption">in ${fix.seconds} s · review before applying: Claude can be wrong</span></div></div>`;
  $("fx-result").innerHTML = `
    ${n.summary ? `<p class="fx-summary">${esc(n.summary)}</p>` : ""}
    <pre class="fx-diff">${lines.map((l, i) => `<span class="${l.startsWith("+++") || l.startsWith("---") ? "hd" : l.startsWith("@@") ? "at" : l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : ""}"
      style="animation-delay:${animate ? Math.min(i * 28, 2400) : 0}ms">${esc(l) || " "}</span>`).join("")}</pre>
    <div class="fx-notes">
      ${n.changes?.length ? `<div><h3>What changed</h3><ul>${n.changes.map((c) => `<li>${esc(c)}</li>`).join("")}</ul></div>` : ""}
      ${n.caveats?.length ? `<div class="caveats"><h3>Before you merge</h3><ul>${n.caveats.map((c) => `<li>${esc(c)}</li>`).join("")}</ul></div>` : ""}
      ${n.dependencies?.length ? `<div><h3>Dependencies</h3><div class="row">${n.dependencies.map((d) => `<span class="chip mono">${esc(d)}</span>`).join("")}</div></div>` : ""}
    </div>
    <div class="row">
      <button class="btn primary" id="fx-patch">${icon("download")}Download .patch</button>
      <button class="btn" id="fx-copy">${icon("copy")}Copy</button>
      <button class="btn" data-fix="${esc(fix.file)}">${icon("sparkle")}Fix again</button>
    </div>`;
  $("fx-result").hidden = false;
  // the result first; Claude's steps fold away under it
  const n_steps = $("fx-steps").children.length;
  if (n_steps) {
    const det = document.createElement("details");
    det.className = "fx-fold";
    det.innerHTML = `<summary>Claude's ${n_steps} steps</summary>`;
    det.appendChild($("fx-steps"));
    $("fx-result").appendChild(det);
  }
  document.querySelector(".sheet-panel").scrollTo({ top: 0, behavior: animate ? "smooth" : "auto" });
  $("fx-patch").onclick = () => download(`/api/scans/${state.scan.id}/fix.patch?file=${encodeURIComponent(fix.file)}`, "fix.patch");
  $("fx-copy").onclick = async () => { try { await navigator.clipboard.writeText(fix.diff); toast("Copied the patch"); } catch { toast("Copy is not available here"); } };
}
