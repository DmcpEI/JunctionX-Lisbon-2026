"use strict";
const $ = (id) => document.getElementById(id);
const icon = (name) => `<svg class="i"><use href="#i-${name}"/></svg>`;
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const store = { get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } },
                set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private window */ } } };
const fmt = (n) => n == null ? "—" : Math.round(n).toLocaleString("en-US").replace(/,/g, " ");
const dist = (m) => m == null ? "—" : m < 1000 ? `${Math.round(m)} m` : m < 100000 ? `${(m / 1000).toFixed(1)} km` : `${Math.round(m / 1000)} km`;
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const KIND = { agent: "Claude", text: "Text read", similar: "Looks like a located panorama", prior: "Fallback" };
const STAGE = { start: "Starting", text: "Reading signs and plates all around", scene: "Looking at the scene (local model)",
                prints: "Comparing with located panoramas", candidates: "Weighing the evidence", agent: "Claude is investigating" };
const STEP_ICON = { look: "eye", view: "search", geocode: "pin", near: "globe", sat: "sat", sun: "sun", search: "search",
                    fetch: "globe", note: "msg", write: "check", human: "msg" };

const state = { status: {}, cases: [], filter: store.get("filter", "solve"), set: store.get("set", ""), current: null,
                showKey: store.get("showKey", false), ask: store.get("ask", false), pinMode: false, queue: false };

function toast(message) {
  const t = $("toast");
  t.textContent = message;
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { t.hidden = true; }, 3600);
}

async function api(path, options = {}) {
  const write = options.method && options.method !== "GET";
  const res = await fetch(path, { ...options, headers: { ...(options.headers || {}), ...(write ? { "X-Marco": "1" } : {}) } });
  const data = res.headers.get("Content-Type")?.includes("json") ? await res.json() : await res.text();
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}
const post = (path, body = {}) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

async function waitJob(job) {
  for (;;) {
    const j = await api(`/api/jobs/${job}`);
    if (j.state !== "running") { if (j.state === "error") throw new Error(j.error); return j; }
    await sleep(1200);
  }
}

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
document.addEventListener("click", (e) => {
  if (!e.target.closest?.(".pop")) document.querySelectorAll(".pop").forEach((p) => { p.hidden = true; });
});
$("opt-key").checked = state.showKey;
$("opt-ask").checked = state.ask;
$("opt-key").onchange = () => { state.showKey = $("opt-key").checked; store.set("showKey", state.showKey); renderLibrary(); if (state.current) renderCase(); };
$("opt-ask").onchange = () => { state.ask = $("opt-ask").checked; store.set("ask", state.ask); if (state.current) renderCase(); };

function tab(name) {
  document.querySelectorAll(".tabs button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === name)));
  for (const id of ["library", "solve", "twins"]) $(id).hidden = id !== name;
  if (name === "library") loadLibrary();
  if (name === "twins") loadTwins();
  if (name === "solve") { map.invalidateSize(); viewer.draw(); }
}
document.querySelectorAll(".tabs button").forEach((b) => { b.onclick = () => tab(b.dataset.tab); });

async function loadStatus() {
  state.status = await api("/api/status");
  const s = state.status;
  $("pop-home").textContent = s.home;
  $("pop-model").textContent = s.scene_model || (s.ollama ? "gemma4:e4b not installed" : "Ollama not running (optional)");
  $("pop-claude").textContent = !s.claude.installed ? "Claude Code not installed (optional)" : !s.claude.logged_in ? "not logged in"
    : s.claude.method === "claude.ai" ? "your claude.ai subscription" : `logged in (${s.claude.method})`;
  $("junctionx").hidden = !s.junctionx;
}

/* ------------------------------------------------------------ library */
function setLabel(s) {
  const [kind, team] = s.split(":");
  const k = { warmup: "Warm-up", T2: "Training", run: "Scoring run" }[kind];
  return team ? `${k || kind} · ${team}` : s[0].toUpperCase() + s.slice(1);
}

function visible() {
  return state.cases.filter((c) => (state.filter === "all" || (state.filter === "known") === c.known)
                                   && (!state.set || c.sets.includes(state.set)));
}

async function loadLibrary() {
  state.cases = await api("/api/cases");
  renderLibrary();
  clearTimeout(loadLibrary.timer);
  if (state.cases.some((c) => c.busy) && !$("library").hidden) loadLibrary.timer = setTimeout(loadLibrary, 3000);
}

function renderLibrary() {
  const any = state.cases.length > 0;
  $("empty").hidden = any; $("lib").hidden = !any;
  if (!any) return;
  const sets = [...new Set(state.cases.flatMap((c) => c.sets))].sort((a, b) => setLabel(a).localeCompare(setLabel(b)));
  $("set-filter").innerHTML = `<option value="">All sets</option>` + sets.map((s) => `<option value="${esc(s)}" ${s === state.set ? "selected" : ""}>${esc(setLabel(s))}</option>`).join("");
  document.querySelectorAll("#filter button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.f === state.filter)));
  const shown = visible(), todo = shown.filter((c) => !c.known);
  const keyed = todo.filter((c) => c.score != null);
  const known = state.cases.filter((c) => c.known).length;
  $("lib-sub").textContent = `${state.cases.length} panoramas · ${known} located (they teach the solver) · ${state.cases.length - known} to solve`;
  $("totals").innerHTML = `
    <div class="card"><span class="caption">To solve (shown)</span><span class="big">${todo.length}</span></div>
    <div class="card"><span class="caption">Read by Claude</span><span class="big">${todo.filter((c) => c.has.agent).length}</span></div>
    <div class="card"><span class="caption">Expected score</span><span class="big">${fmt(todo.reduce((a, c) => a + c.expected, 0))}</span><span class="caption">what Marco believes its answers are worth</span></div>
    <div class="card"><span class="caption">Score from the answer key</span><span class="big">${state.showKey && keyed.length ? fmt(keyed.reduce((a, c) => a + c.score, 0)) : "—"}</span>
      <span class="caption">${state.showKey ? `${keyed.length} with a known location` : "hidden (Settings)"}</span></div>`;
  $("gallery").innerHTML = shown.map((c) => `
    <button class="pano" data-id="${esc(c.id)}">
      <div class="thumb"><img loading="lazy" src="/api/cases/${encodeURIComponent(c.id)}/thumb.jpg" alt="">
        <div class="over"><span class="chip">${c.urban ? "Urban" : "non-Urban"}</span>${c.special ? `<span class="chip">${icon("star")}×3</span>` : ""}</div></div>
      <div class="body">
        <span class="title">${esc(c.known && c.truth?.notes ? c.truth.notes : c.name)}</span>
        <div class="meta"><span>${esc(c.captured || "no date")}</span>
          <span class="dots" title="text · scene · look-alikes · Claude">${["text", "scene", "prints", "agent"].map((k) => `<i class="${k} ${c.has[k] ? "on" : ""}"></i>`).join("")}</span></div>
        <div class="meta">${c.busy ? `<span class="row"><span class="spin"></span>working…</span>` : c.known ? `<span>located</span>`
          : `<span>expected <b>${fmt(c.expected)}</b></span>`}
          ${state.showKey && c.score != null && !c.known ? `<span>key <b>${fmt(c.score)}</b> · ${dist(c.error_m)}</span>` : ""}</div>
      </div>
    </button>`).join("") || `<p class="caption">Nothing here yet.</p>`;
  document.querySelectorAll(".pano").forEach((b) => { b.onclick = () => openCase(b.dataset.id); });
}
document.querySelectorAll("#filter button").forEach((b) => { b.onclick = () => { state.filter = b.dataset.f; store.set("filter", state.filter); renderLibrary(); }; });
$("set-filter").onchange = () => { state.set = $("set-filter").value; store.set("set", state.set); renderLibrary(); };

async function upload(files) {
  let added = 0;
  for (const f of files) {
    try {
      toast(`Adding ${f.name}…`);
      await api("/api/cases", { method: "POST", headers: { "X-Name": encodeURIComponent(f.name) }, body: f });
      added++;
    } catch (e) { toast(`${f.name}: ${e.message}`); await sleep(1500); }
  }
  if (added) { toast(`${added} panorama${added > 1 ? "s" : ""} added`); state.filter = "solve"; }
  loadLibrary();
}
$("pick").onclick = $("add").onclick = () => $("file").click();
$("file").onchange = () => { upload([...$("file").files]); $("file").value = ""; };
for (const ev of ["dragover", "dragenter"]) document.addEventListener(ev, (e) => { e.preventDefault(); $("library").classList.add("over"); });
for (const ev of ["dragleave", "drop"]) document.addEventListener(ev, (e) => { e.preventDefault(); if (ev === "drop" || !e.relatedTarget) $("library").classList.remove("over"); });
document.addEventListener("drop", (e) => {
  const files = [...(e.dataTransfer?.files || [])].filter((f) => /\.jpe?g$/i.test(f.name));
  if (files.length) { tab("library"); upload(files); }
});
$("junctionx").onclick = async () => {
  $("junctionx").disabled = true;
  toast("Loading the JunctionX sets…");
  try { const r = await post("/api/import/junctionx"); toast(`${r.added} panoramas loaded`); } catch (e) { toast(e.message); }
  $("junctionx").disabled = false;
  loadLibrary();
};

// A small pool: at most `n` panoramas at a time, then the library refreshes.
async function pool(items, n, work, label) {
  if (state.queue) return toast("Already working through the library");
  state.queue = true;
  let done = 0, failed = 0;
  const next = async () => {
    while (items.length) {
      const c = items.shift();
      try { await work(c); } catch (e) { failed++; console.warn(c.id, e); }
      done++; toast(`${label}: ${done} done${failed ? `, ${failed} failed` : ""}, ${items.length} left`); loadLibrary();
    }
  };
  await Promise.all(Array.from({ length: n }, next));
  state.queue = false;
}
$("read-all").onclick = () => {
  const items = state.cases.filter((c) => !c.busy && !(c.has.text && c.has.prints));
  if (!items.length) return toast("Every panorama has been read");
  pool(items, 1, async (c) => waitJob((await post(`/api/cases/${encodeURIComponent(c.id)}/analyse`)).job), "Reading");
};
$("ask-all").onclick = () => {
  if (!state.status.claude?.logged_in) return toast("Claude Code is not installed or not logged in");
  const items = visible().filter((c) => !c.known && !c.busy && !c.has.agent);
  if (!items.length) return toast("Claude has read every panorama shown");
  pool(items, 3, async (c) => waitJob((await post(`/api/cases/${encodeURIComponent(c.id)}/agent`, { ask: false })).job), "Claude");
};

/* ------------------------------------------------------------ solve: viewer and map */
const viewer = new Viewer($("viewer"), $("gl"), placeMarkers);
$("zoom-in").onclick = () => viewer.look(viewer.yaw, viewer.pitch, viewer.fov / 1.4);
$("zoom-out").onclick = () => viewer.look(viewer.yaw, viewer.pitch, viewer.fov * 1.4);
$("look-reset").onclick = () => viewer.look(0, 0, 90);

function placeMarkers() {
  $("look").textContent = `yaw ${Math.round(viewer.yaw)}° · pitch ${Math.round(viewer.pitch)}° · fov ${Math.round(viewer.fov)}°`;
  const texts = state.current?.texts || [];
  $("markers").innerHTML = texts.filter((t) => t.conf >= 0.5).map((t) => {
    const p = viewer.ready && viewer.project(t.yaw, t.pitch);
    return p ? `<span class="marker" style="left:${p.x}px;top:${p.y - 6}px">${esc(t.text.slice(0, 28))}</span>` : "";
  }).join("");
}

const map = L.map("map", { zoomControl: true, worldCopyJump: true }).setView([39.5, -8], 6);
const layers = {
  Map: L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "© OpenStreetMap contributors" }),
  Satellite: L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
                         { maxZoom: 19, attribution: "Imagery © Esri, Maxar, Earthstar Geographics" }),
};
layers[store.get("layer", "Map")]?.addTo(map) || layers.Map.addTo(map);
L.control.layers(layers, null, { position: "topright" }).addTo(map);
map.on("baselayerchange", (e) => store.set("layer", e.name));
const drawn = L.layerGroup().addTo(map);
const answerIcon = L.divIcon({ className: "answer-icon", iconSize: [26, 34], iconAnchor: [13, 33],
  html: `<svg viewBox="0 0 26 34"><path d="M13 33S1 20.5 1 12.5a12 12 0 0 1 24 0C25 20.5 13 33 13 33z" fill="${css("--accent")}" stroke="#fff" stroke-width="1.6"/>
         <path d="M10.5 18h5l-1-8h-3z M10 8h6v2h-6z" fill="#fff"/></svg>` });

function drawMap(fit) {
  const c = state.current;
  drawn.clearLayers();
  if (!c) return;
  const pts = [];
  for (const k of c.candidates.filter((k) => k.p >= 0.005).sort((a, b) => a.p - b.p)) {
    L.circleMarker([k.lat, k.lon], { radius: 5 + 18 * Math.sqrt(k.p), color: "#fff", weight: 1.5, fillColor: css(`--${k.kind}`), fillOpacity: 0.85 })
      .bindTooltip(`${Math.round(k.p * 100)}% · ${esc(k.why.slice(0, 120))}`).addTo(drawn);
    if (k.p >= 0.03) pts.push([k.lat, k.lon]);
  }
  const a = [c.answer.lat, c.answer.lon];
  L.marker(a, { icon: answerIcon, zIndexOffset: 1000 }).bindTooltip(`Answer (${c.answer.source}), repeated in all 10 slots`).addTo(drawn);
  pts.push(a);
  if (c.pin) L.circleMarker([c.pin.lat, c.pin.lon], { radius: 7, color: "#fff", weight: 2, fillColor: css("--pin"), fillOpacity: 1 })
    .bindTooltip(`Your point${c.pin.name ? `: ${esc(c.pin.name)}` : ""} (×0.5)`).addTo(drawn);
  if (state.showKey && c.truth && !c.known) {
    const t = [c.truth.lat, c.truth.lon];
    L.polyline([a, t], { color: css("--good"), weight: 2, dashArray: "6 6" }).addTo(drawn);
    L.circleMarker(t, { radius: 8, color: "#fff", weight: 2, fillColor: css("--good"), fillOpacity: 1 })
      .bindTooltip(`True location: ${esc(c.truth.notes || "")} · ${dist(c.error_m)} from the answer`).addTo(drawn);
    pts.push(t);
  }
  if (c.known && c.truth) {
    L.circleMarker([c.truth.lat, c.truth.lon], { radius: 8, color: "#fff", weight: 2, fillColor: css("--good"), fillOpacity: 1 })
      .bindTooltip(`Located: ${esc(c.truth.notes || "")}`).addTo(drawn);
  }
  if (fit) {
    if (c.known && c.truth) map.setView([c.truth.lat, c.truth.lon], c.urban ? 17 : 13);
    else map.fitBounds(L.latLngBounds(pts).pad(0.25), { maxZoom: c.urban ? 17 : 13 });
  }
}

map.on("click", async (e) => {
  if (!state.pinMode || !state.current) return;
  setPinMode(false);
  await setPin(e.latlng.lat, e.latlng.lng, "a point placed on the map");
});
function setPinMode(on) {
  state.pinMode = on;
  $("pin-mode").setAttribute("aria-pressed", String(on));
  $("map").style.cursor = on ? "crosshair" : "";
}
$("pin-mode").onclick = () => setPinMode(!state.pinMode);
async function setPin(lat, lon, name) {
  try {
    await post(`/api/cases/${encodeURIComponent(state.current.id)}/pin`, { lat, lon, name });
    toast("Your point is the answer now: ×0.5 on this panorama");
    await refresh(true);
  } catch (e) { toast(e.message); }
}

let geoTimer;
$("geo-q").oninput = () => {
  clearTimeout(geoTimer);
  const q = $("geo-q").value.trim();
  if (q.length < 3) { $("geo-results").hidden = true; return; }
  geoTimer = setTimeout(async () => {
    const hits = await api(`/api/geocode?q=${encodeURIComponent(q)}`).catch(() => []);
    $("geo-results").innerHTML = hits.map((h, i) => `<li><button data-i="${i}">${esc(h.name)}</button></li>`).join("") || `<li class="caption" style="padding:6px 8px">No place found</li>`;
    $("geo-results").hidden = false;
    $("geo-results").querySelectorAll("button").forEach((b) => {
      const h = hits[+b.dataset.i];
      b.onmouseenter = () => map.setView([h.lat, h.lon], Math.max(map.getZoom(), 13));
      b.onclick = () => { $("geo-results").hidden = true; $("geo-q").value = ""; setPin(h.lat, h.lon, h.name); };
    });
  }, 400);
};

/* ------------------------------------------------------------ solve: the case */
async function openCase(id) {
  const btn = document.querySelector('.tabs [data-tab="solve"]');
  btn.disabled = false;
  tab("solve");
  setPinMode(false);
  state.current = await api(`/api/cases/${encodeURIComponent(id)}`);
  store.set("last", id);
  renderCase();
  drawMap(true);
  $("viewer-loading").hidden = false;
  viewer.look(0, 0, 90);
  try { await viewer.load(`/api/cases/${encodeURIComponent(id)}/pano.jpg`); } catch (e) { toast(`Could not show the panorama: ${e.message}`); }
  $("viewer-loading").hidden = true;
  placeMarkers();
  poll();
}

async function refresh(fit = false) {
  if (!state.current) return;
  state.current = await api(`/api/cases/${encodeURIComponent(state.current.id)}`);
  renderCase();
  drawMap(fit);
  placeMarkers();
}

async function poll() {
  clearTimeout(poll.timer);
  const id = state.current?.id;
  if (!state.current?.busy) return;
  const job = state.current.busy;
  poll.timer = setTimeout(async () => {
    if (state.current?.id !== id) return;
    const was = state.current.agent?.steps?.length;
    await refresh(false);
    if (!state.current.busy) {
      const j = await api(`/api/jobs/${job}`).catch(() => null);
      drawMap(true);
      if (j?.state === "error") toast(j.error);
    }
    if (state.current.agent?.steps?.length !== was) { const s = $("steps"); if (s) s.scrollTop = s.scrollHeight; }
    poll();
  }, 1500);
}

async function start(path, body) {
  try {
    const { job } = await post(path, body);
    state.current.busy = job;
    renderCase();
    poll();
  } catch (e) { toast(e.message); }
}

function renderCase() {
  const c = state.current;
  if (!c) return;
  const id = encodeURIComponent(c.id);
  const a = c.agent?.answer;
  const question = a?.question && !c.busy ? a.question : null;
  const h = c.help;
  const helpParts = [h.questions.length && `${h.questions.length} question${h.questions.length > 1 ? "s" : ""} ×0.95`,
                     h.cues.length && `${h.cues.length} cue${h.cues.length > 1 ? "s" : ""} ×0.8`, c.pin && "your point ×0.5"].filter(Boolean);
  const claude = state.status.claude || {};
  const canAsk = claude.installed && claude.logged_in;
  const sc = c.scene?.country || {};
  const texts = (c.texts || []).filter((t) => t.conf >= 0.5);
  const steps = c.agent?.steps || [];
  $("side").innerHTML = `
    <div class="side-head row between">
      <div style="min-width:0"><h2>${esc(c.known && c.truth?.notes ? c.truth.notes : c.name)}</h2>
        <span class="caption">${esc(c.name)} · ${esc(c.captured || "no capture time in the name")}</span></div>
      <button class="icon-btn" id="del" aria-label="Remove from the library" title="Remove from the library">${icon("trash")}</button>
    </div>
    <div class="row">
      <div class="seg small" role="group" aria-label="Label">
        <button aria-pressed="${c.urban}" data-urban="1">Urban</button><button aria-pressed="${!c.urban}" data-urban="0">non-Urban</button></div>
      <button class="chip ${c.special ? "special" : ""}" id="special" style="cursor:pointer">${icon("star")}${c.special ? "Special One ×3" : "Mark Special One"}</button>
      ${c.sets.map((s) => `<span class="chip">${esc(setLabel(s))}</span>`).join("")}
    </div>
    ${c.known ? `<div class="block"><h3>${icon("flag")}Located</h3><p class="caption">${esc(c.truth?.notes || "")} · ${c.truth?.lat.toFixed(5)}, ${c.truth?.lon.toFixed(5)}.
      Marco uses it as a known place: as a fallback position and to recognise look-alikes.</p></div>` : `
    <div class="block">
      <div class="scorecard">
        <div><span class="caption">Expected score</span><div class="big">${fmt(c.expected)}</div>
          <span class="caption">${Math.round(c.confidence * 100)}% of the evidence within ${c.urban ? "100 m" : "10 km"}</span></div>
        <div>${state.showKey && c.score != null ? `<span class="caption">Answer key</span><div class="big truth">${fmt(c.score)}</div>
          <span class="caption">${dist(c.error_m)} off · ${esc(c.truth.notes || "")}</span>` : `<span class="caption">Answer</span>
          <div class="mono" style="font-size:13px;margin-top:4px">${c.answer.lat.toFixed(5)}, ${c.answer.lon.toFixed(5)}</div>
          <span class="caption">${esc(c.answer.source)}, in all 10 slots</span>`}</div>
      </div>
      <span class="factor">${helpParts.length ? `Help used: ${helpParts.join(" · ")} → ×${c.factor.toFixed(3)}` : "No human help used (×1)"}
        ${c.answer.source !== "solver" ? ` · <button class="link" id="undo">${c.pin ? "remove your point" : "back to Marco's pick"}</button>` : ""}</span>
    </div>`}
    <div class="block">
      <h3>${icon("sparkle")}Investigate</h3>
      ${c.busy ? `<div class="busyline"><span class="spin"></span>${esc(STAGE[c.stage] || "Working…")}</div>` : `
      <div class="row">
        <button class="btn" id="analyse" ${c.has?.text && c.has?.prints ? "disabled" : ""}>${icon("text")}${c.has?.text && c.has?.prints ? "Read" : "Read the panorama"}</button>
        <button class="btn agent" id="agent" ${canAsk ? "" : "disabled"}>${icon("sparkle")}${a ? "Ask Claude again" : "Ask Claude"}</button>
      </div>
      <span class="caption">${!claude.installed ? "Install Claude Code to let Claude investigate." : !claude.logged_in ? "Run <code>claude</code> once in a terminal to log in."
        : `Runs on your Claude login${claude.method === "claude.ai" ? " (subscription: no per-use cost)" : ""}. ${state.ask ? "It may ask you multiple-choice questions (×0.95 each)." : "Questions are off (Settings)."}`}</span>`}
    </div>
    ${question ? `<div class="block question"><h3>${icon("msg")}Claude asks <span class="caption">answering costs ×0.95</span></h3>
      <p>${esc(question.text)}</p>
      <div class="options">${question.options.map((o, i) => `<button data-opt="${i}">${esc(o)}</button>`).join("")}</div></div>` : ""}
    ${a || steps.length ? `<div class="block"><h3>${icon("sparkle")}Claude's investigation <span class="caption">${a?.seconds ? `${a.seconds} s` : ""}</span></h3>
      ${a?.summary ? `<p class="summary">${esc(a.summary)}</p>` : ""}
      <details ${c.busy ? "open" : ""}><summary>${steps.length} steps</summary>
        <ul class="steps" id="steps">${steps.map((s) => `<li class="${s.kind}">${icon(STEP_ICON[s.kind] || "msg")}<span class="t">${esc(s.text)}</span>
          ${s.image ? `<img loading="lazy" src="/api/cases/${id}/file?path=${encodeURIComponent(s.image)}" alt="">` : ""}</li>`).join("")}</ul></details>
      ${!c.busy && a ? `<label class="field caption" for="cue">Give Claude a cue (×0.8). Up to 1000 characters; the rules forbid naming or hinting at the place.</label>
        <textarea id="cue" maxlength="1000" placeholder="e.g. Look at the shape of the chimneys behind the church."></textarea>
        <div class="row"><button class="btn small" id="send-cue">${icon("msg")}Send cue ×0.8</button></div>` : ""}
    </div>` : ""}
    <div class="block"><h3>${icon("pin")}Candidates <span class="caption">${esc(c.prior)} as fallback</span></h3>
      <ul class="cands">${c.candidates.slice().sort((x, y) => y.p - x.p).slice(0, 12).map((k, i) => `
        <li data-i="${i}" data-lat="${k.lat}" data-lon="${k.lon}"><i class="sw ${k.kind}"></i>
          <span class="why">${esc(k.kind === "prior" ? `${KIND.prior}: ${k.lat.toFixed(3)}, ${k.lon.toFixed(3)}` : k.why)}</span><span class="p">${(k.p * 100).toFixed(k.p < 0.1 ? 1 : 0)}%</span>
          <span class="bar"><i style="width:${Math.max(2, k.p * 100)}%;background:var(--${k.kind})"></i></span>
          ${!c.known ? `<button class="link use" data-lat="${k.lat}" data-lon="${k.lon}">Use as the answer</button>` : ""}</li>`).join("")}</ul>
      <div class="legend"><span><i class="agent"></i>Claude</span><span><i class="text"></i>text</span><span><i class="similar"></i>look-alike</span><span><i class="prior"></i>fallback</span><span><i class="pin"></i>yours</span>${state.showKey ? `<span><i class="truth"></i>truth</span>` : ""}</div>
    </div>
    ${texts.length ? `<div class="block"><h3>${icon("text")}Text read on this Mac <span class="caption">click to look</span></h3>
      <div class="texts">${texts.map((t) => `<button data-yaw="${t.yaw}" data-pitch="${t.pitch}">${esc(t.text)}<span class="caption">${Math.round(t.conf * 100)}%</span></button>`).join("")}</div></div>` : ""}
    ${c.scene ? `<div class="block"><h3>${icon("eye")}Scene (local model)</h3>
      <div class="countries">${Object.entries(sc).sort((x, y) => y[1] - x[1]).map(([k, v]) => `<div><span>${esc({ PT: "Portugal", ES: "Spain", FR: "France" }[k] || k)}</span>
        <span class="bar"><i style="width:${v * 100}%"></i></span><span class="caption num">${Math.round(v * 100)}%</span></div>`).join("")}</div>
      <details><summary>What it noticed</summary><ul class="obs">${(c.scene.observations || []).map((o) => `<li>${esc(o)}</li>`).join("")}</ul></details></div>` : ""}
    ${c.near?.length ? `<div class="block"><h3>${icon("twins")}Closest located panoramas <span class="caption">lower = more alike</span></h3>
      <div class="near">${c.near.map((n) => `<button data-id="${esc(n.id)}"><img loading="lazy" src="/api/cases/${encodeURIComponent(n.id)}/thumb.jpg" alt="">
        <span>${esc(n.notes || n.id)} · ${n.distance.toFixed(2)}</span></button>`).join("")}</div></div>` : ""}
    <div class="row"><a class="link" href="/api/cases/${id}/log.json" download>${icon("download")}Interaction log (JSON)</a></div>`;

  const s = $("side");
  s.querySelectorAll("[data-urban]").forEach((b) => { b.onclick = () => change({ urban: b.dataset.urban === "1" }); });
  $("special").onclick = () => change({ special: !c.special });
  $("del").onclick = async () => {
    if (!confirm(`Remove ${c.name} from the library? ${c.path?.includes("/cases/") ? "Its copy is deleted." : "The original file stays where it is."}`)) return;
    try { await api(`/api/cases/${id}`, { method: "DELETE" }); state.current = null; tab("library"); } catch (e) { toast(e.message); }
  };
  $("undo")?.addEventListener("click", async () => {
    if (c.pin) await api(`/api/cases/${id}/pin`, { method: "DELETE" }).catch((e) => toast(e.message));
    else await change({ choice: null });
    refresh(true);
  });
  $("analyse")?.addEventListener("click", () => start(`/api/cases/${id}/analyse`));
  $("agent")?.addEventListener("click", () => start(`/api/cases/${id}/agent`, { ask: state.ask }));
  s.querySelectorAll("[data-opt]").forEach((b) => { b.onclick = () => start(`/api/cases/${id}/reply`, { answer: question.options[+b.dataset.opt] }); });
  $("send-cue")?.addEventListener("click", () => {
    const cue = $("cue").value.trim();
    if (!cue) return toast("Write the cue first");
    start(`/api/cases/${id}/reply`, { cue });
  });
  s.querySelectorAll(".cands li").forEach((li) => { li.onclick = (e) => { if (!e.target.closest(".use")) map.setView([+li.dataset.lat, +li.dataset.lon], Math.max(map.getZoom(), c.urban ? 16 : 11)); }; });
  s.querySelectorAll(".use").forEach((b) => { b.onclick = () => change({ choice: [+b.dataset.lat, +b.dataset.lon] }).then(() => refresh(false)); });
  s.querySelectorAll(".texts button").forEach((b) => { b.onclick = () => viewer.look(+b.dataset.yaw, +b.dataset.pitch, 30); });
  s.querySelectorAll(".near button").forEach((b) => { b.onclick = () => openCase(b.dataset.id); });
  s.querySelectorAll(".steps img").forEach((img) => { img.onclick = () => { $("lightbox").querySelector("img").src = img.src; $("lightbox").hidden = false; }; });
}
$("lightbox").onclick = () => { $("lightbox").hidden = true; };

async function change(body) {
  try { await post(`/api/cases/${encodeURIComponent(state.current.id)}`, body); await refresh(false); } catch (e) { toast(e.message); }
}

/* ------------------------------------------------------------ look-alikes */
let twinsMap, twinsLayer;
async function loadTwins() {
  const pairs = await api("/api/twins");
  if (!twinsMap) {
    twinsMap = L.map("twins-map").setView([40, -5], 5);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "© OpenStreetMap contributors" }).addTo(twinsMap);
    twinsLayer = L.layerGroup().addTo(twinsMap);
  }
  setTimeout(() => twinsMap.invalidateSize(), 50);
  twinsLayer.clearLayers();
  const lines = pairs.map((p) => L.polyline([[p.a.lat, p.a.lon], [p.b.lat, p.b.lon]], { color: css("--accent"), weight: 2, opacity: 0.5 }).addTo(twinsLayer));
  if (pairs.length) twinsMap.fitBounds(L.latLngBounds(pairs.flatMap((p) => [[p.a.lat, p.a.lon], [p.b.lat, p.b.lon]])).pad(0.1));
  const side = (s) => `<figure><img loading="lazy" src="/api/cases/${encodeURIComponent(s.id)}/thumb.jpg" alt=""><b>${esc(s.notes || s.name)}</b>
    <span>${s.urban ? "Urban" : "non-Urban"} · ${s.lat.toFixed(3)}, ${s.lon.toFixed(3)}</span></figure>`;
  $("twins-list").innerHTML = pairs.length ? pairs.map((p, i) => `<div class="twin" data-i="${i}"><span class="gap">${p.km} km apart · look-alike distance ${p.distance.toFixed(2)}</span>${side(p.a)}${side(p.b)}</div>`).join("")
    : `<p class="caption">Located panoramas appear here once they have been read (Library → Read all unread).</p>`;
  document.querySelectorAll(".twin").forEach((el) => {
    el.onclick = () => {
      document.querySelectorAll(".twin").forEach((t) => t.classList.toggle("sel", t === el));
      lines.forEach((l, i) => l.setStyle({ opacity: i === +el.dataset.i ? 1 : 0.15, weight: i === +el.dataset.i ? 4 : 2 }));
      twinsMap.fitBounds(lines[+el.dataset.i].getBounds().pad(0.3));
      window.scrollTo({ top: 0, behavior: "smooth" });
    };
  });
}

/* ------------------------------------------------------------ start */
(async () => {
  try { await loadStatus(); } catch (e) { toast(`Marco's server is not answering: ${e.message}`); }
  await loadLibrary();
})();

// Downloads: in the Mac app a native "Save as"; in a browser the link works as is.
document.addEventListener("click", async (e) => {
  const a = e.target.closest?.("a[download]");
  if (!a || !window.pywebview?.api?.save) return;
  e.preventDefault();
  const res = await fetch(a.href);
  if (!res.ok) return toast("Export failed");
  const name = (res.headers.get("Content-Disposition") || "").match(/filename="([^"]+)"/)?.[1] || "marco-export";
  const blob = await res.blob();
  const b64 = await new Promise((r) => { const fr = new FileReader(); fr.onload = () => r(fr.result.split(",")[1]); fr.readAsDataURL(blob); });
  const saved = await window.pywebview.api.save(name, b64);
  if (saved) toast(`Saved ${saved}`);
});
