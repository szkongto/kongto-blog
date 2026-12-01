# -*- coding: utf-8 -*-
"""When a commit touches a _redirects dead source, fail before it lands.

A "dead source" is a path that _redirects 301s to a different page. The source
file is still tracked in git, so editors keep finding it, but edits never reach
the live site. The check compares the normalized source with the normalized
target; equal means a normalization rule, different means a dead source.

2026-11-29: batch 11 edited products/heidenhain-bc120-lcd-upgrade.html and the
content never went live. full_gate passed because nothing checked this.

Usage: python scripts/check_dead_source_edits.py [--base <rev>]
  default: staged files, else working-tree files vs HEAD
"""
import io
import os
import re
import subprocess
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def norm(p):
    p = p.strip().lower()
    p = p.split("#")[0].split("?")[0]
    p = p.lstrip("/")
    if p.endswith("/index.html"):
        p = p[: -len("index.html")]
    elif p == "index.html":
        p = ""
    p = p.rstrip("/")
    return p


def load_redirects():
    """Return {normalized source: target} for 301/302 rules."""
    mapping = {}
    with open(os.path.join(ROOT, "_redirects"), encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            code = parts[2] if len(parts) > 2 else "301"
            if code not in ("301", "302"):
                continue
            mapping[norm(parts[0])] = parts[1]
    return mapping


def changed_files():
    # 初始提交 / 孤儿分支: HEAD 还不存在, 所有文件都算 "新增"。
    # 没有父提交就没有"改动"可判, 全站文件被当成 touched 会产生假阳性。
    r = subprocess.run(["git", "rev-parse", "--verify", "-q", "HEAD"],
                       cwd=ROOT, capture_output=True, text=True)
    if r.returncode != 0:
        return []

    base = None
    if "--base" in sys.argv:
        base = sys.argv[sys.argv.index("--base") + 1]
    attempts = []
    if base:
        attempts.append(["git", "diff", "--name-only", f"{base}..HEAD"])
        attempts.append(["git", "diff", "--name-only", base])
    attempts.append(["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"])
    attempts.append(["git", "diff", "--name-only", "--diff-filter=ACMR", "HEAD"])
    for cmd in attempts:
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        if r.returncode != 0:
            continue
        files = [x.strip() for x in r.stdout.splitlines() if x.strip()]
        if files:
            return files
    return []


def main():
    mapping = load_redirects()
    dead = {src: dst for src, dst in mapping.items() if src != norm(dst)}
    hits = []
    for f in changed_files():
        key = norm(f)
        if key in dead:
            hits.append((f, dead[key]))
    if hits:
        print(f"[DEAD-SOURCE] {len(hits)} changed file(s) are _redirects dead sources:")
        for f, dst in hits:
            print(f"  {f} -> 301 to {dst} (edit never reaches live)")
        print("Fix: change the target page, or remove the _redirects rule. "
              "Do not edit the source file.")
        return 1
    print("[DEAD-SOURCE] OK — no changed file is a _redirects dead source")
    return 0


if __name__ == "__main__":
    sys.exit(main())
