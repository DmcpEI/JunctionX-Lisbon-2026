// Rasura front end: no libraries, no network calls except to the local server.
const $ = (id) => document.getElementById(id);
const GROUPS = {
  person: { name: "Nomes", whys: ["person name"] },
  contact: { name: "Contactos", whys: ["phone", "email", "online handle or ip address", "ip address"] },
  place: { name: "Moradas e datas de nascimento", whys: ["street or door number", "street", "postal code", "date of birth"] },
  org: { name: "Organizações", whys: ["employer or school"] },
  number: { name: "Números e códigos", whys: [] }, // everything else the engine finds
  other: { name: "Adicionados à mão", whys: ["manual"] },
};
const groupOf = (why) => Object.keys(GROUPS).find((g) => GROUPS[g].whys.includes(why)) || "number";
const WHY_PT = {
  "person name": "nome", "date of birth": "data de nascimento", "street or door number": "morada", street: "morada", "postal code": "código postal",
  phone: "telefone", email: "email", iban: "IBAN", "ip address": "endereço IP", "online handle or ip address": "utilizador / IP",
  "id or account number": "número de identificação", "id number": "número de identificação", "long number": "número longo",
  "citizen card": "cartão de cidadão", card: "cartão bancário", "card number, expiry or cvv": "cartão bancário",
  "card expiry": "validade do cartão", cvv: "CVV", "insurance policy number": "apólice", "biometric id": "biometria",
  "licence number": "cédula / licença", "record or reference number": "referência / processo", code: "referência",
  "employer or school": "organização", "vehicle plate": "matrícula", manual: "adicionado à mão",
};
const SOURCE_PT = { rule: "regra", llm: "modelo local", consistency: "repetição de nome", manual: "à mão" };

let state = null; // {doc, name, kind, lines, pieces: [{id, line, start, end, text, why, source, hidden}]}
let view = "review";
let mapping = {};

const escapeHtml = (s) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

function toast(message) {
  const t = $("toast");
  t.textContent = message;
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (t.hidden = true), 3500);
}

async function api(path, options = {}) {
  const response = await fetch(path, options);
  if (!response.ok) {
    let message = `Erro ${response.status}`;
    try { message = (await response.json()).error || message; } catch { /* not JSON */ }
    throw new Error(message);
  }
  return response;
}

// ---- engine status -------------------------------------------------------------------------------------------
async function loadStatus() {
  const select = $("model");
  try {
    const status = await (await api("/api/status")).json();
    const models = status.models;
    select.innerHTML = models.map((m) => `<option value="${escapeHtml(m)}">${escapeHtml(m)}</option>`).join("") +
      `<option value="rules">Só regras (instantâneo)</option>`;
    select.value = models.includes("gemma4:e4b") ? "gemma4:e4b" : models[0] || "rules";
    $("status").textContent = status.ollama ? "Local · modelo ativo" : "Ollama desligado · só regras";
    $("status").className = `pill ${status.ollama ? "ok" : "bad"}`;
  } catch {
    select.innerHTML = `<option value="rules">Só regras</option>`;
    $("status").textContent = "Servidor local indisponível";
    $("status").className = "pill bad";
  }
}

// ---- tabs ----------------------------------------------------------------------------------------------------
document.querySelectorAll(".tabs button").forEach((tab) =>
  tab.addEventListener("click", () => {
    document.querySelectorAll(".tabs button").forEach((t) => t.setAttribute("aria-selected", String(t === tab)));
    document.querySelectorAll(".panel").forEach((p) => (p.hidden = p.id !== tab.dataset.tab));
  }));

// ---- upload and analysis -------------------------------------------------------------------------------------
const drop = $("drop");
$("pick").addEventListener("click", (e) => { e.stopPropagation(); $("file").click(); });
drop.addEventListener("click", () => $("file").click());
drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
drop.addEventListener("dragleave", () => drop.classList.remove("over"));
drop.addEventListener("drop", (e) => {
  e.preventDefault();
  drop.classList.remove("over");
  if (e.dataTransfer.files[0]) analyse(e.dataTransfer.files[0]);
});
$("file").addEventListener("change", (e) => e.target.files[0] && analyse(e.target.files[0]));
async function sample() {
  const blob = await (await api("/api/sample")).blob();
  analyse(new File([blob], "relatorio-admissao-exemplo.pdf", { type: "application/pdf" }));
}
$("sample").addEventListener("click", (e) => { e.stopPropagation(); sample(); });

async function analyse(file) {
  const model = $("model").value;
  drop.hidden = true;
  $("review").hidden = true;
  $("busy").hidden = false;
  $("busy-text").textContent = model === "rules" ? "A procurar dados com regras…" : `A analisar localmente com ${model}…`;
  const started = Date.now();
  const timer = setInterval(() => ($("elapsed").textContent = `${Math.round((Date.now() - started) / 1000)} s`), 500);
  try {
    const result = await (await api("/api/analyze", {
      method: "POST", body: file,
      headers: { "X-Filename": encodeURIComponent(file.name), "X-Model": model },
    })).json();
    state = { ...result, pieces: result.pieces.map((p) => ({ ...p, hidden: true })) };
    view = "review";
    showReview();
  } catch (error) {
    toast(error.message);
    drop.hidden = false;
  } finally {
    clearInterval(timer);
    $("busy").hidden = true;
    $("file").value = "";
  }
}

// ---- review --------------------------------------------------------------------------------------------------
function showReview() {
  $("review").hidden = false;
  $("doc-name").textContent = state.name;
  const engine = state.model === "regras" ? "só regras" : state.model;
  $("doc-meta").textContent = `${state.lines.length} linhas · analisado em ${state.seconds} s com ${engine} · neste computador`;
  $("export-pdf").disabled = state.kind !== "pdf";
  $("export-pdf").title = state.kind === "pdf" ? "" : "Disponível para documentos PDF";
  render();
}

function render() {
  const byLine = {};
  state.pieces.forEach((p) => (byLine[p.line] ||= []).push(p));
  $("lines").className = `lines ${view === "final" ? "final" : ""}`;
  $("lines").innerHTML = state.lines.map((text, i) => {
    let html = "", at = 0;
    for (const p of (byLine[i + 1] || []).sort((a, b) => a.start - b.start)) {
      if (p.start < at) continue;
      const label = `${WHY_PT[p.why] || p.why} · ${SOURCE_PT[p.source] || p.source}${p.hidden ? "" : " · mantido visível"}`;
      html += escapeHtml(text.slice(at, p.start)) +
        `<mark data-id="${p.id}" class="c-${groupOf(p.why)} ${p.hidden ? "" : "kept"}" title="${escapeHtml(label)}">${escapeHtml(text.slice(p.start, p.end))}</mark>`;
      at = p.end;
    }
    return `<div data-line="${i + 1}">${html + escapeHtml(text.slice(at))}</div>`;
  }).join("");
  renderSummary();
}

function renderSummary() {
  const hidden = state.pieces.filter((p) => p.hidden).length;
  $("count-hidden").textContent = hidden;
  $("count-total").textContent = state.pieces.length;
  $("categories").innerHTML = Object.entries(GROUPS).map(([key, group]) => {
    const items = state.pieces.filter((p) => groupOf(p.why) === key);
    if (!items.length) return "";
    const on = items.filter((p) => p.hidden).length;
    return `<li><label class="c-${key}"><input type="checkbox" data-group="${key}" ${on === items.length ? "checked" : ""}
      ${on && on < items.length ? 'data-mixed="1"' : ""}><span class="dot"></span>${group.name}<span class="n">${on}/${items.length}</span></label></li>`;
  }).join("");
  document.querySelectorAll("[data-mixed]").forEach((box) => (box.indeterminate = true));
}

$("categories").addEventListener("change", (e) => {
  const group = e.target.dataset.group;
  state.pieces.forEach((p) => { if (groupOf(p.why) === group) p.hidden = e.target.checked; });
  render();
});

$("lines").addEventListener("click", (e) => {
  const mark = e.target.closest("mark");
  if (!mark || view === "final" || String(window.getSelection())) return;
  const piece = state.pieces.find((p) => p.id === Number(mark.dataset.id));
  piece.hidden = !piece.hidden;
  render();
});

["view-review", "view-final"].forEach((id) => $(id).addEventListener("click", () => {
  view = id === "view-final" ? "final" : "review";
  $("view-review").classList.toggle("on", view === "review");
  $("view-final").classList.toggle("on", view === "final");
  render();
}));

// select text inside one line -> "Ocultar seleção"
let pending = null;
document.addEventListener("selectionchange", () => {
  const selection = window.getSelection();
  const button = $("add-selection");
  pending = null;
  button.hidden = true;
  if (!state || view === "final" || selection.isCollapsed || !selection.rangeCount) return;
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
  const box = range.getBoundingClientRect(), doc = document.querySelector(".doc").getBoundingClientRect();
  button.style.left = `${Math.max(8, box.left - doc.left)}px`;
  button.style.top = `${box.bottom - doc.top + 6}px`;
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
  window.getSelection().removeAllRanges();
  render();
});

// ---- export --------------------------------------------------------------------------------------------------
async function exportAs(format) {
  try {
    const response = await api("/api/export", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ doc: state.doc, format, pieces: state.pieces }),
    });
    const name = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") || "")?.[1] || `rasura.${format}`;
    const url = URL.createObjectURL(await response.blob());
    Object.assign(document.createElement("a"), { href: url, download: name }).click();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
    toast(`Guardado: ${name}`);
  } catch (error) {
    toast(error.message);
  }
}
$("export-pdf").addEventListener("click", () => exportAs("pdf"));
$("export-txt").addEventListener("click", () => exportAs("txt"));
$("export-log").addEventListener("click", () => exportAs("log"));
$("restart").addEventListener("click", () => {
  state = null;
  $("review").hidden = true;
  drop.hidden = false;
});

// ---- AI gateway ----------------------------------------------------------------------------------------------
$("g-protect").addEventListener("click", async () => {
  const text = $("g-input").value;
  if (!text.trim()) return toast("Cole primeiro um texto.");
  const button = $("g-protect");
  button.disabled = true;
  button.textContent = "A proteger…";
  try {
    const result = await (await api("/api/protect", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, model: $("model").value }),
    })).json();
    mapping = result.mapping;
    $("g-safe").value = result.text;
    $("g-map").innerHTML = Object.entries(mapping).map(([k, v]) => `<tr><td>${escapeHtml(k)}</td><td>${escapeHtml(v)}</td></tr>`).join("")
      || "<tr><td>Nenhum dado pessoal encontrado.</td></tr>";
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = false;
    button.textContent = "Proteger";
  }
});

$("g-copy").addEventListener("click", async () => {
  try { await navigator.clipboard.writeText($("g-safe").value); toast("Copiado. Já pode colar na IA."); }
  catch { $("g-safe").select(); toast("Selecionado: use Cmd/Ctrl+C."); }
});

$("g-restore").addEventListener("click", () => {
  let text = $("g-answer").value;
  // longest placeholders first so [PESSOA_1] never eats part of [PESSOA_10]; also accept the label without brackets
  for (const [placeholder, real] of Object.entries(mapping).sort((a, b) => b[0].length - a[0].length)) {
    text = text.split(placeholder).join(real).split(placeholder.slice(1, -1)).join(real);
  }
  $("g-final").value = text;
});

loadStatus().then(() => {
  // #exemplo opens the example straight away; #exemplo=rules picks the engine (used for screenshots)
  const [key, model] = location.hash.slice(1).split("=");
  if (key === "exemplo") { if (model) $("model").value = model; sample(); }
});
