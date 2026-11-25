// Rasura front end: no libraries, no network calls except to the local server.
const $ = (id) => document.getElementById(id);
const icon = (name) => `<svg class="i"><use href="#i-${name}"/></svg>`;
const escapeHtml = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const GROUPS = {
  person: { name: t("Nomes"), whys: ["person name"] },
  contact: { name: t("Contactos"), whys: ["phone", "email", "online handle or ip address", "ip address"] },
  place: { name: t("Moradas e nascimento"), whys: ["street or door number", "street", "postal code", "date of birth"] },
  org: { name: t("Organizações"), whys: ["employer or school"] },
  number: { name: t("Números e códigos"), whys: [] }, // everything else the engine finds
  other: { name: t("Adicionados à mão"), whys: ["manual"] },
};
const groupOf = (why) => Object.keys(GROUPS).find((g) => GROUPS[g].whys.includes(why)) || "number";
const WHY_PT = {
  "person name": "Nome", "date of birth": "Data de nascimento", "street or door number": "Morada", street: "Morada",
  "postal code": "Código postal", phone: "Telefone", email: "Email", iban: "IBAN", "ip address": "Endereço IP",
  "online handle or ip address": "Utilizador / IP", "id or account number": "N.º de identificação", "id number": "N.º de identificação",
  "long number": "Número longo", "citizen card": "Cartão de Cidadão", card: "Cartão bancário", "card number, expiry or cvv": "Cartão bancário",
  "card expiry": "Validade do cartão", cvv: "CVV", "insurance policy number": "Apólice", "biometric id": "Biometria",
  "licence number": "Cédula / licença", "record or reference number": "Referência / processo", code: "Referência",
  "employer or school": "Organização", "vehicle plate": "Matrícula", manual: "Adicionado à mão",
};
const SOURCE_PT = { rule: "regra", llm: "modelo local", consistency: "nome repetido", manual: "à mão" };
const PLACEHOLDER_GROUP = { PESSOA: "person", TELEFONE: "contact", EMAIL: "contact", UTILIZADOR: "contact", IP: "contact",
  MORADA: "place", CODIGO_POSTAL: "place", DATA_NASCIMENTO: "place", ORGANIZACAO: "org",
  PERSON: "person", PHONE: "contact", USERNAME: "contact", ADDRESS: "place", POSTCODE: "place", DATE_OF_BIRTH: "place", ORGANISATION: "org" };
const KIND_PT = { pdf: "PDF", scan: "PDF digitalizado", docx: "Word", txt: "Texto" };

let model = "rules";
let state = null;        // current review: {doc, name, kind, lines, pages, pieces[], model, seconds, size}
let order = [];          // piece ids in reading order
let current = -1;
let preview = false;
let fromBatch = null;    // batch item being reviewed
let mapping = {};
const batch = [];        // [{id, file, status, result, error}]

function toast(message) {
  const t = $("toast");
  t.textContent = message;
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (t.hidden = true), 3200);
}

async function api(path, options = {}) {
  const response = await fetch(path, options);
  if (!response.ok) {
    let message = t("Erro {status}", { status: response.status });
    try { message = (await response.json()).error || message; } catch { /* not JSON */ }
    throw new Error(tServer(message));
  }
  return response;
}

const size = (bytes) => (bytes > 1e6 ? `${(bytes / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1e3))} KB`);

// ---- header: trust badge and settings ----------------------------------------------------------------------
const ENGINE_PT = (m) => (m === "gemma4:e4b" ? t("Rigoroso · Gemma 4") : m === "spacy-xx" ? t("Rápido · detetor leve")
  : m === "rules" ? t("Só regras") : m);
function warmUp() { if (model !== "rules") api("/api/warm", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ model }) }).catch(() => {}); }

async function loadStatus() {
  const select = $("model");
  try {
    const status = await (await api("/api/status")).json();
    const options = [];
    if (status.models.includes("gemma4:e4b")) options.push(["gemma4:e4b", t("Rigoroso · Gemma 4 (recomendado)")]);
    if (status.light) options.push(["spacy-xx", t("Rápido · detetor leve (40 MB)")]);
    status.models.filter((m) => m !== "gemma4:e4b").forEach((m) => options.push([m, t("Outro modelo: {m}", { m })]));
    options.push(["rules", t("Só regras (encontra menos)")]);
    select.innerHTML = options.map(([v, label]) => `<option value="${escapeHtml(v)}">${escapeHtml(label)}</option>`).join("");
    model = options[0][0];
    select.value = model;
    $("trust").classList.toggle("bad", !status.ollama && !status.light);
    $("trust-text").textContent = t("Offline · neste computador");
    $("model-note").textContent = status.models.includes("gemma4:e4b")
      ? t("Rigoroso: encontrou todos os dados nos nossos testes (alguns segundos por página). Rápido: instantâneo e leve, mas deixa escapar cerca de 1 em cada 10 dados.")
      : t("Para o modo rigoroso, instale o Ollama e o modelo gemma4:e4b. O modo rápido funciona sem nada instalado.");
    warmUp();
  } catch {
    select.innerHTML = `<option value="rules">${t("Só regras")}</option>`;
    $("trust").classList.add("bad");
    $("trust-text").textContent = t("Servidor local parado");
  }
  $("pop-model").textContent = ENGINE_PT(model);
}
$("model").addEventListener("change", (e) => { model = e.target.value; $("pop-model").textContent = ENGINE_PT(model); warmUp(); });

function togglePop(button, pop) {
  const open = pop.hidden;
  document.querySelectorAll(".pop").forEach((p) => (p.hidden = true));
  document.querySelectorAll("[aria-haspopup]").forEach((b) => b.setAttribute("aria-expanded", "false"));
  pop.hidden = !open;
  button.setAttribute("aria-expanded", String(open));
}
$("trust").addEventListener("click", (e) => { e.stopPropagation(); togglePop($("trust"), $("trust-pop")); });
$("settings").addEventListener("click", (e) => { e.stopPropagation(); togglePop($("settings"), $("settings-pop")); });
document.addEventListener("click", (e) => {
  if (!e.target.closest(".pop")) document.querySelectorAll(".pop").forEach((p) => (p.hidden = true));
  if (!e.target.closest("mark, .hovercard")) $("card").hidden = true;
});

// ---- tabs ----------------------------------------------------------------------------------------------------
function showTab(name) {
  document.querySelectorAll(".tabs button").forEach((t) => t.setAttribute("aria-selected", String(t.dataset.tab === name)));
  document.querySelectorAll(".panel").forEach((p) => (p.hidden = p.id !== name));
}
document.querySelectorAll(".tabs button").forEach((tab) => tab.addEventListener("click", () => showTab(tab.dataset.tab)));

// ---- analysis job (shared by single document and batch) ------------------------------------------------------
async function analyseFile(file, onProgress, cancelRef = {}) {
  const { job } = await (await api("/api/analyze", {
    method: "POST", body: file, headers: { "X-Filename": encodeURIComponent(file.name), "X-Model": model },
  })).json();
  cancelRef.job = job;
  for (;;) {
    await new Promise((r) => setTimeout(r, 400));
    const s = await (await api(`/api/jobs/${job}`)).json();
    onProgress?.(s);
    if (s.state === "done") return s.result;
    if (s.state === "error") throw new Error(tServer(s.error));
    if (s.state === "cancelled") throw new Error("cancelled");
  }
}

// ---- single document: empty -> busy -> review ----------------------------------------------------------------
function showStage(name) {
  $("empty").hidden = name !== "empty";
  $("busy-wrap").hidden = name !== "busy";
  $("review").hidden = name !== "review";
}

const drop = $("drop");
$("pick").addEventListener("click", () => $("file").click());
$("file").addEventListener("change", (e) => e.target.files[0] && analyseOne(e.target.files[0]));
["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((t) => drop.addEventListener(t, () => drop.classList.remove("over")));
drop.addEventListener("drop", (e) => { e.preventDefault(); if (e.dataTransfer.files[0]) analyseOne(e.dataTransfer.files[0]); });
async function sample() {  // in English, an English example (a fictitious UK discharge summary)
  const en = LANG === "en";
  const blob = await (await api(en ? "/api/sample?lang=en" : "/api/sample")).blob();
  analyseOne(new File([blob], en ? "discharge-summary-example.pdf" : "relatorio-admissao-exemplo.pdf", { type: "application/pdf" }));
}
$("sample").addEventListener("click", sample);

function stageList(s, useModel) {
  const stage = s.stage;
  const at = { queued: 0, read: 0, rules: 1, model: 2, review: 3 }[stage] ?? 0;
  const part = stage === "model" && s.total > 1 ? ` · ${t("parte {n} de {total}", { n: s.done + 1, total: s.total })}` : "";
  const steps = [
    t("A ler o documento"),
    t("A procurar números, contactos e moradas"),
    !useModel ? t("Sem detetor: só regras") : model === "spacy-xx" ? t("A procurar nomes com o detetor leve")
      : t("A procurar nomes e organizações com o modelo local") + part,
    t("A preparar a revisão"),
  ];
  return steps.map((label, k) => {
    const cls = !useModel && k === 2 ? "skip" : k < at ? "done" : k === at ? "now" : "";
    return `<li class="${cls}"><span class="s">${k < at ? icon("check") : ""}</span>${escapeHtml(label)}</li>`;
  }).join("");
}

const cancelRef = {};
async function analyseOne(file) {
  showTab("redact");
  showStage("busy");
  fromBatch = null;
  $("busy-name").textContent = file.name;
  $("busy-meta").textContent = `${size(file.size)} · ${ENGINE_PT(model)}`;
  const useModel = model !== "rules";
  const started = Date.now();
  let last = { stage: "queued", done: 0, total: 1 };
  const tick = () => {
    const seconds = Math.round((Date.now() - started) / 1000);
    const left = useModel && model !== "spacy-xx" && last.stage === "model" ? Math.max(5, (last.total - last.done) * 12 - (seconds % 12)) : null;
    $("busy-time").textContent = left ? t("{seconds} s · cerca de {left} s restantes", { seconds, left }) : `${seconds} s`;
  };
  const timer = setInterval(tick, 500);
  const seen = new Set();
  $("live-doc").hidden = true; $("live-counts").innerHTML = ""; $("busy-wrap").classList.add("solo");
  const render = (s) => {
    last = s;
    if (s.lines) liveDoc(s, seen);
    $("stages").innerHTML = stageList(s, useModel);
    const fraction = { queued: 0.02, read: 0.05, rules: 0.15, review: 0.97 }[s.stage] ?? 0.15 + 0.8 * (s.done / Math.max(1, s.total));
    $("meter").style.width = `${Math.round(fraction * 100)}%`;
    tick();
  };
  render(last);
  try {
    const result = await analyseFile(file, render, cancelRef);
    openReview(result);
  } catch (error) {
    showStage("empty");
    if (error.message !== "cancelled") toast(error.message);
  } finally {
    clearInterval(timer);
    $("file").value = "";
  }
}
$("cancel").addEventListener("click", async () => {
  if (cancelRef.job) await api(`/api/jobs/${cancelRef.job}/cancel`, { method: "POST" }).catch(() => {});
});

// The document as it is analysed: its pages appear as soon as they are read, each piece found is struck out as it
// arrives (the rules at once, then each part the model reads), and a beam passes over while the model works.
function liveDoc(s, seen) {
  const pieces = s.partial || [];
  const byLine = {};
  pieces.forEach((p) => (byLine[p.line] ||= []).push(p));
  const pageOf = (i) => (s.pages?.length ? s.pages[i] : 1);
  const pages = {};
  s.lines.forEach((text, i) => {
    let html = "", at = 0;
    for (const p of (byLine[i + 1] || []).sort((a, b) => a.start - b.start)) {
      if (p.start < at) continue;
      const key = `${p.line}:${p.start}`;
      html += escapeHtml(text.slice(at, p.start)) + `<mark class="c-${groupOf(p.why)}${seen.has(key) ? "" : " new"}" style="animation-delay:${seen.has(key) ? 0 : Math.min(seen.size % 40, 40) * 35}ms">${escapeHtml(text.slice(p.start, p.end))}</mark>`;
      seen.add(key);
      at = p.end;
    }
    (pages[pageOf(i)] ||= []).push(`<div class="ln">${html + escapeHtml(text.slice(at))}</div>`);
  });
  const key = `${pieces.length}:${s.lines.length}`;
  if ($("live-pages").dataset.key !== key) {
    $("live-pages").dataset.key = key;
    $("live-pages").innerHTML = Object.keys(pages).map(Number).sort((a, b) => a - b).map((n) => `<section class="page">${pages[n].join("")}</section>`).join("");
  }
  $("live-doc").hidden = false;
  $("busy-wrap").classList.remove("solo");
  $("live-doc").classList.toggle("scanning", s.stage === "model");
  const counts = {};
  pieces.forEach((p) => { counts[groupOf(p.why)] = (counts[groupOf(p.why)] || 0) + 1; });
  $("live-counts").innerHTML = Object.entries(counts).map(([g, n]) => `<li class="c-${g}"><b>${n}</b>${GROUPS[g].name}</li>`).join("");
}

// ---- review --------------------------------------------------------------------------------------------------
function openReview(result, item = null) {
  state = result;
  state.pieces.forEach((p) => (p.hidden ??= true));
  fromBatch = item;
  preview = false;
  current = -1;
  showTab("redact");
  showStage("review");
  $("live-pages").innerHTML = ""; delete $("live-pages").dataset.key; // its marks must not mix with the review's
  $("back-batch").hidden = !item;
  $("doc-name").textContent = state.name;
  const engine = ENGINE_PT(state.model === "regras" ? "rules" : state.model);
  $("doc-meta").textContent = t("{kind} · {lines} linhas · analisado em {seconds} s com {engine}", { kind: t(KIND_PT[state.kind]), lines: state.lines.length, seconds: state.seconds, engine });
  $("export-label").textContent = t({ pdf: "Exportar PDF rasurado", scan: "Exportar PDF rasurado", docx: "Exportar Word rasurado" }[state.kind] || "Exportar texto rasurado");
  render();
  window.scrollTo({ top: 0 });
}

function render() {
  const byLine = {};
  state.pieces.forEach((p) => (byLine[p.line] ||= []).push(p));
  order = [...state.pieces].sort((a, b) => a.line - b.line || a.start - b.start).map((p) => p.id);
  const pageOf = (i) => (state.pages.length ? state.pages[i] : 1);
  const pages = {};
  state.lines.forEach((text, i) => {
    let html = "", at = 0;
    for (const p of (byLine[i + 1] || []).sort((a, b) => a.start - b.start)) {
      if (p.start < at) continue;
      const label = t(WHY_PT[p.why] || p.why);
      html += escapeHtml(text.slice(at, p.start)) +
        `<mark data-id="${p.id}" data-label="${escapeHtml(label)}" class="c-${groupOf(p.why)}${p.hidden ? "" : " kept"}${order[current] === p.id ? " current" : ""}">${escapeHtml(text.slice(p.start, p.end))}</mark>`;
      at = p.end;
    }
    (pages[pageOf(i)] ||= []).push(`<div class="ln" data-line="${i + 1}">${html + escapeHtml(text.slice(at))}</div>`);
  });
  const numbers = Object.keys(pages).map(Number).sort((a, b) => a - b);
  $("pages").className = `pages${preview ? " preview" : ""}`;
  $("pages").innerHTML = numbers.map((n, k) =>
    `<section class="page">${pages[n].join("")}<footer>${t("Página {n} de {total}", { n: k + 1, total: numbers.length })}</footer></section>`).join("");
  $("preview").setAttribute("aria-pressed", String(preview));
  $("position").textContent = `${current < 0 ? 0 : current + 1}/${order.length}`;
  renderSide();
}

function renderSide() {
  const hidden = state.pieces.filter((p) => p.hidden);
  $("count-hidden").textContent = hidden.length;
  $("count-total").textContent = state.pieces.length;
  const counts = Object.keys(GROUPS).map((key) => {
    const items = state.pieces.filter((p) => groupOf(p.why) === key);
    return { key, items, on: items.filter((p) => p.hidden).length };
  }).filter((g) => g.items.length);
  $("stack").innerHTML = counts.map((g) => `<i class="c-${g.key}" style="width:${(g.on / Math.max(1, state.pieces.length)) * 100}%;background:var(--c)"></i>`).join("");
  $("categories").innerHTML = counts.map((g) => `<li class="c-${g.key}"><span class="dot"></span>${GROUPS[g.key].name}
      <span class="n">${g.on}/${g.items.length}</span>
      <label class="switch" title="${t("Ocultar todos")}"><input type="checkbox" data-group="${g.key}" ${g.on === g.items.length ? "checked" : ""}
        ${g.on && g.on < g.items.length ? 'data-mixed="1"' : ""} aria-label="${t("Ocultar {name}", { name: GROUPS[g.key].name })}"><span></span></label></li>`).join("")
    || `<li class="caption">${t("Nenhum dado pessoal encontrado. Selecione texto para ocultar à mão.")}</li>`;
  document.querySelectorAll("[data-mixed]").forEach((box) => (box.indeterminate = true));
}

$("categories").addEventListener("change", (e) => {
  const group = e.target.dataset.group;
  state.pieces.forEach((p) => { if (groupOf(p.why) === group) p.hidden = e.target.checked; });
  render();
});

function piece(id) { return state.pieces.find((p) => p.id === id); }

function openCard(mark) {
  const p = piece(Number(mark.dataset.id));
  const same = state.pieces.filter((q) => q.text === p.text);
  const card = $("card");
  card.className = `hovercard c-${groupOf(p.why)}`;
  card.innerHTML = `<div class="what"><i></i>${escapeHtml(t(WHY_PT[p.why] || p.why))}<span class="caption">· ${t(SOURCE_PT[p.source] || p.source)}</span></div>
    <div class="val">${escapeHtml(p.text)}</div>
    <button class="btn small" data-act="toggle">${icon(p.hidden ? "eye" : "eye-off")}${t(p.hidden ? "Manter visível" : "Ocultar")}</button>
    ${same.length > 1 ? `<button class="btn small" data-act="all">${t(p.hidden ? "Manter visíveis as {n} ocorrências" : "Ocultar as {n} ocorrências", { n: same.length })}</button>` : ""}`;
  card.dataset.id = p.id;
  const box = mark.getBoundingClientRect(), canvas = document.querySelector(".canvas").getBoundingClientRect();
  card.style.left = `${Math.min(Math.max(8, box.left - canvas.left), canvas.width - 270)}px`;
  card.style.top = `${box.bottom - canvas.top + 8}px`;
  card.hidden = false;
}
$("card").addEventListener("click", (e) => {
  const act = e.target.closest("button")?.dataset.act;
  if (!act) return;
  const p = piece(Number($("card").dataset.id));
  const value = !p.hidden;
  (act === "all" ? state.pieces.filter((q) => q.text === p.text) : [p]).forEach((q) => (q.hidden = value));
  $("card").hidden = true;
  render();
});

$("pages").addEventListener("click", (e) => {
  const mark = e.target.closest("mark");
  if (!mark || preview || String(window.getSelection())) return;
  e.stopPropagation();
  current = order.indexOf(Number(mark.dataset.id));
  render();
  openCard(document.querySelector(`mark[data-id="${mark.dataset.id}"]`));
});

function go(step) {
  if (!order.length) return;
  current = (current + step + order.length) % order.length;
  $("card").hidden = true;
  render();
  document.querySelector(`mark[data-id="${order[current]}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" });
}
$("next").addEventListener("click", () => go(1));
$("prev").addEventListener("click", () => go(-1));
$("preview").addEventListener("click", () => { preview = !preview; $("card").hidden = true; render(); });

document.addEventListener("keydown", (e) => {
  if ($("review").hidden || $("redact").hidden || e.target.closest?.("input, textarea, select, button") || e.metaKey || e.ctrlKey) return;
  if (e.key === "j" || e.key === "ArrowDown") { e.preventDefault(); go(1); }
  else if (e.key === "k" || e.key === "ArrowUp") { e.preventDefault(); go(-1); }
  else if (e.key === "p") { preview = !preview; render(); }
  else if (e.key === " " && current >= 0) { e.preventDefault(); const p = piece(order[current]); p.hidden = !p.hidden; render(); }
  else if (e.key === "Escape") { $("card").hidden = true; $("done").hidden = true; }
});

// select text inside one line -> "Ocultar seleção"
let pending = null;
document.addEventListener("selectionchange", () => {
  const selection = window.getSelection();
  const button = $("add-selection");
  pending = null;
  button.hidden = true;
  if (!state || preview || $("review").hidden || selection.isCollapsed || !selection.rangeCount) return;
  const range = selection.getRangeAt(0);
  const start = range.startContainer.parentElement?.closest("[data-line]");
  const end = range.endContainer.parentElement?.closest("[data-line]");
  if (!start || start !== end) return;
  const offset = (node, at) => { const r = document.createRange(); r.setStart(start, 0); r.setEnd(node, at); return r.toString().length; };
  let a = offset(range.startContainer, range.startOffset), b = offset(range.endContainer, range.endOffset);
  const line = Number(start.dataset.line), text = state.lines[line - 1];
  while (a < b && /\s/.test(text[a])) a++;
  while (b > a && /\s/.test(text[b - 1])) b--;
  if (a >= b) return;
  pending = { line, a, b };
  const box = range.getBoundingClientRect(), canvas = document.querySelector(".canvas").getBoundingClientRect();
  button.style.left = `${Math.max(8, box.left - canvas.left)}px`;
  button.style.top = `${box.bottom - canvas.top + 6}px`;
  button.hidden = false;
});
$("add-selection").addEventListener("mousedown", (e) => e.preventDefault()); // keep the selection alive
$("add-selection").addEventListener("click", () => {
  if (!pending) return;
  let { line, a, b } = pending;
  const overlapping = state.pieces.filter((p) => p.line === line && p.start < b && a < p.end);
  overlapping.forEach((p) => { a = Math.min(a, p.start); b = Math.max(b, p.end); });
  state.pieces = state.pieces.filter((p) => !overlapping.includes(p));
  const id = Math.max(-1, ...state.pieces.map((p) => p.id)) + 1;
  state.pieces.push({ id, line, start: a, end: b, text: state.lines[line - 1].slice(a, b), why: "manual", source: "manual", hidden: true });
  if (fromBatch) fromBatch.result = state;
  window.getSelection().removeAllRanges();
  render();
});

// ---- export --------------------------------------------------------------------------------------------------
async function download(path, body, fallback) {
  const response = await api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const header = response.headers.get("Content-Disposition") || "";
  const name = decodeURIComponent(/filename\*=UTF-8''([^;]+)/.exec(header)?.[1] || fallback);
  const blob = await response.blob();
  if (window.pywebview?.api?.save) { // Mac app: native "Save as" dialog
    const data = await new Promise((r) => { const f = new FileReader(); f.onload = () => r(f.result.split(",")[1]); f.readAsDataURL(blob); });
    const path = await window.pywebview.api.save(name, data);
    if (!path) throw new Error(t("Exportação cancelada."));
    return path.split("/").pop();
  }
  const url = URL.createObjectURL(blob);
  Object.assign(document.createElement("a"), { href: url, download: name }).click();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
  return name;
}

async function exportAs(format) {
  try {
    const name = await download("/api/export", { doc: state.doc, format, pieces: state.pieces }, `rasura.${format}`);
    if (format === "file") showDone(name);
    else toast(t("Guardado: {name}", { name }));
  } catch (error) {
    toast(error.message);
  }
}
$("export-file").addEventListener("click", () => exportAs("file"));
$("export-txt").addEventListener("click", () => exportAs("txt"));
$("export-log").addEventListener("click", () => exportAs("log"));
$("restart").addEventListener("click", () => { state = null; showStage("empty"); });
$("back-batch").addEventListener("click", () => { showTab("batch"); renderBatch(); });

function showDone(name) {
  const hidden = state.pieces.filter((p) => p.hidden);
  const groups = [...new Set(hidden.map((p) => GROUPS[groupOf(p.why)].name))];
  $("done-sub").textContent = t("{n} dados ocultados · {name}", { n: hidden.length, name });
  const rows = [
    [t("Data"), new Date().toLocaleString(LANG === "pt" ? "pt-PT" : "en-GB", { dateStyle: "short", timeStyle: "short" })],
    [t("Modelo"), ENGINE_PT(state.model === "regras" ? "rules" : state.model)],
    [t("Categorias"), groups.join(", ") || "—"],
    [t("Mantidos visíveis"), String(state.pieces.length - hidden.length)],
  ];
  if (state.kind !== "txt") rows.push([t("Texto original"), t(state.kind === "scan" ? "píxeis apagados" : "removido, não tapado")]);
  $("done-receipt").innerHTML = rows.map(([k, v]) => `<dt>${k}</dt><dd>${escapeHtml(v)}</dd>`).join("");
  $("done").hidden = false;
  $("done-new").focus();
}
$("done-log").addEventListener("click", () => exportAs("log"));
$("done-new").addEventListener("click", () => { $("done").hidden = true; state = null; showStage("empty"); });
$("done-back").addEventListener("click", () => ($("done").hidden = true));

// ---- batch ---------------------------------------------------------------------------------------------------
let batchRunning = false;
$("batch-pick").addEventListener("click", () => $("batch-files").click());
$("batch-drop").addEventListener("click", () => $("batch-files").click());
$("batch-files").addEventListener("change", (e) => { addBatch([...e.target.files]); e.target.value = ""; });
["dragenter", "dragover"].forEach((t) => $("batch-drop").addEventListener(t, (e) => { e.preventDefault(); $("batch-drop").classList.add("over"); }));
["dragleave", "drop"].forEach((t) => $("batch-drop").addEventListener(t, () => $("batch-drop").classList.remove("over")));
$("batch-drop").addEventListener("drop", (e) => { e.preventDefault(); addBatch([...e.dataTransfer.files]); });

function addBatch(files) {
  files.filter((f) => /\.(pdf|docx|txt|md)$/i.test(f.name)).forEach((file) =>
    batch.push({ id: batch.length, file, status: "queued", result: null, error: null, progress: "" }));
  renderBatch();
  runBatch();
}

async function runBatch() {
  if (batchRunning) return;
  batchRunning = true;
  for (let item = batch.find((b) => b.status === "queued"); item; item = batch.find((b) => b.status === "queued")) {
    item.status = "running";
    renderBatch();
    try {
      item.result = await analyseFile(item.file, (s) => {
        item.progress = s.stage === "model" && s.total > 1 ? `${s.done + 1}/${s.total}` : "";
        renderBatch();
      });
      item.result.pieces.forEach((p) => (p.hidden = true));
      item.status = "done";
    } catch (error) {
      item.status = "error";
      item.error = error.message;
    }
    renderBatch();
  }
  batchRunning = false;
  renderBatch();
}

function renderBatch() {
  $("batch-table-wrap").hidden = !batch.length;
  const done = batch.filter((b) => b.status === "done");
  $("batch-export").disabled = !done.length || batchRunning;
  $("batch-meter").style.width = `${(batch.filter((b) => ["done", "error"].includes(b.status)).length / Math.max(1, batch.length)) * 100}%`;
  $("batch-rows").innerHTML = batch.map((b) => {
    const chip = { queued: `<span class="chip">${t("Na fila")}</span>`, running: `<span class="chip run">${t("A analisar {progress}", { progress: b.progress })}</span>`,
      done: `<span class="chip ok">${icon("check")}${t("Pronto")}</span>`, error: `<span class="chip err" title="${escapeHtml(b.error || "")}">${t("Erro")}</span>` }[b.status];
    const hidden = b.result ? b.result.pieces.filter((p) => p.hidden).length : "—";
    return `<tr><td><span class="fname">${icon("file")}${escapeHtml(b.file.name)}</span><span class="caption">${size(b.file.size)}</span></td>
      <td>${b.result ? t(KIND_PT[b.result.kind]) : escapeHtml(b.file.name.split(".").pop().toUpperCase())}</td><td>${chip}</td>
      <td class="num">${hidden}</td><td>${b.status === "done" ? `<button class="link" data-review="${b.id}">${t("Rever")}</button>` : ""}</td></tr>`;
  }).join("");
}
$("batch-rows").addEventListener("click", (e) => {
  const id = e.target.closest("[data-review]")?.dataset.review;
  if (id !== undefined) { const item = batch[Number(id)]; openReview(item.result, item); }
});
$("batch-export").addEventListener("click", async () => {
  try {
    const items = batch.filter((b) => b.status === "done").map((b) => ({ doc: b.result.doc, pieces: b.result.pieces }));
    const name = await download("/api/zip", { docs: items }, "rasura-lote.zip");
    toast(t("Guardado: {name}", { name }));
  } catch (error) {
    toast(error.message);
  }
});

// ---- AI gateway ----------------------------------------------------------------------------------------------
function step(n) {
  [1, 2, 3].forEach((k) => ($(`st-${k}`).className = k < n ? "done" : k === n ? "on" : ""));
}
const groupOfPlaceholder = (ph) => PLACEHOLDER_GROUP[ph.replace(/_\d+$/, "")] || "number";

$("g-protect").addEventListener("click", async () => {
  const text = $("g-input").value;
  if (!text.trim()) return toast(t("Cole primeiro um texto."));
  const button = $("g-protect");
  button.disabled = true;
  button.lastChild.textContent = t("A proteger…");
  try {
    const result = await (await api("/api/protect", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text, model, lang: LANG }),
    })).json();
    mapping = result.mapping;
    $("g-safe").dataset.text = result.text;
    $("g-safe").innerHTML = escapeHtml(result.text).replace(/\[([A-Z_]+_\d+)\]/g, (m, ph) =>
      `<span class="ph c-${groupOfPlaceholder(ph)}" title="${escapeHtml(mapping[m] || "")}">${ph}</span>`);
    $("g-count").textContent = Object.keys(mapping).length;
    $("g-map").innerHTML = Object.entries(mapping).map(([k, v]) => `<tr><td>${escapeHtml(k)}</td><td>${escapeHtml(v)}</td></tr>`).join("")
      || `<tr><td>${t("Nenhum dado pessoal encontrado.")}</td></tr>`;
    $("g-copy").disabled = false;
    step(2);
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = false;
    button.lastChild.textContent = t("Proteger texto");
  }
});

async function copy(text, button) {
  try { await navigator.clipboard.writeText(text); }
  catch { return toast(t("Não foi possível copiar: selecione o texto e use Cmd+C.")); }
  const label = button.querySelector("span");
  label.textContent = t("Copiado");
  setTimeout(() => (label.textContent = t("Copiar")), 1500);
}
$("g-copy").addEventListener("click", async () => {
  await copy($("g-safe").dataset.text || "", $("g-copy"));
  $("g-step3").hidden = false;
  step(3);
  $("g-answer").focus();
});

$("g-restore").addEventListener("click", () => {
  let html = escapeHtml($("g-answer").value);
  // longest placeholders first so [PESSOA_1] never eats part of [PESSOA_10]; also accept the label without brackets
  for (const [placeholder, real] of Object.entries(mapping).sort((a, b) => b[0].length - a[0].length)) {
    const mark = `<span class="restored">${escapeHtml(real)}</span>`;
    html = html.split(escapeHtml(placeholder)).join(mark).split(placeholder.slice(1, -1)).join(mark);
  }
  $("g-final").innerHTML = html || `<span class="caption">${t("A resposta final aparece aqui.")}</span>`;
  $("g-copy-final").disabled = !$("g-answer").value.trim();
});
$("g-copy-final").addEventListener("click", () => copy($("g-final").innerText, $("g-copy-final")));
$("g-clear").addEventListener("click", () => {
  mapping = {};
  ["g-input", "g-answer"].forEach((id) => ($(id).value = ""));
  $("g-safe").innerHTML = `<span class="caption">${t("O texto protegido aparece aqui, com etiquetas no lugar dos dados pessoais.")}</span>`;
  $("g-final").innerHTML = `<span class="caption">${t("A resposta final aparece aqui.")}</span>`;
  $("g-map").innerHTML = "";
  $("g-count").textContent = "0";
  $("g-copy").disabled = $("g-copy-final").disabled = true;
  $("g-step3").hidden = true;
  step(1);
  toast(t("Correspondências apagadas."));
});

// ---- start ---------------------------------------------------------------------------------------------------
loadStatus().then(() => {
  // #exemplo opens the example straight away; #exemplo=rules picks the engine (used for screenshots)
  const [key, chosen] = location.hash.slice(1).split("=");
  if (key === "exemplo") { if (chosen) { model = chosen; $("model").value = chosen; } sample(); }
  if (key === "lote") showTab("batch");
  if (key === "ia") showTab("gateway");
});
