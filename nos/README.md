# NOS rematch — anonymisation with local models only

## Rasura: the product
A local web app on top of the engine below. Nothing leaves the computer: the server listens on 127.0.0.1 and the
model runs in Ollama on the same machine.

1. **Rasurar documento**: drop a PDF or text file; every piece of personal data is highlighted by type (names,
   contacts, addresses, numbers, organisations) with where it came from (rule, local model, repeated name). Click a
   highlight to keep it visible, select text to hide more, preview "como vai ficar", then export:
   - a **redacted PDF**: the text under each box is removed from the file (PyMuPDF redaction), metadata cleared;
   - the masked text in the NOS format (`*` per word);
   - an **audit log**: what was hidden, by which rule/model, and what the reviewer kept, without the hidden data
     itself (only its length and a short fingerprint).
2. **Perguntar à IA com segurança**: paste text, get a version with placeholders (`[PESSOA_1]`, `[NUMERO_1]`…) to
   send to ChatGPT/Gemini, then paste the answer back and the real data is restored. The mapping lives only in the
   browser tab.

    python rasura/server.py          # http://127.0.0.1:8765  (needs PyMuPDF; Ollama optional: rules-only mode)
    open "http://127.0.0.1:8765/#exemplo"   # opens straight on the NOS example document

![Review screen](rasura/screenshot-review.png)


Task (`data/problem_and_eval.md`, from NOS's MIT template): replace every word of personal data in
`data/document.pdf` with one `*`, keep the layout, drop empty lines. NOS scored submissions against a secret
`target.txt` (a GitHub Actions secret), so the official answer is not public.

The team we compare with (CodingBros, branch `team_CodingBros` of Guilherme779/nos-gen-ai-hackathon) sent the
document to Gemini, which rewrote it, then repaired the `*` counts in code. Here **no text leaves the laptop**:
fixed-format identifiers are caught by rules, a small local model (Ollama) only *lists* the pieces to hide, and code
does the masking, so the layout cannot drift.

## Results (24 Nov 2026, MacBook M3 Pro)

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
