// Interface language. Portuguese is the source text; English is looked up by the exact Portuguese string.
const LANG = (() => {
  try { const saved = localStorage.getItem("rasura.lang"); if (saved === "pt" || saved === "en") return saved; } catch { /* storage blocked */ }
  return /^pt/i.test(navigator.language || "") ? "pt" : "en";
})();

const EN = {
  // header
  "Modos": "Modes", "Rasurar documento": "Redact document", "Lote": "Batch", "Perguntar à IA com segurança": "Ask AI safely",
  "Offline · neste computador": "Offline · on this computer", "Servidor local parado": "Local server stopped",
  "Definições": "Settings", "Privacidade": "Privacy", "Idioma": "Language",
  "O que acontece aos seus ficheiros": "What happens to your files",
  "Os ficheiros são analisados por um modelo instalado neste computador. Nenhum dado é enviado para a internet.":
    "Files are analysed by a model installed on this computer. No data is sent to the internet.",
  "Modelo": "Model", "Servidor": "Server", "127.0.0.1 (só este computador)": "127.0.0.1 (this computer only)",
  "Ligações externas": "External connections", "nenhuma": "none", "Ficheiros guardados": "Files saved", "nenhum, até exportar": "none until you export",
  "Modelo de análise": "Analysis model",
  "Modelos maiores encontram mais dados, mas demoram mais.": "Larger models find more data but take longer.",
  // engines
  "Rigoroso · Gemma 4": "Strict · Gemma 4", "Rápido · detetor leve": "Fast · light detector", "Só regras": "Rules only",
  "Rigoroso · Gemma 4 (recomendado)": "Strict · Gemma 4 (recommended)", "Rápido · detetor leve (40 MB)": "Fast · light detector (40 MB)",
  "Outro modelo: {m}": "Other model: {m}", "Só regras (encontra menos)": "Rules only (finds less)",
  "Rigoroso: encontrou todos os dados nos nossos testes (alguns segundos por página). Rápido: instantâneo e leve, mas deixa escapar cerca de 1 em cada 10 dados.":
    "Strict: found every item in our tests (a few seconds per page). Fast: instant and light, but misses about 1 in 10 items.",
  "Para o modo rigoroso, instale o Ollama e o modelo gemma4:e4b. O modo rápido funciona sem nada instalado.":
    "For Strict mode, install Ollama and the gemma4:e4b model. Fast mode works with nothing installed.",
  // start screen
  "Arraste um documento para aqui": "Drag a document here",
  "PDF, Word ou texto, incluindo digitalizações. A análise é feita neste computador.": "PDF, Word or text, including scans. The analysis runs on this computer.",
  "Escolher ficheiro": "Choose file", "Experimentar com um exemplo": "Try an example",
  "Sem internet": "No internet", "Funciona com o computador desligado da rede.": "Works with the computer disconnected from the network.",
  "Apagado de facto": "Truly erased", "No PDF e no Word o texto é removido, não tapado.": "In PDF and Word files the text is removed, not covered up.",
  "Registo de auditoria": "Audit log", "O que foi ocultado e porquê, sem guardar os dados.": "What was hidden and why, without storing the data.",
  // analysis
  "Cancelar": "Cancel", "O modelo corre neste computador. Pode desligar a internet.": "The model runs on this computer. You can disconnect from the internet.",
  "A ler o documento": "Reading the document", "A procurar números, contactos e moradas": "Looking for numbers, contacts and addresses",
  "Sem detetor: só regras": "No detector: rules only", "A procurar nomes com o detetor leve": "Looking for names with the light detector",
  "A procurar nomes e organizações com o modelo local": "Looking for names and organisations with the local model",
  "parte {n} de {total}": "part {n} of {total}", "A preparar a revisão": "Preparing the review",
  "{seconds} s · cerca de {left} s restantes": "{seconds} s · about {left} s left",
  // review
  "Navegar entre dados": "Move between items", "Anterior (K)": "Previous (K)", "Seguinte (J)": "Next (J)",
  "Pré-visualizar": "Preview", "Ocultar seleção": "Hide selection", "Vai ocultar": "Will hide", "de": "of",
  "dados encontrados neste documento": "items found in this document",
  "Reveja antes de exportar: a deteção automática pode falhar. Clique num destaque para o manter visível; selecione texto para ocultar mais.":
    "Review before exporting: automatic detection can miss things. Click a highlight to keep it visible; select text to hide more.",
  "Atalhos:": "Shortcuts:", "navegar ·": "navigate ·", "Espaço": "Space", "ocultar ·": "hide ·", "pré-visualizar": "preview",
  "Exportar PDF rasurado": "Export redacted PDF", "Exportar Word rasurado": "Export redacted Word file", "Exportar texto rasurado": "Export redacted text",
  "Texto (.txt)": "Text (.txt)", "Registo (.json)": "Log (.json)", "Analisar outro documento": "Analyse another document",
  "{kind} · {lines} linhas · analisado em {seconds} s com {engine}": "{kind} · {lines} lines · analysed in {seconds} s with {engine}",
  "Página {n} de {total}": "Page {n} of {total}", "Ocultar todos": "Hide all", "Ocultar {name}": "Hide {name}",
  "Nenhum dado pessoal encontrado. Selecione texto para ocultar à mão.": "No personal data found. Select text to hide it by hand.",
  "Manter visível": "Keep visible", "Ocultar": "Hide", "Manter visíveis as {n} ocorrências": "Keep all {n} visible", "Ocultar as {n} ocorrências": "Hide all {n}",
  // categories, kinds of data, sources, file kinds
  "Nomes": "Names", "Contactos": "Contacts", "Moradas e nascimento": "Addresses and dates of birth", "Organizações": "Organisations",
  "Números e códigos": "Numbers and codes", "Adicionados à mão": "Added by hand",
  "Nome": "Name", "Data de nascimento": "Date of birth", "Morada": "Address", "Código postal": "Postcode", "Telefone": "Phone",
  "Endereço IP": "IP address", "Utilizador / IP": "Username / IP", "N.º de identificação": "ID number", "Número longo": "Long number",
  "Cartão de Cidadão": "Citizen Card", "Cartão bancário": "Bank card", "Validade do cartão": "Card expiry", "Apólice": "Insurance policy",
  "Biometria": "Biometric ID", "Cédula / licença": "Licence number", "Referência / processo": "Reference / case number", "Referência": "Reference",
  "Organização": "Organisation", "Matrícula": "Number plate", "Adicionado à mão": "Added by hand",
  "regra": "rule", "modelo local": "local model", "nome repetido": "repeated name", "à mão": "by hand",
  "PDF digitalizado": "Scanned PDF", "Texto": "Text",
  // export and receipt
  "Exportação cancelada.": "Export cancelled.", "Guardado: {name}": "Saved: {name}",
  "Documento rasurado": "Document redacted", "{n} dados ocultados · {name}": "{n} items hidden · {name}",
  "Data": "Date", "Categorias": "Categories", "Mantidos visíveis": "Kept visible", "Texto original": "Original text",
  "píxeis apagados": "pixels erased", "removido, não tapado": "removed, not covered up",
  "Transferir registo": "Download log", "Rasurar outro documento": "Redact another document", "Voltar à revisão": "Back to review",
  // batch
  "Rasurar vários documentos": "Redact several documents",
  "Cada ficheiro é analisado e rasurado automaticamente. Pode rever qualquer um antes de exportar.":
    "Each file is analysed and redacted automatically. You can review any of them before exporting.",
  "Adicionar ficheiros": "Add files", "Exportar todos (.zip)": "Export all (.zip)",
  "Arraste aqui vários ficheiros (PDF, Word, texto)": "Drag several files here (PDF, Word, text)",
  "Ficheiro": "File", "Tipo": "Type", "Estado": "Status", "Ocultados": "Hidden",
  "Analisa-se um ficheiro de cada vez, para não sobrecarregar o computador. O ZIP inclui os ficheiros rasurados, um registo por ficheiro e um relatório (.csv).":
    "Files are analysed one at a time so the computer isn't overloaded. The ZIP includes the redacted files, one log per file and a report (.csv).",
  "Na fila": "Queued", "A analisar {progress}": "Analysing {progress}", "Pronto": "Done", "Erro": "Error", "Rever": "Review",
  // AI gateway
  "Passos": "Steps", "Proteger": "Protect", "Copiar para a IA": "Copy to the AI", "Repor resposta": "Restore reply",
  "Texto com dados pessoais": "Text with personal data",
  "Ex.: Resume este email do Sr. Rui Branco (NIF 234567890) e sugere uma resposta educada…":
    "E.g. Summarise this email from Mr Rui Branco (NIF 234567890) and suggest a polite reply…",
  "Fica neste computador.": "Stays on this computer.", "Proteger texto": "Protect text", "A proteger…": "Protecting…",
  "Versão segura para enviar à IA": "Safe version to send to the AI",
  "O texto protegido aparece aqui, com etiquetas no lugar dos dados pessoais.": "The protected text appears here, with labels in place of the personal data.",
  "Ver correspondências (": "Show mappings (", "Copiar": "Copy", "Copiado": "Copied",
  "Cole aqui a resposta da IA": "Paste the AI's reply here", "A resposta com [PESSOA_1], [NUMERO_1]…": "The reply with [PERSON_1], [NUMBER_1]…",
  "Apagar correspondências": "Delete mappings", "Repor nomes e dados": "Restore names and data",
  "Resposta com os dados reais": "Reply with the real data", "A resposta final aparece aqui.": "The final reply appears here.",
  "As correspondências ficam só nesta janela e apagam-se ao fechá-la.": "Mappings stay in this window only and are deleted when you close it.",
  "Cole primeiro um texto.": "Paste some text first.", "Nenhum dado pessoal encontrado.": "No personal data found.",
  "Não foi possível copiar: selecione o texto e use Cmd+C.": "Couldn't copy: select the text and press Cmd+C.",
  "Correspondências apagadas.": "Mappings deleted.",
  // messages from the server (server.py, documents.py)
  "Erro {status}": "Error {status}",
  "Não foi possível ler texto neste ficheiro. Se for uma digitalização, experimente uma imagem com melhor resolução.":
    "Couldn't read any text in this file. If it is a scan, try an image with a higher resolution.",
  "O modelo local não respondeu ({error}). O Ollama está a correr?": "The local model didn't respond ({error}). Is Ollama running?",
  "Não foi possível ler este ficheiro ({error}). Experimente exportá-lo como PDF.": "Couldn't read this file ({error}). Try exporting it as PDF.",
  "Ficheiro demasiado grande (máximo 40 MB)": "File too large (40 MB maximum)", "Análise desconhecida": "Unknown analysis",
  "Formato desconhecido": "Unknown format", "Formato não suportado: {suffix} (use PDF, Word .docx ou texto)": "Unsupported format: {suffix} (use PDF, Word .docx or text)",
};

// t("Página {n} de {total}", {n, total}): the English (or the Portuguese itself), with {placeholders} filled in.
function t(pt, vars = {}) {
  const text = String((LANG === "en" && EN[pt]) || pt);
  return text.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? vars[k] : m));
}

// A message from the server: exact match first, then the patterns with {placeholders} (e.g. "...respondeu ({error})...").
function tServer(message) {
  if (LANG !== "en" || EN[message]) return t(message);
  for (const key of Object.keys(EN).filter((k) => k.includes("{"))) {
    const names = [];
    const pattern = key.replace(/[.*+?^$()|[\]\\]/g, "\\$&").replace(/\{(\w+)\}/g, (m, k) => (names.push(k), "(.*?)"));
    const found = new RegExp(`^${pattern}$`, "s").exec(message);
    if (found) return t(key, Object.fromEntries(names.map((k, i) => [k, found[i + 1]])));
  }
  return message;
}

// Static page: text nodes and placeholder/title/aria-label attributes whose trimmed text is a key.
document.documentElement.lang = LANG;
if (LANG === "en") {
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node; (node = walker.nextNode());) {
    const key = node.nodeValue.trim();
    if (EN[key] && !node.parentElement.closest("script, style, svg")) node.nodeValue = node.nodeValue.replace(key, EN[key]);
  }
  document.querySelectorAll("[placeholder], [title], [aria-label]").forEach((el) => ["placeholder", "title", "aria-label"].forEach((a) => {
    const value = el.getAttribute(a);
    if (value && EN[value.trim()]) el.setAttribute(a, EN[value.trim()]);
  }));
}
document.querySelectorAll("#lang [data-lang]").forEach((b) => {
  b.setAttribute("aria-pressed", String(b.dataset.lang === LANG));
  b.addEventListener("click", () => { try { localStorage.setItem("rasura.lang", b.dataset.lang); } catch { /* storage blocked */ } location.reload(); });
});
