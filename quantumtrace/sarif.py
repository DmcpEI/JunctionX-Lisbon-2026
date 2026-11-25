"""Findings -> SARIF 2.1.0, which GitHub code scanning and most CI tools read."""
from rules import name

LEVEL = {"critical": "error", "medium": "warning", "none": "warning"}


def sarif(findings):
    rules, results = {}, []
    for f in findings:
        if f["tier"] not in LEVEL or f.get("offered"):
            continue
        rule = f"{f['tier']}/{f['asset']}"
        if rule not in rules:
            why = {"critical": "breakable by Shor's algorithm on a quantum computer",
                   "medium": "weakened by Grover's algorithm", "none": "a weakness today"}[f["tier"]]
            rules[rule] = {"id": rule, "name": f["asset"].replace(" ", ""),
                           "shortDescription": {"text": f"{f['asset']} is {why}"},
                           "help": {"text": f"Replace with {f['fix']}." if f.get("fix") else why},
                           "properties": {"tags": ["cryptography", "post-quantum", f["tier"]]}}
        where = f.get("where")
        text = f"{name(f['asset'], f.get('param'))} ({f['tier']}{', broken today' if f['broken'] else ''})" + \
            (f" at {where}" if where else "") + (f". Replace with {f['fix']}." if f.get("fix") else ".")
        location = {"physicalLocation": {"artifactLocation": {"uri": f["file"]}}}
        if f.get("lines"):
            location["physicalLocation"]["region"] = {"startLine": f["lines"][0]}
        result = {"ruleId": rule, "level": "error" if f["broken"] else LEVEL[f["tier"]], "message": {"text": text},
                  "locations": [location], "partialFingerprints": {"cifra/v1": f["id"]}}
        if f.get("accepted"):
            result["suppressions"] = [{"kind": "external", "justification": f["accepted"]}]
        results.append(result)
    return {"$schema": "https://json.schemastore.org/sarif-2.1.0.json", "version": "2.1.0",
            "runs": [{"tool": {"driver": {"name": "Cifra", "informationUri": "https://github.com/DmcpEI/JunctionXLisbon2026-Rematch",
                                          "rules": list(rules.values())}}, "results": results}]}
