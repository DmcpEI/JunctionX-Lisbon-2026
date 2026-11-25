# NOS rematch — anonymisation with local models only

## Rasura: the product

[![Rasura demo video (68 s): a discharge summary redacted live by a local model, reviewed, exported; an AI prompt protected and restored](../media/rasura-poster.jpg)](../media/rasura.mp4)
A local app on top of the engine below. Nothing leaves the computer: the server listens on 127.0.0.1 only, the model
runs in Ollama on the same machine, and the interface uses no external fonts or scripts.

![Start](rasura/screenshot-home.png)

1. **Rasurar documento**: PDF, scanned PDF (OCR with Apple Vision, on device), Word (.docx) or text. Analysis shows
   named stages ("parte 2 de 5") and can be cancelled. The review shows the document as pages with every piece of
   personal data highlighted by type; click one for a card (type, source: rule / local model / repeated name, keep
   visible, apply to all occurrences), select text to hide more, `J`/`K` to move, `Espaço` to toggle, `P` to preview.
   Export:
   - the **redacted original**: PDF with the text removed (on scans the image pixels are blanked), Word with the
     characters replaced by █ in their own runs (formatting kept, author metadata cleared), or text;
   - the masked text in the NOS format (`*` per word);
   - an **audit log**: what was hidden, by which rule/model, what the reviewer kept, without the hidden data itself.
2. **Lote**: drop many files; each is analysed in turn (one at a time), any can be reviewed, and "Exportar todos"
   gives a ZIP with the redacted files, one audit log per file and `relatorio.csv`. Same from the command line:
   `python rasura/batch.py <folder> <out-folder> --model gemma4:e4b`.
3. **Perguntar à IA com segurança**: paste text, get a version with placeholders (`PESSOA_1`, `NUMERO_1`…) to send to
   ChatGPT/Gemini, paste the answer back and the real data is restored. The mapping lives only in that window.

![Review](rasura/screenshot-review.png)
![AI gateway](rasura/screenshot-ai.png)

### Install and run
    cd nos && uv venv .venv && uv pip install -r requirements.txt     # PyMuPDF, python-docx, Apple Vision, pywebview, spaCy
    ollama pull gemma4:e4b                                            # optional: Rigoroso mode (without it: Rápido)
    .venv/bin/python rasura/server.py                                 # browser: http://127.0.0.1:8765  (#exemplo, #lote, #ia)
    .venv/bin/python rasura/app.py                                    # native window
    uv pip install pyinstaller && rasura/build_mac.sh                 # one-click rasura/dist/Rasura.app (~140 MB)
    node rasura/tests/smoke.mjs                                       # 13 interface checks in headless Chrome

Design follows a short research brief (Redactable, CaseGuard, Tonic Textual, Private AI, Presidio demo, NN/g on
progress indicators): paper pages, one primary action per screen, staged progress, a receipt after export, a
stepper for the AI mode and a verifiable "offline" badge.


Task (`data/problem_and_eval.md`, from NOS's MIT template): replace every word of personal data in
`data/document.pdf` with one `*`, keep the layout, drop empty lines. NOS scored submissions against a secret
`target.txt` (a GitHub Actions secret), so the official answer is not public.

The team we compare with (CodingBros, branch `team_CodingBros` of Guilherme779/nos-gen-ai-hackathon) sent the
document to Gemini, which rewrote it, then repaired the `*` counts in code. Here **no text leaves the laptop**:
fixed-format identifiers are caught by rules, a small local model (Ollama) only *lists* the pieces to hide, and code
does the masking, so the layout cannot drift.

## Speed, size and accuracy (24 Nov 2026)
Two modes in the app, both fully local and multilingual:
- **Rigoroso** (default when installed): rules + **Gemma 4 e4b** through Ollama (9.5 GB). Kept loaded between
  documents and warmed up when the app opens, which took a 2-page document from ~70 s (cold) to ~9–13 s.
- **Rápido**: rules + **spaCy `xx_ent_wiki_sm`** (~40 MB installed, multilingual names), ~10 ms per document; bundled in the Mac
  app, so it works with nothing else installed.

`data/heldout3/` (8 documents in Portuguese, English, Spanish, French and German, 170 hidden words) was written before
this comparison and used only to measure, not to tune. Development sets: the NOS document, held-out 1 and 2.

| Engine (with the rules) | Size | Test recall | Test precision | Words leaked (of 170) | Time per document |
|---|---|---|---|---|---|
| Rules only | 0 | 0.602 | 1.000 | 66 | instant |
| **spaCy multilingual (Rápido)** | **~40 MB** | **0.916** | **0.981** | **14** | **~0.01 s** |
| GLiNER multi-PII | needs PyTorch | 0.904 | 0.962 | 16 | 0.9 s |
| GLiNER + organisations | same | 0.928 | 0.828 | 12 | 0.6 s |
| Gemma 4 e2b | 7.5 GB | 0.861 | 0.812 | 23 | 1.2 s |
| spaCy + Gemma 4 e2b | | 0.982 | 0.823 | 3 | 1.1 s |
| Qwen 3.5 4B | 4.0 GB | 0.964 | 0.920 | 6 | 9.5 s |
| Qwen3 4B · Ministral 3B · Qwen 3.5 2B · Phi-4 mini | 2.5–3.1 GB | 0.934 · 0.867 · 0.843 · 0.590 | | 11 · 22 · 26 · 68 | 2–8 s |
| **Gemma 4 e4b (Rigoroso)** | **9.5 GB** | **1.000** | **0.960** | **0** | **~3 s** (2-page doc ~9–13 s) |

(The smaller LLM rows were measured before the last rule changes; Llama 3.2 3B never finished the NOS document.)

What did not help:
- Blanking what the rules already found before asking the model: same speed, slightly lower recall.
- Asking for a compact answer (one line per piece, or JSON with one-letter keys): 1.7–2.7x fewer tokens and up to 40%
  faster, but 5x more missed words on the test set. Almost all of Gemma's time is spent *writing* the answer
  (~1,200 tokens at ~135 tokens/s for the NOS document; reading it takes ~0 s).

Known limits of the Rápido mode on the test set: chat speaker names written as "Name Surname:" (the filter that
drops field labels like "Cartão de Cidadão:" also drops them), a former employer, and a UK licence plate.
Rules added on the development sets: international phone formats, ES/UK/FR national IDs, UK/5-digit postal codes,
street names in PT/ES/FR/IT/EN/DE, dates of birth by context ("nascido a", "born", "geboren am"…), numbers after an ID
keyword (cédula, passport, n.º interno…), @handles, companies with a legal suffix, schools/universities, flat and
floor details.

## Earlier results (24 Nov 2026, MacBook M3 Pro)

`data/reference.txt` is our answer for the NOS document, following the written policy in `anonymize.py`.
`data/heldout/` holds 6 more fictitious documents (discharge letter, work contract, bank complaint, police report,
school form, car-insurance claim) with their answers, **written before the pipeline ever ran on them**.

| Method | NOS doc F1 | NOS doc leaked words | Held-out F1 | Held-out leaked words (of 130) | Held-out over-masked |
|---|---|---|---|---|---|
| CodingBros output (Gemini, cloud) | 0.958 | 4 (street, record number: policy choices) | n/a | n/a | n/a |
| Rules only | 0.667 | 25 | 0.477 | 89 | 1 |
| **Rules + Gemma 4 e4b (local)** | **1.000** | **0** | **0.937** | **12** | **4** |
| Rules + Qwen 3.5 4b (local) | 0.938 | 5 | 0.889 | 14 | 15 |
| Rules + Llama 3.1 8b (local) | 0.842 | 2 | 0.898 | 11 | 16 |

- The NOS document was used to design the prompt and checks, so its 1.000 is optimistic; the held-out column is the
  honest number. Gemma takes ~30–70 s per document on the laptop.
- Held-out leaks with Gemma: a surname repeated later without the first name ("O Sr. Branco"), two employer/school
  names, a health-number and a social-security number written in an unusual way, one street word.

### v2 (24 Nov 2026): measured on a second held-out set
Before changing code, 6 more documents were written (`data/heldout2/`: HR email, prescription, rental contract, court
notice, performance review, support ticket). Then three general changes: a consistency pass (a surname masked once
is masked wherever it appears alone later), rules for Portuguese postal codes and long standalone numbers (6+ digits
or 3-3-3 groups), and a clearer instruction for employers/schools.

| Gemma 4 e4b | NOS doc F1 | Held-out 1 F1 (leaked) | **Held-out 2 F1 (leaked)** |
|---|---|---|---|
| v1 | 1.000 | 0.925 (12) | 0.886 (13) |
| **v2** | **1.000** | **0.924 (8)** | **0.919 (8)** |

Qwen 3.5 4b with v2: 0.980 / 0.890 / 0.884. Gemma runs vary by about ±0.01 F1 between runs even at temperature 0.
Remaining v2 leaks on held-out 2: a date of birth written in words, a court case number, "lote", a phone extension.
Held-out 2 has now been seen, so the next change needs a third set.
Later (while building Rasura): a rule for Portuguese street names (Rua, Avenida, Travessa, Largo…) after the model
missed one in a short chat text; benchmark after it: NOS 1.000, held-out 1 0.940 (5 leaked), held-out 2 0.919 (8).

## Run
    ollama pull gemma4:e4b
    python anonymize.py data/document.pdf --out out/gemma4          # .pdf or .txt; writes submission.txt + report.json
    python evaluate.py data/reference.txt out/gemma4/submission.txt
    python benchmark.py rules gemma4:e4b qwen3.5:4b                 # all documents, totals per model

`report.json` lists every masked piece with its source (rule or model) and category, for manual review.
