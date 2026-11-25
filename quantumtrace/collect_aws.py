"""Collects the AWS facts Cifra needs, read-only, with the AWS CLI and the credentials already configured.

    python collect_aws.py --region eu-west-1 --out aws-export          # then: python scan.py aws-export
    python collect_aws.py --all-regions --profile audit --out aws-export

Calls made (all read-only list/describe/get): kms list-keys, list-aliases, describe-key, get-key-rotation-status;
acm list-certificates, describe-certificate; elbv2 describe-load-balancers, describe-listeners.
They need a role with kms:List*/Describe*/GetKeyRotationStatus, acm:List*/Describe*, elasticloadbalancing:Describe*
(the AWS managed policy SecurityAudit has them). They change nothing; KMS read calls fall inside KMS's monthly
free request allowance for any normal account size.
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

KEY_TYPES = "RSA_1024,RSA_2048,RSA_3072,RSA_4096,EC_prime256v1,EC_secp384r1,EC_secp521r1"


class AWS:
    def __init__(self, profile=None, binary=None):
        self.binary = binary or os.environ.get("CIFRA_AWS", "aws")
        self.profile = profile

    def __call__(self, region, *args):
        cmd = [self.binary, *args, "--output", "json", "--region", region] + (["--profile", self.profile] if self.profile else [])
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(f"{' '.join(args[:2])} failed in {region}: {r.stderr.strip()[:300]}")
        return json.loads(r.stdout or "{}")


def collect(aws, region):
    out = {"Region": region, "Keys": [], "Certificates": [], "LoadBalancers": [], "Errors": []}

    def safe(fn):
        try:
            fn()
        except RuntimeError as e:
            out["Errors"].append(str(e))

    def kms():
        aliases = {a["TargetKeyId"]: a["AliasName"] for a in aws(region, "kms", "list-aliases").get("Aliases", [])
                   if a.get("TargetKeyId")}
        for k in aws(region, "kms", "list-keys").get("Keys", []):
            meta = aws(region, "kms", "describe-key", "--key-id", k["KeyId"])["KeyMetadata"]
            meta["KeyArn"] = meta.get("Arn") or meta.get("KeyArn")
            meta["AliasName"] = aliases.get(meta["KeyId"])
            if meta.get("KeySpec") == "SYMMETRIC_DEFAULT" and meta.get("KeyManager") != "AWS":
                try:
                    rot = aws(region, "kms", "get-key-rotation-status", "--key-id", k["KeyId"])
                    meta["KeyRotationStatus"] = "ENABLED" if rot.get("KeyRotationEnabled") else "DISABLED"
                except RuntimeError:
                    pass
            out["Keys"].append(meta)

    def acm():
        listed = aws(region, "acm", "list-certificates", "--includes", f"keyTypes={KEY_TYPES}")
        for c in listed.get("CertificateSummaryList", []):
            out["Certificates"].append(aws(region, "acm", "describe-certificate", "--certificate-arn",
                                           c["CertificateArn"])["Certificate"])

    def elb():
        for lb in aws(region, "elbv2", "describe-load-balancers").get("LoadBalancers", []):
            lb["Listeners"] = aws(region, "elbv2", "describe-listeners", "--load-balancer-arn",
                                  lb["LoadBalancerArn"]).get("Listeners", [])
            out["LoadBalancers"].append(lb)

    for part in (kms, acm, elb):
        safe(part)
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--region", action="append", help="repeatable; default: the CLI's configured region")
    parser.add_argument("--all-regions", action="store_true")
    parser.add_argument("--profile")
    parser.add_argument("--out", type=Path, default=Path("aws-export"))
    args = parser.parse_args()
    aws = AWS(args.profile)
    regions = args.region or []
    if args.all_regions:
        regions = [r["RegionName"] for r in aws(regions[0] if regions else "us-east-1", "ec2", "describe-regions")["Regions"]]
    if not regions:
        regions = [subprocess.run([aws.binary, "configure", "get", "region"] + (["--profile", args.profile] if args.profile else []),
                                  capture_output=True, text=True).stdout.strip() or "us-east-1"]
    args.out.mkdir(parents=True, exist_ok=True)
    for region in regions:
        data = collect(aws, region)
        path = args.out / f"aws-{region}.json"
        path.write_text(json.dumps(data, indent=1, default=str))
        print(f"{region}: {len(data['Keys'])} KMS keys, {len(data['Certificates'])} certificates, "
              f"{len(data['LoadBalancers'])} load balancers -> {path}" + (f"  ({len(data['Errors'])} errors)" if data["Errors"] else ""))
        for e in data["Errors"]:
            print("   ", e, file=sys.stderr)


if __name__ == "__main__":
    main()
