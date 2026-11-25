"""Findings -> one self-contained HTML page: score, what to fix first, and every finding with a filter."""
import html as h
import json
from collections import Counter

from rules import name

KEY_EXCHANGE = {"DH", "ECDH", "X25519", "X448"}


def harvest_risk(f):
    """Recorded today, decrypted later: key exchange, and RSA where it carries keys (captures, policies, KMS encryption)."""
    if f["tier"] != "critical" or f.get("offered"):
        return False
    return f["asset"] in KEY_EXCHANGE or (f["asset"] == "RSA" and (
        f["file"].endswith((".pcap", ".pcapng")) or "listener" in (f.get("where") or "")
        or "ENCRYPT_DECRYPT" in (f.get("evidence") or "")))


def html(findings, target, value, grade):
    used = [f for f in findings if not f.get("offered")]
    tiers = Counter(f["tier"] for f in used)
    broken = sum(f["broken"] for f in used)
    hndl = [f for f in used if harvest_risk(f)]
    places = {(f["file"], f.get("where") or "") for f in hndl}
    weight = Counter()
    for f in used:  # rank places by how much is wrong there: broken today counts double
        p = (f["file"], f.get("where") or "")
        if p in places:
            weight[p] += (f["tier"] == "critical") + 2 * f["broken"]
    first = sorted(places, key=lambda p: (-weight[p], p))[:12]
    rows = [{"tier": f["tier"], "broken": f["broken"], "offered": bool(f.get("offered")), "hndl": harvest_risk(f),
             "name": name(f["asset"], f.get("param")), "file": f["file"], "where": f.get("where") or
             (f"line {', '.join(map(str, f['lines'][:4]))}" if f.get("lines") else ""),
             "evidence": f.get("evidence") or "", "fix": f.get("fix") or ""} for f in findings]
    order = {"critical": 0, "medium": 1, "none": 2, "unknown": 3, "safe": 4}
    rows.sort(key=lambda r: (r["offered"], order[r["tier"]], not r["broken"], r["file"], r["where"]))
    data = json.dumps(rows).replace("</", "<\\/")
    fix_first = "".join(f"<li><code>{h.escape(f)}</code> {h.escape(w)}</li>" for f, w in first)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Quantum Risk Report</title>
<style>
:root {{ --bg:#f7f7f5; --card:#fff; --ink:#1d1d1f; --mute:#6b6b70; --line:#e4e4e0; --crit:#c62828; --med:#b26a00;
  --safe:#2e7d32; --none:#5c5c66; --chip:#efefeb; }}
@media (prefers-color-scheme: dark) {{ :root:not([data-theme="light"]) {{ --bg:#141416; --card:#1d1d20; --ink:#ececef;
  --mute:#9a9aa2; --line:#2e2e33; --crit:#ef5350; --med:#ffb74d; --safe:#66bb6a; --none:#a0a0aa; --chip:#2a2a2f; }} }}
* {{ box-sizing:border-box }}
body {{ margin:0; background:var(--bg); color:var(--ink); font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif }}
main {{ max-width:1180px; margin:0 auto; padding:32px 16px 64px }}
h1 {{ font-size:26px; margin:0 0 4px }} h2 {{ font-size:17px; margin:0 0 12px }}
.sub {{ color:var(--mute); margin:0 0 24px; overflow-wrap:anywhere }}
.cards {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:12px; margin-bottom:24px }}
.card {{ background:var(--card); border:1px solid var(--line); border-radius:12px; padding:16px }}
.big {{ font-size:30px; font-weight:650; line-height:1.1 }} .label {{ color:var(--mute); font-size:13px }}
.critical {{ color:var(--crit) }} .medium {{ color:var(--med) }} .safe {{ color:var(--safe) }} .none,.unknown {{ color:var(--none) }}
section {{ background:var(--card); border:1px solid var(--line); border-radius:12px; padding:20px; margin-bottom:24px }}
ul {{ margin:0; padding-left:20px }} li {{ margin:2px 0; overflow-wrap:anywhere }}
.bar {{ display:flex; flex-wrap:wrap; gap:8px; margin-bottom:12px }}
button {{ font:inherit; border:1px solid var(--line); background:var(--chip); color:var(--ink); border-radius:999px;
  padding:4px 12px; cursor:pointer }} button[aria-pressed="true"] {{ background:var(--ink); color:var(--bg) }}
input {{ font:inherit; flex:1; min-width:180px; padding:5px 10px; border:1px solid var(--line); border-radius:8px;
  background:var(--bg); color:var(--ink) }}
.wrap {{ overflow-x:auto }} table {{ border-collapse:collapse; width:100%; font-size:14px }}
th,td {{ text-align:left; padding:7px 8px; border-top:1px solid var(--line); vertical-align:top }}
th {{ color:var(--mute); font-weight:500; border-top:0 }}
.tag {{ display:inline-block; font-size:12px; font-weight:600; text-transform:uppercase; letter-spacing:.03em }}
.flag {{ font-size:12px; background:var(--chip); border-radius:4px; padding:0 5px; margin-left:4px; white-space:nowrap }}
td.loc {{ overflow-wrap:anywhere; max-width:340px }} td.ev {{ color:var(--mute); max-width:300px; overflow-wrap:anywhere }}
code {{ font:13px ui-monospace,SFMono-Regular,Menlo,monospace }}
</style></head><body><main>
<h1>Quantum risk report</h1>
<p class="sub">{h.escape(str(target))} · {len(used)} cryptographic findings</p>
<div class="cards">
<div class="card"><div class="big">{value}<span class="label">/100</span></div><div class="label">risk score · grade {grade}</div></div>
<div class="card"><div class="big critical">{tiers['critical']}</div><div class="label">critical · Shor breaks it</div></div>
<div class="card"><div class="big medium">{tiers['medium']}</div><div class="label">medium · Grover weakens it</div></div>
<div class="card"><div class="big safe">{tiers['safe']}</div><div class="label">quantum-safe</div></div>
<div class="card"><div class="big">{broken}</div><div class="label">already broken today</div></div>
<div class="card"><div class="big">{len(hndl)}</div><div class="label">harvest-now, decrypt-later</div></div>
</div>
<section><h2>Fix first: traffic and data that can be recorded today and decrypted later</h2>
{f"<ul>{fix_first}</ul>" if fix_first else "<p>Nothing exposed to harvest-now, decrypt-later.</p>"}
{f'<p class="label">and {len({(f["file"], f.get("where")) for f in hndl}) - len(first)} more places.</p>' if len({(f["file"], f.get("where")) for f in hndl}) > len(first) else ""}
<p class="label">Replace key exchange with ML-KEM-768 (FIPS 203), or the hybrid X25519MLKEM768 while clients catch up;
signatures with ML-DSA (FIPS 204) or SLH-DSA (FIPS 205); AES-128 with AES-256.</p></section>
<section><h2>All findings</h2>
<div class="bar" role="group" aria-label="Filter by tier">
<button data-t="all" aria-pressed="true">All</button><button data-t="critical">Critical</button>
<button data-t="medium">Medium</button><button data-t="safe">Safe</button><button data-t="broken">Broken today</button>
<button data-t="offered">Offered only</button>
<input id="q" type="search" placeholder="Filter by algorithm, file, host…" aria-label="Filter"></div>
<div class="wrap"><table><thead><tr><th>Tier</th><th>Algorithm</th><th>Where</th><th>Evidence</th><th>Replace with</th></tr></thead>
<tbody id="rows"></tbody></table></div><p class="label" id="count"></p></section>
</main>
<script>
const rows = {data};
let tier = "all";
const esc = s => s.replace(/[&<>"]/g, c => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}})[c]);
function draw() {{
  const q = document.getElementById("q").value.toLowerCase();
  const shown = rows.filter(r => (tier === "all" ? !r.offered : tier === "broken" ? r.broken && !r.offered :
    tier === "offered" ? r.offered : r.tier === tier && !r.offered) &&
    (!q || (r.name + " " + r.file + " " + r.where + " " + r.evidence).toLowerCase().includes(q)));
  document.getElementById("rows").innerHTML = shown.slice(0, 800).map(r => `<tr>
    <td><span class="tag ${{r.tier}}">${{r.tier}}</span></td>
    <td><strong>${{esc(r.name)}}</strong>${{r.broken ? '<span class="flag">broken</span>' : ""}}${{r.hndl ? '<span class="flag">HNDL</span>' : ""}}</td>
    <td class="loc"><code>${{esc(r.file)}}</code><br>${{esc(r.where)}}</td>
    <td class="ev">${{esc(r.evidence)}}</td><td>${{esc(r.fix)}}</td></tr>`).join("");
  document.getElementById("count").textContent = shown.length > 800 ? `First 800 of ${{shown.length}}` : `${{shown.length}} shown`;
}}
document.querySelectorAll("button[data-t]").forEach(b => b.onclick = () => {{
  tier = b.dataset.t;
  document.querySelectorAll("button[data-t]").forEach(x => x.setAttribute("aria-pressed", x === b));
  draw();
}});
document.getElementById("q").oninput = draw;
draw();
</script></body></html>
"""
