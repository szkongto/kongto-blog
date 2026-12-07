# -*- coding: utf-8 -*-
"""虚假陈述门禁 — 三个互相独立的检测轴，避免"检索式不全"再次放过问题。

D1 词表:   scripts/claims_vocab.txt 里的 hard 正则，命中即拦截。
D2 自述句:  含第一人称 + 身份/资质/时效词的可疑句子；与基线比对，新增即拦截。
           这一轴不依赖词表是否收录了那个词，用来抓"词表没想到的词"。
D3 元信息:  title / meta description / og / h1 里的 review 词；与基线比对，新增即拦截。
           这一轴覆盖"页面正文没写、但标题里在自称"的漏网形态（如 2026-12-08
           zh/brands/Toshiba 的 meta「CRT显示器OEM供应商」）。

基线文件 scripts/claims_baseline.json 由人工复核后用 --update-baseline 更新。
任何新增命中都要求人先看过再进基线，这是机制的核心：不允许静默扩大。

用法:
  python scripts/check_claims.py                    # 门禁模式
  python scripts/check_claims.py --list             # 打印全部 D1 review 命中
  python scripts/check_claims.py --update-baseline  # 复核后写基线
"""
import hashlib
import io
import json
import os
import re
import subprocess
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VOCAB = os.path.join(ROOT, "scripts", "claims_vocab.txt")
ALLOW = os.path.join(ROOT, "scripts", "claims_allowlist.txt")
BASELINE = os.path.join(ROOT, "scripts", "claims_baseline.json")

EXTS = (".html", ".txt", ".tsv", ".json", ".js", ".xml")
EXCLUDE_DIRS = ("_site/", "_archive/", "_templates/", "backlinks_output/",
                "seo_reports/", "screaming_frog_reports/", "patches/",
                "scripts/", ".github/", "worker/", "__pycache__/")
# 生成物：正文已由源页面覆盖，只在 D1 里扫，不重复计入 D2/D3 基线
GENERATED = {"llms-full.txt", "llms.txt", "search-index.js", "search-index.json"}

SELF = re.compile(r"(?<![a-z])(we|our|us)(?![a-z])|kongto|我们|我司|本公司|江图", re.I)
CLAIM = re.compile(r"factor|manufactur|supplier|suppl(?:y|ies)|sourc|direct from"
                   r"|direct supply|partner|authori[sz]|official|original|odm|oem"
                   r"|certif|stock|dispatch|ship|warrant|wholesale|bulk"
                   r"|原厂|工厂|厂家|授权|认证|直销|直供|直发", re.I)
META = re.compile(
    r'<title[^>]*>(.*?)</title>'
    r'|<meta[^>]+name=["\']description["\'][^>]+content=["\'](.*?)["\']'
    r'|<meta[^>]+property=["\']og:(?:title|description)["\'][^>]+content=["\'](.*?)["\']'
    r'|<h1[^>]*>(.*?)</h1>', re.I | re.S)
ENTITIES = {"&amp;": "&", "&#39;": "'", "&quot;": '"', "&lt;": "<", "&gt;": ">"}


def norm_path(p):
    p = p.strip().lower().split("#")[0].split("?")[0].lstrip("/")
    if p.endswith("/index.html"):
        p = p[: -len("index.html")]
    elif p == "index.html":
        p = ""
    return p.rstrip("/")


def dead_sources():
    mapping = {}
    with open(os.path.join(ROOT, "_redirects"), encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            if (parts[2] if len(parts) > 2 else "301") not in ("301", "302"):
                continue
            mapping[norm_path(parts[0])] = parts[1]
    return {s for s, t in mapping.items() if s != norm_path(t)}


def tracked_files():
    r = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        return []
    out = []
    for f in r.stdout.splitlines():
        f = f.strip().replace("\\", "/")
        if not f.endswith(EXTS) or any(f.startswith(d) for d in EXCLUDE_DIRS):
            continue
        out.append(f)
    return out


def load_vocab():
    hard, review = [], []
    with open(VOCAB, encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\n")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            sev, vid, pat = line.split("\t", 2)
            (hard if sev == "hard" else review).append((vid, re.compile(pat, re.I)))
    return hard, review


def load_allowlist():
    out = []
    if not os.path.exists(ALLOW):
        return out
    with open(ALLOW, encoding="utf-8") as f:
        for line in f:
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 2:
                out.append((parts[0].lower(), parts[1]))
    return out


def allowed(path, vid, allow):
    return any(path.endswith(p) and v == vid for p, v in allow)


def line_of(text, pos):
    return text.count("\n", 0, pos) + 1


def snippet(text, pos, radius=70):
    a = max(0, pos - radius)
    b = min(len(text), pos + radius)
    s = re.sub(r"\s+", " ", text[a:b])
    return s.strip()


def sentences(text):
    text = re.sub(r"<script.*?</script>", " ", text, flags=re.I | re.S)
    text = re.sub(r"<style.*?</style>", " ", text, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " | ", text)
    for raw in re.split(r"[.!?。！？\n|;；]+", text):
        s = re.sub(r"\s+", " ", raw).strip()
        if 8 <= len(s) <= 400:
            yield s


def h(s):
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:16]


def load_baseline():
    if not os.path.exists(BASELINE):
        return {"self_claims": {}, "meta_claims": {}}
    with open(BASELINE, encoding="utf-8") as f:
        data = json.load(f)
    data.setdefault("self_claims", {})
    data.setdefault("meta_claims", {})
    return data


def main():
    update = "--update-baseline" in sys.argv
    show_review = "--list" in sys.argv
    dead = dead_sources()
    hard_v, review_v = load_vocab()
    allow = load_allowlist()
    baseline = load_baseline()

    files = tracked_files()
    scanned = dead_skipped = 0
    hard_hits, review_counts, review_samples = [], {}, {}
    new_self, new_meta = {}, {}
    self_seen, meta_seen = {}, {}

    for path in files:
        if norm_path(path) in dead:
            dead_skipped += 1
            continue
        try:
            with open(os.path.join(ROOT, path), encoding="utf-8") as f:
                text = f.read()
        except (UnicodeDecodeError, OSError):
            continue
        scanned += 1
        gen = os.path.basename(path) in GENERATED

        # D1 词表
        for vid, rx in hard_v:
            for m in rx.finditer(text):
                if allowed(path, vid, allow):
                    continue
                hard_hits.append((path, line_of(text, m.start()), vid,
                                  snippet(text, m.start())))
        for vid, rx in review_v:
            for m in rx.finditer(text):
                review_counts[vid] = review_counts.get(vid, 0) + 1
                review_samples.setdefault(vid, [])
                if len(review_samples[vid]) < 5:
                    review_samples[vid].append(
                        "%s:%d  %s" % (path, line_of(text, m.start()),
                                       snippet(text, m.start(), 50)))

        if gen:
            continue

        # D2 自述句（不依赖词表）
        for s in sentences(text):
            if SELF.search(s) and CLAIM.search(s):
                key = h(s.lower())
                self_seen[key] = s
                if key not in baseline["self_claims"]:
                    new_self[key] = "%s  %s" % (path, s[:220])

        # D3 标题/描述里的 review 词
        for m in META.finditer(text):
            raw = next((g for g in m.groups() if g), "") or ""
            raw = re.sub(r"\s+", " ", raw).strip()
            if not raw:
                continue
            for vid, rx in review_v:
                if not rx.search(raw):
                    continue
                key = h(("%s|%s" % (vid, raw)).lower())
                meta_seen[key] = "%s [%s] %s" % (path, vid, raw[:180])
                if key not in baseline["meta_claims"]:
                    new_meta[key] = meta_seen[key]

    # ---- 输出 ----
    for path, ln, vid, sn in hard_hits[:40]:
        print("HARD %s:%d [%s] %s" % (path, ln, vid, sn))
    if len(hard_hits) > 40:
        print("HARD ... 另有 %d 条" % (len(hard_hits) - 40))

    if show_review:
        for vid, samples in review_samples.items():
            print("REVIEW %s x%d" % (vid, review_counts[vid]))
            for s in samples:
                print("   ", s)

    for key, s in list(new_self.items())[:15]:
        print("NEW-SELF %s" % s)
    if len(new_self) > 15:
        print("NEW-SELF ... 另有 %d 条" % (len(new_self) - 15))

    for key, s in list(new_meta.items())[:15]:
        print("NEW-META %s" % s)
    if len(new_meta) > 15:
        print("NEW-META ... 另有 %d 条" % (len(new_meta) - 15))

    if update:
        base = {
            "self_claims": dict(sorted(self_seen.items())),
            "meta_claims": dict(sorted(meta_seen.items())),
        }
        with open(BASELINE, "w", encoding="utf-8", newline="\n") as f:
            json.dump(base, f, ensure_ascii=False, indent=1)
            f.write("\n")
        print("baseline written: self=%d meta=%d"
              % (len(base["self_claims"]), len(base["meta_claims"])))

    review_total = sum(review_counts.values())
    print("claims: files=%d dead_skipped=%d hard=%d review=%d new_self=%d new_meta=%d"
          % (scanned, dead_skipped, len(hard_hits), review_total,
             len(new_self), len(new_meta)))

    if hard_hits or new_self or new_meta:
        if new_self or new_meta:
            print("新增自述/元信息命中需人工复核：改文案，或在 --list 确认后用 "
                  "--update-baseline 收进基线")
        sys.exit(1)


if __name__ == "__main__":
    main()
