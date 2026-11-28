"""Scan the files git would publish for things that must not be in a public repository.

Generic patterns are built in (IPv4 addresses, absolute home / machine paths, key and token shapes, quoted speech
marks); machine-specific words (host aliases, user names, real directory names) are read from the git-ignored
scan_patterns.local.txt, one regular expression per line.  Prints the hit count per pattern; exit 1 on any hit.

usage: python scripts/scan_public.py [--staged] [--show]"""
import argparse
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALLOWED_IPS = {"127.0.0.1", "0.0.0.0"}
GENERIC = {
    "ipv4": r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])",
    "abs_path": r"(?:/opt/|/root/|/home/[A-Za-z]|[A-Za-z]:[\\/]+Users[\\/]|/Users/[A-Za-z])",
    "openai_like_key": r"\bsk-[A-Za-z0-9_-]{20,}",
    "github_token": r"\b(?:ghp|gho|ghs|github_pat)_[A-Za-z0-9_]{20,}",
    "aws_key": r"\bAKIA[0-9A-Z]{16}\b",
    "private_key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "password_assignment": r"(?i)\bpass(?:word|wd)?\s*[:=]\s*\S+",
    "quoted_speech": r"[「」]",
}
SELF = {"scripts/scan_public.py"}


def files(staged: bool) -> list[str]:
    cmd = ["git", "ls-files", "--cached", "--others", "--exclude-standard"]
    out = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\n")
    return sorted(f for f in out if f and os.path.isfile(os.path.join(ROOT, f)))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--staged", action="store_true")
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()
    patterns = {k: re.compile(v) for k, v in GENERIC.items()}
    local = os.path.join(ROOT, "scan_patterns.local.txt")
    if os.path.isfile(local):
        for i, line in enumerate(open(local, encoding="utf-8")):
            line = line.strip()
            if line and not line.startswith("#"):
                patterns[f"local_{i}"] = re.compile(line)
    counts = {k: 0 for k in patterns}
    hits = []
    names = files(a.staged)
    if "PLAN.md" in names:
        counts["plan_file"] = 1
        hits.append(("PLAN.md", 0, "plan_file", "PLAN.md is tracked"))
    for f in names:
        if f in SELF or f.endswith((".png", ".jpg", ".webp", ".ico", ".woff2", ".lock")) or f == "web/package-lock.json":
            continue
        try:
            text = open(os.path.join(ROOT, f), encoding="utf-8").read()
        except (UnicodeDecodeError, OSError):
            continue
        for ln, line in enumerate(text.splitlines(), 1):
            for k, rx in patterns.items():
                for m in rx.finditer(line):
                    if k == "ipv4" and (m.group(0) in ALLOWED_IPS or any(int(x) > 255 for x in m.group(0).split("."))):
                        continue
                    counts[k] += 1
                    hits.append((f, ln, k, line.strip()[:120]))
    print(f"files scanned: {len(names)}")
    for k, v in counts.items():
        print(f"  {k}: {v}")
    if a.show:
        for h in hits[:200]:
            print("   ", *h)
    return 1 if any(counts.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
