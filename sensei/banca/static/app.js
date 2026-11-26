"use strict";
const $ = (id) => document.getElementById(id);
const icon = (name) => `<svg class="i"><use href="#i-${name}"/></svg>`;
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const LABEL = { empty: "empty", half: "low", full: "full" };
const RANK = { empty: 0, half: 1, full: 2 };
const minutes = (hhmm) => { const [h, m] = hhmm.split(":").map(Number); return h * 60 + m; };
const hhmm = (min) => `${String(Math.floor(min / 60)).padStart(2, "0")}:${String(Math.round(min % 60)).padStart(2, "0")}`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const state = { day: null, T: 0, playing: false, done: [], camera: null, selArea: null, shown: new Set(), lastLevels: {} };

function toast(message) {
  const t = $("toast");
  t.textContent = message;
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { t.hidden = true; }, 3200);
}
async function api(path, options = {}) {
  const write = options.method && options.method !== "GET";
  const res = await fetch(path, { ...options, headers: { ...(options.headers || {}), ...(write ? { "X-Banca": "1" } : {}) } });
  const data = res.headers.get("Content-Type")?.includes("json") ? await res.json() : await res.text();
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

/* ------------------------------------------------------------ the day at a minute */
// Each camera shows its latest image at or before the minute T (its first image before that).
function imageAt(cam, T) {
  let at = cam.images[0];
  for (const img of cam.images) if (img.m <= T) at = img; else break;
  return at;
}
const products = (cam) => [...new Set(cam.areas.map((a) => a.name))];

// What staff should do now: every area that is low or empty in its camera's current image, unless marked done after
// it got that way. Empty first, then the longest waiting.
function tasksAt(T) {
  const out = [];
  for (const [camId, cam] of Object.entries(state.day.cameras)) {
    const now = imageAt(cam, T);
    const idx = cam.images.indexOf(now);
    for (const area of cam.areas) {
      const level = now.areas[area.area_id]?.level;
      if (level !== "empty" && level !== "half") continue;
      let k = idx;
      while (k > 0 && cam.images[k - 1].areas[area.area_id]?.level !== "full" && cam.images[k - 1].m <= T) k--;
      const since = cam.images[k];
      if (state.done.some((d) => d.area_id === area.area_id && d.ts >= since.ts && d.ts <= now.ts)) continue;
      out.push({ camId, area, level, since: since.m, img: now, key: `${area.area_id}:${since.ts}:${level}` });
    }
  }
  return out.sort((a, b) => RANK[a.level] - RANK[b.level] || a.since - b.since);
}

// What happened up to T: shelves running low or empty, and restocks (an area back to full).
function eventsUntil(T) {
  const out = [];
  for (const [camId, cam] of Object.entries(state.day.cameras)) {
    for (const area of cam.areas) {
      let prev = null;
      for (const img of cam.images) {
        if (img.m > T) break;
        const level = img.areas[area.area_id]?.level;
        if (prev && level !== prev) {
          const kind = level === "full" ? "restock" : level === "empty" ? "emptied" : RANK[level] < RANK[prev] ? "low" : null;
          if (kind) out.push({ m: img.m, kind, area, camId, key: `${area.area_id}:${img.ts}` });
        }
        prev = level;
      }
    }
  }
  for (const d of state.done) {
    const cam = state.day.cameras[d.area_id.split("_")[0]];
    const area = cam?.areas.find((a) => a.area_id === d.area_id);
    const img = cam?.images.find((i) => i.ts === d.ts);
    if (area && img && img.m <= T) out.push({ m: img.m, kind: "staff", area, key: `done:${d.area_id}:${d.ts}` });
  }
  return out.sort((a, b) => b.m - a.m);
}

/* ------------------------------------------------------------ store */
function zones(cam, img, sel) {
  return `<svg class="zones" viewBox="0 0 1280 720" preserveAspectRatio="none">${cam.areas.map((a) => {
    const level = img.areas[a.area_id]?.level || "full";
    return `<polygon data-area="${a.area_id}" class="${level}${sel === a.area_id ? " sel" : ""}" points="${a.polygon.map((p) => p.join(",")).join(" ")}"><title>${esc(a.name)} · ${LABEL[level]}</title></polygon>`;
  }).join("")}</svg>`;
}

function buildStore() {
  $("cams").innerHTML = Object.entries(state.day.cameras).map(([id, cam]) => `
    <button class="cam" data-cam="${id}">
      <div class="shot"><img alt="" data-img><span class="time" data-time></span><div data-zones></div></div>
      <div class="meta"><div style="min-width:0"><b>Gondola ${id}</b><span class="caption">${esc(products(cam).join(" · "))}</span></div><span class="pills" data-pills></span></div>
    </button>`).join("");
  document.querySelectorAll(".cam").forEach((b) => { b.onclick = () => openCamera(b.dataset.cam); });
}

function renderStore() {
  const T = state.T;
  let counts = { empty: 0, half: 0, full: 0 };
  for (const [id, cam] of Object.entries(state.day.cameras)) {
    const img = imageAt(cam, T);
    const el = document.querySelector(`.cam[data-cam="${id}"]`);
    const im = el.querySelector("[data-img]");
    if (im.dataset.ts !== String(img.ts)) { im.dataset.ts = img.ts; im.src = `/images/${img.file}`; }
    el.querySelector("[data-time]").textContent = img.time;
    const c = { empty: 0, half: 0, full: 0 };
    for (const a of cam.areas) {
      const level = img.areas[a.area_id]?.level || "full";
      c[level]++; counts[level]++;
    }
    const z = el.querySelector("[data-zones]");
    if (z.dataset.ts !== String(img.ts)) {
      z.dataset.ts = img.ts;
      z.innerHTML = zones(cam, img);
      z.querySelectorAll("polygon").forEach((p) => {  // a level that just changed flashes
        const before = state.lastLevels[p.dataset.area];
        if (before && before !== p.classList[0]) p.classList.add("flash");
        state.lastLevels[p.dataset.area] = p.classList[0];
      });
    }
    el.querySelector("[data-pills]").innerHTML = ["empty", "half"].filter((k) => c[k]).map((k) => `<span class="pill ${k}">${c[k]} ${LABEL[k]}</span>`).join("");
    el.classList.toggle("alert", c.empty > 0);
  }
  const restocks = eventsUntil(T).filter((e) => e.kind === "restock").length;
  $("summary").innerHTML = `
    <div class="stat empty"><b>${counts.empty}</b><span>empty</span></div>
    <div class="stat half"><b>${counts.half}</b><span>running low</span></div>
    <div class="stat full"><b>${counts.full}</b><span>full</span></div>
    <div class="stat"><b>${restocks}</b><span>restocks seen today</span></div>`;
  renderTasks();
  renderEvents();
}

function renderTasks() {
  const tasks = tasksAt(state.T);
  $("tasks-sub").textContent = tasks.length ? `${tasks.length} shelf area${tasks.length > 1 ? "s" : ""}` : "";
  const list = $("tasks");
  const keys = new Set(tasks.map((t) => t.key));
  list.querySelectorAll(".task").forEach((li) => { if (!keys.has(li.dataset.key) && !li.classList.contains("out")) { li.classList.add("out"); setTimeout(() => li.remove(), 340); } });
  let prev = null;
  for (const t of tasks) {
    let li = list.querySelector(`.task[data-key="${CSS.escape(t.key)}"]`);
    if (!li) {
      li = document.createElement("li");
      li.className = `task ${t.level}`;
      li.dataset.key = t.key;
      li.innerHTML = `<img alt="" loading="lazy" src="/api/crop/${t.camId}/${t.img.ts}/${t.area.area_id}">
        <div style="min-width:0"><b>${t.level === "empty" ? "Restock" : "Top up"} ${esc(t.area.name)}</b>
          <span class="caption">Gondola ${t.camId} · ${LABEL[t.level]} since ${hhmm(t.since)}</span></div>
        <button class="done-btn" title="Mark as done">${icon("check")}</button>`;
      li.querySelector("img").onclick = () => openCamera(t.camId, t.area.area_id);
      li.querySelector(".done-btn").onclick = (e) => { e.stopPropagation(); markDone(t); };
    }
    if (prev ? prev.nextSibling !== li : list.firstChild !== li) prev ? prev.after(li) : list.prepend(li);
    prev = li;
  }
  if (!tasks.length && !list.querySelector(".empty-note")) list.innerHTML = `<li class="empty-note">Every shelf is full. Nothing to do.</li>`;
  if (tasks.length) list.querySelector(".empty-note")?.remove();
}

$("export").onclick = () => {  // the to-do list at this minute, for whoever does the round
  const rows = [["priority", "action", "product", "store name", "gondola", "area", "level", "since", "image at"]];
  tasksAt(state.T).forEach((t, k) => rows.push([k + 1, t.level === "empty" ? "restock" : "top up", t.area.name, t.area.product, t.camId, t.area.area_id, LABEL[t.level], hhmm(t.since), t.img.time]));
  const csv = rows.map((r) => r.map((v) => `"${String(v).replace(/"/g, '""')}"`).join(",")).join("\n");
  const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(new Blob([csv], { type: "text/csv" })), download: `banca-to-do-${hhmm(state.T).replace(":", "h")}.csv` });
  a.click();
};

async function markDone(t) {
  try {
    const entry = await api("/api/actions", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ area_id: t.area.area_id, ts: t.img.ts, kind: "done" }) });
    state.done.push(entry);
    toast(`Marked done: ${t.area.name}, gondola ${t.camId}`);
    renderStore();
  } catch (e) { toast(e.message); }
}

function renderEvents() {
  const ev = eventsUntil(state.T).slice(0, 40);
  const TEXT = { restock: "restocked", emptied: "ran empty", low: "running low", staff: "marked done by staff" };
  $("events").innerHTML = ev.map((e) => `<li class="${e.kind}"><span class="num">${hhmm(e.m)}</span><span><b>${esc(e.area.name)}</b> ${TEXT[e.kind]}<span class="caption"> · ${e.area.area_id.split("_")[0]}</span></span></li>`).join("")
    || `<li class="caption">Nothing has changed yet.</li>`;
}

/* ------------------------------------------------------------ one camera */
function openCamera(id, areaId = null) {
  state.camera = id;
  state.selArea = areaId;
  $("sheet").hidden = false;
  renderCamera();
}
function renderCamera() {
  if (!state.camera) return;
  const cam = state.day.cameras[state.camera], img = imageAt(cam, state.T);
  $("cam-eyebrow").textContent = `Gondola ${state.camera} · image at ${img.time}${img.validation ? " · labelled by Sensei" : ""}`;
  $("cam-title").textContent = products(cam).join(", ");
  $("cam-big").innerHTML = `<img alt="" src="/images/${img.file}">${zones(cam, img, state.selArea)}`;
  $("cam-big").querySelectorAll("polygon").forEach((p) => { p.style.cursor = "pointer"; p.onclick = () => { state.selArea = p.dataset.area; renderCamera(); document.querySelector(`.area[data-area="${p.dataset.area}"]`)?.scrollIntoView({ block: "nearest", behavior: "smooth" }); }; });
  $("area-list").innerHTML = cam.areas.map((a) => {
    const r = img.areas[a.area_id] || {};
    const p = r.p || [0, 0, 0];
    return `<li class="area${state.selArea === a.area_id ? " sel" : ""}" data-area="${a.area_id}">
      <img alt="" loading="lazy" src="/api/crop/${state.camera}/${img.ts}/${a.area_id}">
      <div style="min-width:0"><div class="row"><b>${esc(a.name)}</b><span class="pill ${r.level}">${LABEL[r.level] || "—"}</span>
        ${r.truth ? `<span class="truth caption">Sensei: ${LABEL[r.truth]}${r.truth === r.level ? " ✓" : ""}</span>` : ""}</div>
        <span class="caption">${esc(a.product)} · ${a.area_id}</span>
        <div class="strip" title="the whole day">${cam.images.map((i) => `<i class="${i.areas[a.area_id]?.level}${i === img ? " now" : ""}" title="${i.time} · ${LABEL[i.areas[a.area_id]?.level]}"></i>`).join("")}</div></div>
      <div class="probs">${["empty", "half", "full"].map((l, k) => `<div><span>${LABEL[l]}</span><span class="bar"><i style="width:${Math.round(p[k] * 100)}%;background:var(--${l})"></i></span><span class="num">${Math.round(p[k] * 100)}%</span></div>`).join("")}</div></li>`;
  }).join("");
  document.querySelectorAll(".area").forEach((li) => { li.onclick = () => { state.selArea = li.dataset.area; renderCamera(); }; });
}
$("sheet-close").onclick = () => { $("sheet").hidden = true; state.camera = null; };
$("sheet").onclick = (e) => { if (e.target === $("sheet")) $("sheet-close").click(); };
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") $("sheet-close").click();
  if (e.key === " " && e.target === document.body) { e.preventDefault(); togglePlay(); }
});

/* ------------------------------------------------------------ the clock */
function setTime(T) {
  state.T = Math.max(+$("time").min, Math.min(+$("time").max, T));
  $("time").value = state.T;
  $("clock").textContent = hhmm(state.T);
  if (!$("store").hidden) renderStore();
  renderCamera();
}
$("time").oninput = () => setTime(+$("time").value);
async function togglePlay() {
  state.playing = !state.playing;
  $("play").innerHTML = icon(state.playing ? "pause" : "play");
  if (!state.playing) return;
  if (state.T >= +$("time").max) setTime(+$("time").min);
  while (state.playing && state.T < +$("time").max) {
    setTime(state.T + 2);
    await sleep(state.speed || 90);
  }
  state.playing = false;
  $("play").innerHTML = icon("play");
}
$("play").onclick = togglePlay;

/* ------------------------------------------------------------ tabs */
function tab(name) {
  document.querySelectorAll(".tabs button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === name)));
  for (const id of ["store", "day", "model"]) $(id).hidden = id !== name;
  if (name === "store") renderStore();
  if (name === "day") renderDay();
  if (name === "model") renderModel();
}
document.querySelectorAll(".tabs button").forEach((b) => { b.onclick = () => tab(b.dataset.tab); });

/* ------------------------------------------------------------ the day */
function renderDay() {
  const areas = [];
  let images = 0, restocks = 0;
  for (const [id, cam] of Object.entries(state.day.cameras)) {
    images += cam.images.length;
    for (const a of cam.areas) {
      let emptyMin = 0, lowMin = 0;
      cam.images.forEach((img, k) => {
        const next = cam.images[k + 1]?.m ?? img.m + 60;
        const level = img.areas[a.area_id]?.level;
        if (level === "empty") emptyMin += next - img.m;
        if (level === "half") lowMin += next - img.m;
        if (k && level === "full" && cam.images[k - 1].areas[a.area_id]?.level !== "full") restocks++;
      });
      areas.push({ id, a, emptyMin, lowMin });
    }
  }
  const emptyAreas = areas.filter((x) => x.emptyMin > 0);
  $("day-cards").innerHTML = `
    <div class="card"><span class="caption">Camera images read</span><span class="big">${images}</span><span class="caption">14 cameras, ${hhmm(+$("time").min)}–${hhmm(+$("time").max)}</span></div>
    <div class="card"><span class="caption">Shelf areas empty at some point</span><span class="big">${emptyAreas.length}</span><span class="caption">of ${areas.length}</span></div>
    <div class="card"><span class="caption">Hours of empty shelf, all areas</span><span class="big">${Math.round(areas.reduce((s, x) => s + x.emptyMin, 0) / 60)}</span><span class="caption">summed over every shelf area</span></div>
    <div class="card"><span class="caption">Restocks seen</span><span class="big">${restocks}</span><span class="caption">an area back to full</span></div>`;
  const top = [...areas].sort((x, y) => y.emptyMin - x.emptyMin).slice(0, 8).filter((x) => x.emptyMin);
  const max = Math.max(1, ...top.map((x) => x.emptyMin));
  $("day-bars").innerHTML = top.map((x) => `<li><span>${esc(x.a.name)} <span class="caption">· ${x.a.area_id}</span></span><span class="bar"><i style="width:${(100 * x.emptyMin) / max}%"></i></span><span class="n">${(x.emptyMin / 60).toFixed(1)} h</span></li>`).join("");
  const hours = Array.from({ length: 16 }, (_, k) => 6 + k);
  $("heat").innerHTML = `<table><tr><th></th>${hours.map((h) => `<th>${h}h</th>`).join("")}</tr>${Object.entries(state.day.cameras).map(([id, cam]) =>
    `<tr class="camrow"><th colspan="${hours.length + 1}">Gondola ${id}</th></tr>` + cam.areas.map((a) => `<tr><th>${esc(a.name)} <span class="caption">${a.area_id.split("_")[1]}</span></th>${hours.map((h) => {
      const img = imageAt(cam, h * 60 + 30);
      return `<td class="c ${img.m <= h * 60 + 59 ? img.areas[a.area_id]?.level : "none"}" title="${esc(a.name)} · ${h}h · ${LABEL[img.areas[a.area_id]?.level]}"></td>`;
    }).join("")}</tr>`).join("")).join("")}</table>`;
}

/* ------------------------------------------------------------ the model */
async function renderModel() {
  const m = await api("/api/model");
  if (!m.areas) { $("model-cards").innerHTML = `<p class="caption">No labelled images in this day.</p>`; return; }
  $("model-cards").innerHTML = `
    <div class="card"><span class="caption">Sensei challenge score</span><span class="big">${m.score}</span><span class="caption">of ${m.maximum} · event winner 527, our hackathon team 311</span></div>
    <div class="card"><span class="caption">Stock level right</span><span class="big">${m.stock_correct}</span><span class="caption">of ${m.areas} areas</span></div>
    <div class="card"><span class="caption">Said low, was full</span><span class="big">${m.stock_under}</span><span class="caption">a wasted walk (−2 each)</span></div>
    <div class="card"><span class="caption">Said full, was lower</span><span class="big">${m.stock_over}</span><span class="caption">a missed restock (−3 each)</span></div>`;
  const L = ["empty", "half", "full"];
  $("confusion").innerHTML = `<tr><th>Sensei \\ Banca</th>${L.map((l) => `<th>${LABEL[l]}</th>`).join("")}</tr>` +
    L.map((t) => `<tr><th>${LABEL[t]}</th>${L.map((p) => `<td class="${t === p ? "hit" : ""}">${m.confusion[t][p]}</td>`).join("")}</tr>`).join("");
}
$("import").onclick = () => $("zip").click();
$("zip").onchange = async () => {
  const f = $("zip").files[0];
  if (!f) return;
  $("import-out").textContent = $("onboard-out").textContent = "Reading the images on this computer…";
  try {
    const r = await api("/api/import", { method: "POST", body: f });
    $("import-out").textContent = $("onboard-out").textContent = `${r.added} image${r.added === 1 ? "" : "s"} added`;
    await load();
  } catch (e) { $("import-out").textContent = e.message; }
  $("zip").value = "";
};

/* ------------------------------------------------------------ first run: the planogram, then images */
$("pick-plan").onclick = () => $("plan-file").click();
$("plan-file").onchange = async () => {
  const f = $("plan-file").files[0];
  if (!f) return;
  try {
    const r = await api("/api/planogram", { method: "POST", body: await f.text() });
    $("onboard-out").textContent = `Planogram loaded: ${r.cameras} cameras.`;
    await load();
  } catch (e) { $("onboard-out").textContent = e.message; }
};
$("pick-images").onclick = () => $("zip").click();

/* ------------------------------------------------------------ start */
async function load() {
  state.day = await api("/api/day");
  state.done = await api("/api/actions");
  // only cameras with images take part; with none yet, the first-run steps show instead
  const withImages = Object.fromEntries(Object.entries(state.day.cameras).filter(([, c]) => c.images.length));
  const ready = Object.keys(withImages).length > 0;
  $("onboard").hidden = ready;
  $("store-main").hidden = !ready;
  document.querySelector(".clock").style.visibility = ready ? "" : "hidden";
  $("step-plan").classList.toggle("done", Object.keys(state.day.cameras).length > 0);
  $("pick-images").disabled = !Object.keys(state.day.cameras).length;
  if (!ready) return;
  state.day.cameras = withImages;
  let lo = Infinity, hi = 0;
  for (const cam of Object.values(state.day.cameras)) for (const img of cam.images) { img.m = minutes(img.time); lo = Math.min(lo, img.m); hi = Math.max(hi, img.m); }
  $("time").min = Math.floor(lo / 10) * 10;
  $("time").max = hi;
  buildStore();
  const start = new URLSearchParams(location.hash.slice(1)).get("t");
  setTime(start ? minutes(start) : hi);  // the latest recorded view, unless the link says otherwise
}
load().catch((e) => toast(`Banca's server is not answering: ${e.message}`));
