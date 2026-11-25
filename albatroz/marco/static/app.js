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
const enc = encodeURIComponent;

const STEP_ICON = { look: "eye", view: "zoom", zoom: "zoom", geocode: "search", find: "search", near: "map", sat: "sat",
                    sun: "sun", search: "globe", fetch: "globe", note: "msg", write: "check", human: "user" };
const STAGE = { start: "Starting", text: "Reading the text in the photo", scene: "Looking at the scene", prints: "Comparing with known places",
                candidates: "Weighing the evidence", agent: "Claude is investigating" };

const state = { status: {}, settings: {}, cases: [], current: null, filter: store.get("filter", "all"), set: store.get("set", ""),
                showKey: store.get("showKey", false), ask: store.get("ask", false), auto: store.get("auto", true), pinMode: false, queue: false };

function toast(message, ms = 3600) {
  const t = $("toast");
  t.textContent = message;
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { t.hidden = true; }, ms);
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

/* ------------------------------------------------------------ header, settings */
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
  if (!e.target.closest?.(".menu")) document.querySelectorAll(".menu[open]").forEach((m) => m.removeAttribute("open"));
});
$("opt-key").checked = state.showKey;
$("opt-ask").checked = state.ask;
$("opt-auto").checked = state.auto;
$("opt-key").onchange = () => { state.showKey = $("opt-key").checked; store.set("showKey", state.showKey); renderHistory(); if (state.current) { renderCase(); drawMap(false); } };
$("opt-ask").onchange = () => { state.ask = $("opt-ask").checked; store.set("ask", state.ask); };
$("opt-auto").onchange = () => { state.auto = $("opt-auto").checked; store.set("auto", state.auto); };
$("opt-autoread").onchange = () => saveSettings({ auto_read: $("opt-autoread").checked });

async function loadStatus() {
  state.status = await api("/api/status");
  const s = state.status;
  $("pop-home").textContent = s.home;
  $("pop-claude").textContent = !s.claude.installed ? "Claude Code not installed" : !s.claude.logged_in ? "not logged in"
    : s.claude.method === "claude.ai" ? "your claude.ai subscription" : `logged in (${s.claude.method})`;
  $("junctionx").hidden = !s.junctionx;
  renderSettings(await api("/api/settings"));
}
function renderSettings(s) {
  state.settings = s;
  $("watch-state").textContent = s.watch ? `Watching ${s.watch}: new photos there are added by themselves.` : "Not watching a folder.";
  $("watch-stop").hidden = !s.watch;
  $("opt-autoread").checked = !!s.auto_read;
}
async function saveSettings(body) { try { renderSettings(await post("/api/settings", body)); } catch (e) { toast(e.message); } }
$("watch-pick").onclick = async () => {
  const path = window.pywebview?.api?.pick_folder ? await window.pywebview.api.pick_folder()
    : prompt("Folder to watch (full path), e.g. ~/Pictures/Marco");
  if (path) saveSettings({ watch: path });
};
$("watch-stop").onclick = () => saveSettings({ watch: null });
$("junctionx").onclick = async () => {
  $("junctionx").disabled = true;
  toast("Loading the challenge panoramas…");
  try { const r = await post("/api/import/junctionx"); toast(`${r.added} panoramas loaded into History`); } catch (e) { toast(e.message); }
  $("junctionx").disabled = false;
  await loadCases();
  tab("history");
};

function tab(name) {
  document.querySelectorAll(".tabs button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === name)));
  $("home").hidden = !(name === "investigate" && !state.current);
  $("case").hidden = !(name === "investigate" && state.current);
  $("history").hidden = name !== "history";
  $("twins").hidden = name !== "twins";
  if (name === "history") loadCases();
  if (name === "twins") loadTwins();
  if (name === "investigate" && state.current) { map.invalidateSize(); viewer().draw(); }
  if (name === "investigate" && !state.current) renderHome();
}
document.querySelectorAll(".tabs button").forEach((b) => { b.onclick = () => (b.dataset.tab === "investigate" && state.current && $("case").hidden === false ? closeCase() : tab(b.dataset.tab)); });
document.addEventListener("click", (e) => { const g = e.target.closest?.("[data-goto]"); if (g) tab(g.dataset.goto); });
function closeCase() { stopPlayer(); state.current = null; history.replaceState(null, "", "#"); tab("investigate"); }

/* ------------------------------------------------------------ adding photos */
async function added(ids) {
  if (!ids.length) return;
  await loadCases();
  if (ids.length === 1) {
    await openCase(ids[0]);
    if (state.auto && state.status.claude?.logged_in && state.current.mode === "open" && !state.current.agent?.answer) investigate();
  } else { toast(`${ids.length} photos added to History`); tab("history"); }
}

async function upload(files) {
  const ids = [];
  for (const f of files) {
    try {
      toast(`Adding ${f.name || "the pasted image"}…`);
      ids.push((await api("/api/cases", { method: "POST", headers: { "X-Name": enc(f.name || "pasted.png") }, body: f })).id);
    } catch (e) { toast(`${f.name}: ${e.message}`); await sleep(1500); }
  }
  await added(ids);
}
async function importUrl(url) {
  toast("Fetching the image…", 20000);
  try { const r = await post("/api/import/url", { url }); toast("Added"); await added([r.id]); } catch (e) { toast(e.message); }
}
async function pick() {
  if (window.pywebview?.api?.pick_files) {  // the Mac app: the native picker, with the Photos library in its sidebar
    const paths = await window.pywebview.api.pick_files();
    if (paths?.length) {
      toast("Adding…");
      try { await added((await post("/api/import/paths", { paths })).ids); } catch (e) { toast(e.message); }
    }
  } else $("file").click();
}
$("pick").onclick = $("add").onclick = pick;
$("file").onchange = () => { upload([...$("file").files]); $("file").value = ""; };
$("link-form").onsubmit = (e) => { e.preventDefault(); const u = $("link").value.trim(); if (u) { $("link").value = ""; importUrl(u); } };
let dragDepth = 0;
document.addEventListener("dragenter", (e) => { if ([...(e.dataTransfer?.types || [])].includes("Files")) { dragDepth++; $("dropveil").hidden = false; } });
document.addEventListener("dragleave", () => { if (--dragDepth <= 0) { dragDepth = 0; $("dropveil").hidden = true; } });
document.addEventListener("dragover", (e) => e.preventDefault());
document.addEventListener("drop", (e) => {
  e.preventDefault();
  dragDepth = 0; $("dropveil").hidden = true;
  const files = [...(e.dataTransfer?.files || [])].filter((f) => /^image\//.test(f.type) || /\.(jpe?g|png|heic|heif|webp|tiff?)$/i.test(f.name));
  if (files.length) upload(files);
  else { const url = e.dataTransfer?.getData("text/uri-list") || e.dataTransfer?.getData("text/plain"); if (/^https?:\/\//.test(url || "")) importUrl(url.trim()); }
});
document.addEventListener("paste", (e) => {
  if (e.target.closest?.("input, textarea")) return;
  const files = [...(e.clipboardData?.files || [])].filter((f) => /^image\//.test(f.type));
  if (files.length) { e.preventDefault(); return upload(files); }
  const text = e.clipboardData?.getData("text/plain")?.trim();
  if (/^https?:\/\/\S+$/.test(text || "")) { e.preventDefault(); importUrl(text); }
});

/* ------------------------------------------------------------ home and history */
async function loadCases() {
  state.cases = await api("/api/cases");
  document.querySelector('[data-tab="twins"]').hidden = state.cases.filter((c) => c.truth).length < 4;
  renderHome();
  renderHistory();
  clearTimeout(loadCases.timer);
  if (state.cases.some((c) => c.busy) && !$("history").hidden) loadCases.timer = setTimeout(loadCases, 3000);
}

const title = (c) => (c.mode === "open" && c.place) || (c.known && c.truth?.notes) || c.name;
function badge(c) {
  if (c.busy) return `<span class="tag busy"><span class="spin"></span>working</span>`;
  if (c.mode === "challenge") return c.known ? `<span class="tag">training</span>` : `<span class="tag">challenge</span>`;
  if (c.known) return `<span class="tag good">${icon("check")}confirmed</span>`;
  if (c.check?.verdict === "disagrees") return `<span class="tag warn">${icon("alert")}GPS disagrees</span>`;
  if (c.has.agent) return `<span class="tag accent">located</span>`;
  if (c.gps) return `<span class="tag">has GPS</span>`;
  return `<span class="tag">not located</span>`;
}
function card(c) {
  return `<button class="pano" data-id="${esc(c.id)}">
    <div class="thumb"><img loading="lazy" src="/api/cases/${enc(c.id)}/thumb.jpg" alt="">
      <div class="over">${c.kind === "pano" ? `<span class="chip">360º</span>` : ""}${c.special ? `<span class="chip">${icon("star")}×3</span>` : ""}</div></div>
    <div class="body"><span class="title">${esc(title(c))}</span>
      <div class="meta"><span>${esc((c.captured || c.added || "").slice(0, 10))}</span>${badge(c)}</div>
      ${c.mode === "challenge" && !c.known ? `<div class="meta"><span>expected <b>${fmt(c.expected)}</b></span>
        ${state.showKey && c.score != null ? `<span>key <b>${fmt(c.score)}</b> · ${dist(c.error_m)}</span>` : ""}</div>` : ""}
    </div></button>`;
}
function bindCards(root) { root.querySelectorAll(".pano").forEach((b) => { b.onclick = () => openCase(b.dataset.id); }); }

function renderHome() {
  const recent = state.cases.filter((c) => c.mode === "open").sort((a, b) => (b.added || "").localeCompare(a.added || "")).slice(0, 6);
  $("recent-wrap").hidden = !recent.length;
  $("recent").innerHTML = recent.map(card).join("");
  bindCards($("recent"));
}

function setLabel(s) {
  const [kind, team] = s.split(":");
  const k = { warmup: "Warm-up", T2: "Training", run: "Scoring run" }[kind];
  return team ? `${k || kind} · ${team}` : s[0].toUpperCase() + s.slice(1);
}
function renderHistory() {
  const challenge = state.cases.some((c) => c.mode === "challenge");
  const sets = [...new Set(state.cases.flatMap((c) => c.sets))].sort((a, b) => setLabel(a).localeCompare(setLabel(b)));
  $("set-filter").hidden = !sets.length;
  $("set-filter").innerHTML = `<option value="">Everything</option>` + sets.map((s) => `<option value="${esc(s)}" ${s === state.set ? "selected" : ""}>${esc(setLabel(s))}</option>`).join("");
  ["read-all", "ask-all", "csv"].forEach((id) => { $(id).hidden = !challenge; });
  document.querySelectorAll("#filter button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.f === state.filter)));
  const shown = state.cases.filter((c) => (state.filter === "all" || (state.filter === "known") === c.known) && (!state.set || c.sets.includes(state.set)))
    .sort((a, b) => (b.added || "").localeCompare(a.added || ""));
  $("lib-sub").textContent = `${state.cases.length} photos · ${state.cases.filter((c) => c.known).length} confirmed`;
  const run = shown.filter((c) => c.mode === "challenge" && !c.known);
  $("totals").hidden = !run.length;
  const keyed = run.filter((c) => c.score != null);
  $("totals").innerHTML = run.length ? `
    <div class="card"><span class="caption">Challenge panoramas to solve</span><span class="big">${run.length}</span></div>
    <div class="card"><span class="caption">Investigated by Claude</span><span class="big">${run.filter((c) => c.has.agent).length}</span></div>
    <div class="card"><span class="caption">Expected score</span><span class="big">${fmt(run.reduce((a, c) => a + c.expected, 0))}</span></div>
    <div class="card"><span class="caption">Answer-key score</span><span class="big">${state.showKey && keyed.length ? fmt(keyed.reduce((a, c) => a + c.score, 0)) : "—"}</span>
      <span class="caption">${state.showKey ? `${keyed.length} with a known location` : "hidden (Settings)"}</span></div>` : "";
  $("gallery").innerHTML = shown.map(card).join("") || `<p class="caption">Nothing here yet.</p>`;
  bindCards($("gallery"));
}
document.querySelectorAll("#filter button").forEach((b) => { b.onclick = () => { state.filter = b.dataset.f; store.set("filter", state.filter); renderHistory(); }; });
$("set-filter").onchange = () => { state.set = $("set-filter").value; store.set("set", state.set); renderHistory(); };

async function pool(items, n, work, label) {
  if (state.queue) return toast("Already working through the list");
  state.queue = true;
  let done = 0, failed = 0;
  const next = async () => {
    while (items.length) {
      const c = items.shift();
      try { await work(c); } catch (e) { failed++; console.warn(c.id, e); }
      done++; toast(`${label}: ${done} done${failed ? `, ${failed} failed` : ""}, ${items.length} left`); loadCases();
    }
  };
  await Promise.all(Array.from({ length: n }, next));
  state.queue = false;
}
$("read-all").onclick = () => {
  const items = state.cases.filter((c) => !c.busy && !(c.has.text && c.has.prints));
  if (!items.length) return toast("Everything has been read");
  pool(items, 1, async (c) => waitJob((await post(`/api/cases/${enc(c.id)}/analyse`)).job), "Reading");
};
$("ask-all").onclick = () => {
  if (!state.status.claude?.logged_in) return toast("Claude Code is not installed or not logged in");
  const items = state.cases.filter((c) => !c.known && !c.busy && !c.has.agent && (!state.set || c.sets.includes(state.set)));
  if (!items.length) return toast("Claude has investigated everything shown");
  pool(items, 3, async (c) => waitJob((await post(`/api/cases/${enc(c.id)}/agent`, { ask: false })).job), "Investigations");
};

/* ------------------------------------------------------------ viewers and map */
const pano = new Viewer($("viewer"), $("gl"), placeMarkers);
const flat = new FlatViewer($("viewer"), $("flat"), placeMarkers);
const viewer = () => (state.current?.kind === "photo" ? flat : pano);
$("zoom-in").onclick = () => { const v = viewer(); v === pano ? v.look(v.yaw, v.pitch, v.fov / 1.4) : v.look(v.x, v.y, v.zoom * 1.4); };
$("zoom-out").onclick = () => { const v = viewer(); v === pano ? v.look(v.yaw, v.pitch, v.fov * 1.4) : v.look(v.x, v.y, v.zoom / 1.4); };
$("look-reset").onclick = () => viewer().reset(600);

function placeMarkers(v) {
  if (v !== viewer()) return;
  $("look").textContent = v.label();
  const texts = (state.current?.texts || []).filter((t) => t.conf >= 0.5).sort((a, b) => b.conf - a.conf || b.text.length - a.text.length);
  const placed = [];  // the most legible label wins where several would overlap
  $("markers").innerHTML = texts.map((t) => {
    const p = v.ready && v.at(t);
    if (!p || placed.some((q) => Math.abs(q.x - p.x) < 90 && Math.abs(q.y - p.y) < 26)) return "";
    placed.push(p);
    return `<span class="marker" style="left:${p.x}px;top:${p.y - 6}px">${esc(t.text.slice(0, 28))}</span>`;
  }).join("");
}

const map = L.map("map", { zoomControl: true, worldCopyJump: true }).setView([30, 0], 2);
const layers = {
  Map: L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "© OpenStreetMap contributors" }),
  Satellite: L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
                         { maxZoom: 19, attribution: "Imagery © Esri, Maxar, Earthstar Geographics" }),
};
let baseLayer = store.get("layer", "Map") in layers ? store.get("layer", "Map") : "Map";
layers[baseLayer].addTo(map);
L.control.layers(layers, null, { position: "topright" }).addTo(map);
map.on("baselayerchange", (e) => { if (!player.playing) { baseLayer = e.name; store.set("layer", e.name); } });
function useLayer(name) { for (const [k, l] of Object.entries(layers)) { if (k === name) { if (!map.hasLayer(l)) l.addTo(map); } else if (map.hasLayer(l)) map.removeLayer(l); } }
const drawn = L.layerGroup().addTo(map);
const fx = L.layerGroup().addTo(map);
const pin = (cls) => L.divIcon({ className: `mk ${cls}`, iconSize: [26, 34], iconAnchor: [13, 33],
  html: `<svg viewBox="0 0 26 34"><path d="M13 33S1 20.5 1 12.5a12 12 0 0 1 24 0C25 20.5 13 33 13 33z"/><path class="in" d="M10.5 18h5l-1-8h-3z M10 8h6v2h-6z"/></svg>` });
const dot = (cls, size) => L.divIcon({ className: `mk dotmk ${cls}`, iconSize: [size, size], iconAnchor: [size / 2, size / 2], html: "<i></i>" });

function drawMap(fit, animate = false) {
  const c = state.current;
  drawn.clearLayers();
  if (!c) return;
  const pts = [];
  const cands = c.candidates.filter((k) => k.p >= 0.005 && !(c.mode === "challenge" && k.kind === "prior" && c.candidates.length > 30));
  cands.sort((a, b) => a.p - b.p).forEach((k, i) => {
    const size = Math.round(10 + 26 * Math.sqrt(k.p));
    L.marker([k.lat, k.lon], { icon: dot(`${k.kind}${animate ? " drop" : ""}`, size), zIndexOffset: i })
      .bindTooltip(`${Math.round(k.p * 100)}% · ${esc(k.why.slice(0, 140))}`).addTo(drawn);
    if (k.p >= 0.03) pts.push([k.lat, k.lon]);
  });
  const g = c.meta?.gps;
  if (g) { L.marker(g, { icon: pin("gps"), zIndexOffset: 900 }).bindTooltip("Where the photo's own GPS says it was taken").addTo(drawn); pts.push(g); }
  if (c.answer) {
    const a = [c.answer.lat, c.answer.lon];
    L.marker(a, { icon: pin(`answer${animate ? " drop" : ""}`), zIndexOffset: 1000 }).bindTooltip(`Answer (${esc(c.answer.source)})`).addTo(drawn);
    pts.push(a);
    if (state.showKey && c.truth && !c.known && c.mode === "challenge") {
      const t = [c.truth.lat, c.truth.lon];
      L.polyline([a, t], { color: css("--good"), weight: 2, dashArray: "6 6" }).addTo(drawn);
      L.marker(t, { icon: dot("truth", 16) }).bindTooltip(`True location: ${esc(c.truth.notes || "")} · ${dist(c.error_m)} from the answer`).addTo(drawn);
      pts.push(t);
    }
  }
  if (c.pin) L.marker([c.pin.lat, c.pin.lon], { icon: dot("pin", 16) }).bindTooltip(`Your point${c.pin.name ? `: ${esc(c.pin.name)}` : ""}`).addTo(drawn);
  if (fit && pts.length) {
    const b = L.latLngBounds(pts).pad(0.3), opts = { maxZoom: c.urban === false && c.mode === "challenge" ? 13 : 16 };
    animate ? map.flyToBounds(b, { ...opts, duration: 1.2 }) : map.fitBounds(b, opts);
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
    await post(`/api/cases/${enc(state.current.id)}/pin`, { lat, lon, name });
    toast(state.current.mode === "challenge" ? "Your point is the answer now: ×0.5 on this panorama" : "Your point is the answer now");
    await refresh(true);
  } catch (e) { toast(e.message); }
}
let geoTimer;
$("geo-q").oninput = () => {
  clearTimeout(geoTimer);
  const q = $("geo-q").value.trim();
  if (q.length < 3) { $("geo-results").hidden = true; return; }
  geoTimer = setTimeout(async () => {
    const hits = await api(`/api/geocode?q=${enc(q)}`).catch(() => []);
    $("geo-results").innerHTML = hits.map((h, i) => `<li><button data-i="${i}">${esc(h.name)}</button></li>`).join("") || `<li class="caption" style="padding:6px 8px">No place found</li>`;
    $("geo-results").hidden = false;
    $("geo-results").querySelectorAll("button").forEach((b) => {
      const h = hits[+b.dataset.i];
      b.onmouseenter = () => map.setView([h.lat, h.lon], Math.max(map.getZoom(), 13));
      b.onclick = () => { $("geo-results").hidden = true; $("geo-q").value = ""; map.setView([h.lat, h.lon], 16); };
    });
  }, 400);
};

/* ------------------------------------------------------------ the live investigator */
// Plays Claude's steps as they arrive: the camera turns and zooms where it looked, the map flies where it searched,
// each step lands in the feed. A finished investigation can be replayed the same way, faster.
const player = { queue: [], playing: false, seen: 0, speed: 1, token: 0, replay: false };

function feedItem(s, instant) {
  const li = document.createElement("li");
  li.className = `${s.kind}${instant ? "" : " in"}`;
  const img = s.image ? `<img loading="lazy" src="/api/cases/${enc(state.current.id)}/file?path=${enc(s.image)}" alt="">` : "";
  li.innerHTML = `<span class="ic">${icon(STEP_ICON[s.kind] || "msg")}</span><span class="t"></span>${img}`;
  const t = li.querySelector(".t");
  if (instant || s.kind !== "note") t.innerHTML = md(s.text);
  li.querySelector("img")?.addEventListener("click", (e) => { $("lightbox").querySelector("img").src = e.target.src; $("lightbox").hidden = false; });
  $("feed").appendChild(li);
  $("feed").scrollTop = $("feed").scrollHeight;
  return t;
}

async function typeInto(el, text, token) {
  const cps = 140 * player.speed, total = Math.min(text.length / cps * 1000, 2600 / player.speed);
  const t0 = performance.now();
  while (performance.now() - t0 < total) {
    if (player.token !== token) return;
    el.textContent = text.slice(0, Math.ceil(text.length * (performance.now() - t0) / total));
    $("feed").scrollTop = $("feed").scrollHeight;
    await sleep(30);
  }
  el.innerHTML = md(text);
}
// Claude writes a little Markdown: bold and code, shown as such
const md = (text) => esc(text).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>");

function reticle(text, box) {
  const r = $("reticle");
  r.classList.toggle("box", !!box);
  r.style.width = box ? `${Math.max(60, box.w)}px` : "";
  r.style.height = box ? `${Math.max(45, box.h)}px` : "";
  r.querySelector("span").textContent = text;
  r.hidden = false;
  r.classList.remove("lock"); void r.offsetWidth; r.classList.add("lock");
  clearTimeout(reticle.timer);
  reticle.timer = setTimeout(() => { r.hidden = true; }, 1800 / player.speed);
}

function zoomcard(src, text) {
  const z = $("zoomcard");
  z.querySelector("img").src = src;
  z.querySelector("span").textContent = text;
  z.hidden = false;
  z.classList.remove("in"); void z.offsetWidth; z.classList.add("in");
}

function mapPing(lat, lon, label, kind) {
  const m = L.marker([lat, lon], { icon: L.divIcon({ className: `mk ping ${kind}`, iconSize: [18, 18], iconAnchor: [9, 9], html: "<i></i><b></b>" }) }).addTo(fx);
  setTimeout(() => fx.removeLayer(m), 4500 / player.speed);
  $("maptag").textContent = label || "";
  $("maptag").hidden = !label;
}

async function playStep(s, token) {
  const v = viewer(), d = 1100 / player.speed;
  const text = feedItem(s, false);
  if (s.kind === "note") await typeInto(text, s.text, token);
  if (player.token !== token) return;
  if (s.kind === "view" && v === pano && s.yaw != null) {
    reticle(`yaw ${Math.round(s.yaw)}° · fov ${Math.round(s.fov)}°`);
    await v.animateTo({ yaw: s.yaw, pitch: s.pitch, fov: s.fov }, d);
  } else if (s.kind === "zoom" && v === flat && s.x != null) {
    await v.animateTo({ x: s.x, y: s.y, w: s.w }, d);
    reticle("zoom", v.span(s.w));
  } else if (["geocode", "find", "near", "sat", "sun"].includes(s.kind) && s.lat != null) {
    if (s.kind === "sat") useLayer("Satellite");
    else if (s.kind !== "sun") useLayer(baseLayer);
    const zoom = s.kind === "sat" ? 17 : s.kind === "near" ? 16 : 12;
    map.flyTo([s.lat, s.lon], zoom, { duration: Math.min(2.2, 1.6 / player.speed) });
    mapPing(s.lat, s.lon, s.found || s.text, s.kind);
    if (s.kind === "near") { const c = L.circle([s.lat, s.lon], { radius: 150, color: css("--accent"), weight: 2, dashArray: "4 6", fillOpacity: 0.06 }).addTo(fx); setTimeout(() => fx.removeLayer(c), 3500 / player.speed); }
    await sleep(d);
  } else await sleep(s.kind === "note" ? 150 / player.speed : 450 / player.speed);
  if (s.image && ["view", "zoom", "sat"].includes(s.kind)) zoomcard(`/api/cases/${enc(state.current.id)}/file?path=${enc(s.image)}`, s.text);
  await sleep(220 / player.speed);
}

async function play() {
  if (player.playing) return;
  player.playing = true;
  document.body.classList.add("playing");
  const token = player.token;
  while (player.queue.length && player.token === token) {
    player.speed = player.replay ? (typeof player.replay === "number" ? player.replay : player.total > 12 ? 3 : 1.4)
      : player.queue.length > 6 ? 2.5 : 1;
    await playStep(player.queue.shift(), token);
  }
  player.playing = false;
  document.body.classList.remove("playing");
  if (player.token !== token) return;
  if (!state.current?.busy) finishPlayback();
}

function finishPlayback() {
  player.replay = false;
  viewer().reset(900);
  $("zoomcard").hidden = true;
  $("maptag").hidden = true;
  useLayer(baseLayer);
  drawMap(true, true);
  renderCase();
}

function stopPlayer() {
  player.token++; player.queue = []; player.playing = false; player.replay = false;
  document.body.classList.remove("playing");
  ["reticle", "zoomcard", "maptag"].forEach((id) => { $(id).hidden = true; });
  fx.clearLayers();
}

// speed: 1 plays it at live pace; by default a long investigation is shown three times faster
function replay(speed) {
  stopPlayer();
  $("feed").innerHTML = "";
  player.replay = speed || true;
  viewer().reset();
  drawn.clearLayers();
  map.setView([30, 0], 2);
  player.queue = [...(state.current.agent?.steps || [])];
  player.seen = player.total = player.queue.length;
  renderCase();
  play();
}

/* ------------------------------------------------------------ an investigation */
// replaySpeed: open straight into a replay of the investigation (the answer stays hidden until it ends)
async function openCase(id, replaySpeed) {
  stopPlayer();
  setPinMode(false);
  state.current = await api(`/api/cases/${enc(id)}`);
  history.replaceState(null, "", `#case=${enc(id)}`);
  tab("investigate");
  const c = state.current, v = viewer();
  pano.active = v === pano; flat.active = v === flat;
  $("gl").hidden = v !== pano; $("flat").hidden = v !== flat;
  buildSide();
  player.seen = c.busy ? 0 : c.agent?.steps?.length || 0;
  if (replaySpeed) player.replay = replaySpeed;
  else if (!c.busy) renderFeedStatic();
  renderCase();
  if (!replaySpeed) drawMap(true);
  $("viewer-loading").hidden = false;
  try { await v.load(`/api/cases/${enc(id)}/image.jpg`); v.reset(); } catch (e) { toast(`Could not show the photo: ${e.message}`); }
  $("viewer-loading").hidden = true;
  map.invalidateSize();
  if (replaySpeed) replay(replaySpeed);
  poll();
}

async function refresh(fit = false) {
  if (!state.current) return;
  state.current = await api(`/api/cases/${enc(state.current.id)}`);
  renderCase();
  if (!player.playing) drawMap(fit);
  placeMarkers(viewer());
}

async function poll() {
  clearTimeout(poll.timer);
  const id = state.current?.id;
  if (!state.current?.busy) return;
  const job = state.current.busy;
  poll.timer = setTimeout(async () => {
    if (state.current?.id !== id) return;
    const c = state.current = await api(`/api/cases/${enc(id)}`);
    const steps = c.agent?.steps || [];
    if (steps.length > player.seen) { player.queue.push(...steps.slice(player.seen)); player.seen = steps.length; play(); }
    renderCase();
    if (!c.busy) {
      const j = await api(`/api/jobs/${job}`).catch(() => null);
      if (j?.state === "error") toast(j.error, 6000);
      if (!player.playing) finishPlayback();
      loadCases();
    }
    poll();
  }, 1200);
}

async function start(path, body) {
  try {
    const { job } = await post(path, body);
    state.current.busy = job;
    state.current.stage = "start";
    renderCase();
    poll();
  } catch (e) { toast(e.message); }
}
function investigate() {
  stopPlayer();
  $("feed").innerHTML = "";
  player.seen = 0;
  state.started = Date.now();
  start(`/api/cases/${enc(state.current.id)}/agent`, { ask: state.ask });
}

function renderFeedStatic() {
  $("feed").innerHTML = "";
  for (const s of state.current.agent?.steps || []) feedItem(s, true);
}

function buildSide() {
  $("side").innerHTML = `
    <div class="side-head row between">
      <div style="min-width:0"><h2 id="s-title"></h2><span class="caption" id="s-sub"></span></div>
      <button class="icon-btn" id="del" aria-label="Remove" title="Remove">${icon("trash")}</button>
    </div>
    <div id="s-result"></div>
    <div id="s-question"></div>
    <div class="block feedblock" id="s-feed">
      <h3>${icon("sparkle")}<span id="s-feed-title">Investigation</span><span class="caption" id="s-feed-meta"></span>
        <button class="btn small" id="replay">${icon("play")}Replay</button></h3>
      <ol class="feed" id="feed"></ol>
      <div id="s-hint"></div>
    </div>
    <div id="s-details"></div>`;
  $("replay").onclick = replay;
  $("del").onclick = async () => {
    const c = state.current;
    if (!confirm(`Remove ${c.name} from Marco? ${c.mode === "open" ? "Marco's copy and the investigation are deleted." : "The original file stays where it is."}`)) return;
    try { await api(`/api/cases/${enc(c.id)}`, { method: "DELETE" }); state.current = null; history.replaceState(null, "", "#"); await loadCases(); tab("history"); } catch (e) { toast(e.message); }
  };
}

function renderCase() {
  const c = state.current;
  if (!c || !$("s-title")) return;
  const id = enc(c.id), a = c.answer, ag = c.agent?.answer, steps = c.agent?.steps || [];
  const claude = state.status.claude || {};
  const canAsk = claude.installed && claude.logged_in;
  const question = ag?.question && !c.busy ? ag.question : null;
  const challenge = c.mode === "challenge";
  $("s-title").textContent = (c.place && !challenge) ? c.place : (c.known && c.truth?.notes) || c.name;
  $("s-sub").textContent = [c.name, c.captured && `taken ${c.captured}`, c.meta?.camera].filter(Boolean).join(" · ");
  $("pin-mode").querySelector("span").textContent = challenge ? "Place it myself ×0.5" : "Place it myself";

  let result;
  const replaying = !!player.replay && !c.busy;
  if (c.busy || replaying) {
    const secs = state.started ? Math.round((Date.now() - state.started) / 1000) : null;
    result = `<div class="block status"><div class="busyline"><span class="radar"></span><div><b>${esc(replaying ? STAGE.agent : STAGE[c.stage] || "Working…")}</b>
      <span class="caption">${steps.length} step${steps.length === 1 ? "" : "s"}${secs != null ? ` · ${secs} s` : ""}</span></div></div></div>`;
  } else if (challenge) {
    result = `<div class="block"><div class="scorecard">
        <div><span class="caption">Expected score</span><div class="big">${fmt(c.expected)}</div>
          <span class="caption">${Math.round(c.confidence * 100)}% of the evidence within ${c.urban ? "100 m" : "10 km"}</span></div>
        <div>${state.showKey && c.score != null && !c.known ? `<span class="caption">Answer key</span><div class="big truth">${fmt(c.score)}</div>
          <span class="caption">${dist(c.error_m)} off · ${esc(c.truth.notes || "")}</span>` : `<span class="caption">Answer</span>
          <div class="mono small">${a.lat.toFixed(5)}, ${a.lon.toFixed(5)}</div><span class="caption">${esc(a.source)}, in all 10 slots</span>`}</div></div>
      <span class="factor">${helpLine(c)}</span>
      <div class="row">${actions(c, canAsk)}</div></div>`;
  } else if (!a) {
    result = `<div class="block cta"><p>${c.meta?.gps ? "This photo carries GPS, shown on the map. Investigate to check it independently." : "Not located yet."}</p>
      <div class="row">${actions(c, canAsk)}</div>${claudeNote(claude)}</div>`;
  } else {
    const ck = c.check, conf = c.confidence;
    result = `<div class="block result">
      <span class="eyebrow">${a.source === "confirmed" ? "Confirmed location" : a.source === "photo metadata" ? "From the photo's GPS" : "Most likely taken at"}</span>
      <div class="place">${esc(c.place || "Unnamed place")}</div>
      <div class="mono small">${a.lat.toFixed(6)}, ${a.lon.toFixed(6)}</div>
      ${conf != null && a.source !== "confirmed" ? `<div class="conf"><span class="bar"><i style="width:${Math.round(conf * 100)}%"></i></span><span class="caption">${Math.round(conf * 100)}% sure within 1 km</span></div>` : ""}
      ${ck ? `<div class="verify ${ck.verdict}">${icon(ck.verdict === "disagrees" ? "alert" : "check")}<span>${ck.verdict === "agrees" ? `Matches the photo's own GPS (${dist(ck.distance_m)} apart)`
        : ck.verdict === "close" ? `Near the photo's own GPS (${dist(ck.distance_m)} apart)` : `The photo's own GPS says somewhere else, ${dist(ck.distance_m)} away`}</span></div>` : ""}
      <div class="row">${actions(c, canAsk)}</div></div>`;
  }
  $("s-result").innerHTML = result;

  $("s-question").innerHTML = question ? `<div class="block question"><h3>${icon("msg")}Claude asks${challenge ? ` <span class="caption">answering costs ×0.95</span>` : ""}</h3>
    <p>${esc(question.text)}</p><div class="options">${question.options.map((o, i) => `<button data-opt="${i}">${esc(o)}</button>`).join("")}</div></div>` : "";

  $("s-feed").hidden = !steps.length && !c.busy;
  $("s-feed-title").textContent = c.busy ? "Live" : replaying ? "Replay" : "How it was found";
  $("s-feed-meta").textContent = !c.busy && ag?.seconds ? `${steps.length} steps · ${ag.seconds} s` : "";
  $("replay").hidden = !!c.busy || replaying || !steps.length;
  if (!$("cue")) {  // keep a half-written hint when the panel refreshes
    $("s-hint").innerHTML = !c.busy && ag ? `<details class="hint"><summary>${icon("msg")}Know something? Give Claude a hint</summary>
      <textarea id="cue" maxlength="1000" placeholder="${challenge ? "No place names (challenge rule). e.g. Look at the chimneys behind the church." : "e.g. This was on a trip to northern Spain."}"></textarea>
      <div class="row"><button class="btn small" id="send-cue">${icon("sparkle")}Continue with this hint${challenge ? " ×0.8" : ""}</button></div></details>` : "";
  } else if (c.busy) $("s-hint").innerHTML = "";

  const texts = (c.texts || []).filter((t) => t.conf >= 0.5);
  const cands = c.candidates.filter((k) => !(challenge && k.kind === "prior" && c.candidates.length > 30)).sort((x, y) => y.p - x.p).slice(0, 8);
  const sc = c.scene?.country || {};
  $("s-details").hidden = replaying;
  $("s-details").innerHTML = `
    ${cands.length && !c.busy ? `<div class="block"><h3>${icon("pin")}Candidates</h3><ul class="cands">${cands.map((k) => `
      <li data-lat="${k.lat}" data-lon="${k.lon}"><i class="sw ${k.kind}"></i><span class="why">${esc(k.kind === "prior" ? `Fallback: ${k.lat.toFixed(3)}, ${k.lon.toFixed(3)}` : k.why)}</span>
        <span class="p">${(k.p * 100).toFixed(k.p < 0.1 ? 1 : 0)}%</span>
        ${c.known ? "" : `<button class="link use" data-lat="${k.lat}" data-lon="${k.lon}">Use this</button>`}</li>`).join("")}</ul></div>` : ""}
    ${texts.length ? `<div class="block"><h3>${icon("text")}Text in the photo <span class="caption">click to look</span></h3>
      <div class="texts">${texts.map((t, i) => `<button data-t="${i}">${esc(t.text)}</button>`).join("")}</div></div>` : ""}
    ${challenge ? `<div class="block"><h3>${icon("flag")}Challenge</h3>
      <div class="row"><div class="seg small" role="group" aria-label="Label"><button aria-pressed="${c.urban}" data-urban="1">Urban</button><button aria-pressed="${!c.urban}" data-urban="0">non-Urban</button></div>
      <button class="chip ${c.special ? "special" : ""}" id="special" style="cursor:pointer">${icon("star")}${c.special ? "Special One ×3" : "Mark Special One"}</button>
      ${c.sets.map((s) => `<span class="chip">${esc(setLabel(s))}</span>`).join("")}</div>
      <span class="caption">Fallback: ${esc(c.prior || "")}</span>
      ${Object.keys(sc).length ? `<div class="countries">${Object.entries(sc).sort((x, y) => y[1] - x[1]).map(([k, v]) => `<div><span>${esc({ PT: "Portugal", ES: "Spain", FR: "France" }[k] || k)}</span><span class="bar"><i style="width:${v * 100}%"></i></span><span class="caption num">${Math.round(v * 100)}%</span></div>`).join("")}</div>` : ""}
      ${c.near?.length ? `<div class="near">${c.near.map((n) => `<button data-id="${esc(n.id)}"><img loading="lazy" src="/api/cases/${enc(n.id)}/thumb.jpg" alt=""><span>${esc(n.notes || n.id)} · ${n.distance.toFixed(2)}</span></button>`).join("")}</div>` : ""}
      <a class="link" href="/api/cases/${id}/log.json" download>${icon("download")}Interaction log (JSON)</a></div>` : ""}`;

  const s = $("side");
  s.querySelectorAll("[data-opt]").forEach((b) => { b.onclick = () => { stopPlayer(); state.started = Date.now(); start(`/api/cases/${id}/reply`, { answer: question.options[+b.dataset.opt] }); }; });
  if ($("send-cue")) $("send-cue").onclick = () => { const cue = $("cue").value.trim(); if (!cue) return toast("Write the hint first"); stopPlayer(); state.started = Date.now(); $("s-hint").innerHTML = ""; start(`/api/cases/${id}/reply`, { cue }); };
  s.querySelectorAll("[data-act]").forEach((b) => { b.onclick = () => act(b.dataset.act); });
  s.querySelectorAll(".cands li").forEach((li) => { li.onclick = (e) => { if (!e.target.closest(".use")) map.flyTo([+li.dataset.lat, +li.dataset.lon], Math.max(map.getZoom(), 15)); }; });
  s.querySelectorAll(".use").forEach((b) => { b.onclick = () => change({ choice: [+b.dataset.lat, +b.dataset.lon] }); });
  s.querySelectorAll(".texts button").forEach((b) => { b.onclick = () => { const t = texts[+b.dataset.t]; viewer() === pano ? pano.animateTo({ yaw: t.yaw, pitch: t.pitch, fov: 30 }, 700) : flat.animateTo({ x: t.x, y: t.y, w: 0.15 }, 700); }; });
  s.querySelectorAll("[data-urban]").forEach((b) => { b.onclick = () => change({ urban: b.dataset.urban === "1" }); });
  $("special")?.addEventListener("click", () => change({ special: !c.special }));
  s.querySelectorAll(".near button").forEach((b) => { b.onclick = () => openCase(b.dataset.id); });
}

function helpLine(c) {
  const h = c.help;
  const parts = [h.questions.length && `${h.questions.length} question${h.questions.length > 1 ? "s" : ""} ×0.95`,
                 h.cues.length && `${h.cues.length} cue${h.cues.length > 1 ? "s" : ""} ×0.8`, c.pin && "your point ×0.5"].filter(Boolean);
  return parts.length ? `Help used: ${parts.join(" · ")} → ×${c.factor.toFixed(3)}` : "No human help used (×1)";
}
function claudeNote(claude) {
  return `<span class="caption">${!claude.installed ? "Install Claude Code to investigate." : !claude.logged_in ? "Run <code>claude</code> once in a terminal to log in."
    : `Runs on your Claude login${claude.method === "claude.ai" ? " (subscription: no per-use cost)" : ""}.`}</span>`;
}
function actions(c, canAsk) {
  const id = enc(c.id), a = c.answer, ag = c.agent?.answer;
  const out = [`<button class="btn ${ag ? "" : "primary"}" data-act="investigate" ${canAsk ? "" : "disabled"}>${icon("sparkle")}${ag ? "Investigate again" : "Investigate"}</button>`];
  if (c.mode === "challenge" && !(c.has?.text && c.has?.prints)) out.push(`<button class="btn" data-act="analyse">${icon("text")}Read on this Mac</button>`);
  if (a && c.mode === "open") {
    // one primary action: Investigate until Claude has looked, then Confirm
    out.unshift(c.known ? `<button class="btn" data-act="unconfirm">${icon("x")}Unconfirm</button>` : `<button class="btn ${ag ? "primary" : ""}" data-act="confirm">${icon("check")}Confirm</button>`);
    const ll = `${a.lat},${a.lon}`;
    out.push(`<details class="menu"><summary class="btn">${icon("map")}Open in<svg class="i chev"><use href="#i-chev"/></svg></summary><div class="menu-pop">
      <a href="https://maps.apple.com/?ll=${ll}&q=${enc(c.place || "Photo location")}" target="_blank" rel="noopener">Apple Maps</a>
      <a href="https://www.google.com/maps/search/?api=1&query=${ll}" target="_blank" rel="noopener">Google Maps</a>
      <a href="https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=${ll}" target="_blank" rel="noopener">Google Street View</a>
      <a href="https://www.openstreetmap.org/?mlat=${a.lat}&mlon=${a.lon}#map=18/${a.lat}/${a.lon}" target="_blank" rel="noopener">OpenStreetMap</a></div></details>`);
    out.push(`<details class="menu"><summary class="btn">${icon("download")}Export<svg class="i chev"><use href="#i-chev"/></svg></summary><div class="menu-pop">
      <a href="/api/cases/${id}/report.html" target="_blank">Report <span>open, print or save as PDF</span></a>
      <a href="/api/cases/${id}/report.html?download=1" download>Report file <span>.html, self-contained</span></a>
      <a href="/api/cases/${id}/geotagged.jpg" download>Photo with its location <span>GPS written into a copy</span></a>
      <a href="/api/cases/${id}/geojson" download>GeoJSON <span>for GIS tools and Google Earth</span></a>
      <a href="/api/cases/${id}/log.json" download>Full log <span>every step, as JSON</span></a></div></details>`);
  }
  if (c.answer?.source === "your choice" || c.answer?.source === "your pin") out.push(`<button class="link" data-act="undo">back to Claude's answer</button>`);
  return out.join("");
}

async function act(what) {
  const c = state.current, id = enc(c.id);
  try {
    if (what === "investigate") return investigate();
    if (what === "analyse") return start(`/api/cases/${id}/analyse`);
    if (what === "confirm") { await post(`/api/cases/${id}/confirm`); toast("Confirmed: kept in History as a known place"); }
    if (what === "unconfirm") await api(`/api/cases/${id}/confirm`, { method: "DELETE" });
    if (what === "undo") { if (c.pin) await api(`/api/cases/${id}/pin`, { method: "DELETE" }); if (c.choice) await post(`/api/cases/${id}`, { choice: null }); }
    await refresh(true);
    loadCases();
  } catch (e) { toast(e.message); }
}
async function change(body) {
  try { await post(`/api/cases/${enc(state.current.id)}`, body); await refresh(true); } catch (e) { toast(e.message); }
}
$("lightbox").onclick = () => { $("lightbox").hidden = true; };
document.addEventListener("keydown", (e) => { if (e.key === "Escape") { $("lightbox").hidden = true; if (state.pinMode) setPinMode(false); } });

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
  const side = (s) => `<figure><img loading="lazy" src="/api/cases/${enc(s.id)}/thumb.jpg" alt=""><b>${esc(s.notes || s.name)}</b>
    <span>${s.lat.toFixed(3)}, ${s.lon.toFixed(3)}</span></figure>`;
  $("twins-list").innerHTML = pairs.length ? pairs.map((p, i) => `<div class="twin" data-i="${i}"><span class="gap">${p.km} km apart · look-alike distance ${p.distance.toFixed(2)}</span>${side(p.a)}${side(p.b)}</div>`).join("")
    : `<p class="caption">Confirmed photos appear here once they have been read on this Mac.</p>`;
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

(async () => {
  try { await loadStatus(); } catch (e) { toast(`Marco's server is not answering: ${e.message}`); }
  await loadCases();
  const m = location.hash.match(/case=([^&]+)/);
  if (m) {
    await openCase(decodeURIComponent(m[1])).catch(() => tab("investigate"));
    if (/go=1/.test(location.hash) && state.current && !state.current.agent?.answer && state.status.claude?.logged_in) investigate();
  } else tab("investigate");
  setInterval(() => { if (!state.current && !$("home").hidden) loadCases(); }, 6000);  // photos arriving in a watched folder
})();
