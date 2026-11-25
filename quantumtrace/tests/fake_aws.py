#!/usr/bin/env python3
"""Stands in for the `aws` CLI in tests: answers the collector's calls from the organisers' sample exports, in the
shape the real API returns (describe-key gives "Arn", listeners come from their own call...)."""
import json
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data/samples/cloud-posture"
args = sys.argv[1:]
service, op = args[0], args[1]
opt = {args[i]: args[i + 1] for i in range(2, len(args) - 1) if args[i].startswith("--")}
kms = json.loads((DATA / "kms_key_inventory.json").read_text())["Keys"]
acm = json.loads((DATA / "acm_certificates.json").read_text())["Certificates"]
lbs = json.loads((DATA / "load_balancer_listeners.json").read_text())["LoadBalancers"]
if (service, op) == ("kms", "list-keys"):
    out = {"Keys": [{"KeyId": k["KeyId"], "KeyArn": k["KeyArn"]} for k in kms]}
elif (service, op) == ("kms", "list-aliases"):
    out = {"Aliases": [{"AliasName": k["AliasName"], "TargetKeyId": k["KeyId"]} for k in kms]}
elif (service, op) == ("kms", "describe-key"):
    k = dict(next(k for k in kms if k["KeyId"] == opt["--key-id"]))
    k["Arn"] = k.pop("KeyArn")
    rotation = k.pop("KeyRotationStatus", None)
    k.pop("AliasName", None)
    out = {"KeyMetadata": k}
elif (service, op) == ("kms", "get-key-rotation-status"):
    k = next(k for k in kms if k["KeyId"] == opt["--key-id"])
    out = {"KeyRotationEnabled": k.get("KeyRotationStatus") == "ENABLED"}
elif (service, op) == ("acm", "list-certificates"):
    out = {"CertificateSummaryList": [{"CertificateArn": c["CertificateArn"]} for c in acm]}
elif (service, op) == ("acm", "describe-certificate"):
    out = {"Certificate": next(c for c in acm if c["CertificateArn"] == opt["--certificate-arn"])}
elif (service, op) == ("elbv2", "describe-load-balancers"):
    out = {"LoadBalancers": [{k: v for k, v in lb.items() if k != "Listeners"} for lb in lbs]}
elif (service, op) == ("elbv2", "describe-listeners"):
    out = {"Listeners": next(lb["Listeners"] for lb in lbs if lb["LoadBalancerArn"] == opt["--load-balancer-arn"])}
else:
    sys.exit(f"fake aws: unsupported {service} {op}")
print(json.dumps(out))
