# -*- coding: utf-8 -*-
"""feed 与本地落地页描述一致性门禁（离线，不依赖活站）。

Google Merchant Center 主数据源是 feeds/google-merchant.tsv。历史事故：
页面文案已改、feed 未同步，MC 仍读到旧描述（2026-12-07「Factory direct」、
2026-12-08 Toshiba「OEM for FANUC」）。本门禁逐行比对 TSV description 与
落地页 <p class="desc">，任何漂移都拦截提交。

同时检查 link 是否指向 _redirects 死源（301 源），因为 MC 抓到的落地页
与 feed 声明的 URL 不一致本身就会被判问题。

用法: python scripts/check_feed_parity.py
"""
import html
import io
import os
import re
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FEED = os.path.join(ROOT, "feeds", "google-merchant.tsv")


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


def url_to_file(link):
    m = re.match(r"https?://[^/]+/(.*)$", link.strip())
    rel = m.group(1) if m else link.strip().lstrip("/")
    if not rel or rel.endswith("/"):
        rel += "index.html"
    return rel


def page_desc(text):
    m = re.search(r'<p class="desc">(.*?)</p>', text, re.S)
    if not m:
        return None
    t = re.sub(r"<[^>]+>", "", m.group(1))
    return " ".join(html.unescape(t).split())


def main():
    lines = open(FEED, encoding="utf-8").read().splitlines()
    header = lines[0].split("\t")
    rows = [ln.split("\t") for ln in lines[1:] if ln.strip()]
    di, li = header.index("description"), header.index("link")
    dead = dead_sources()
    mismatch, missing, dead_link = [], [], []
    for r in rows:
        rel = url_to_file(r[li])
        if norm_path(rel) in dead:
            dead_link.append((r[0], r[li]))
        try:
            text = open(os.path.join(ROOT, rel), encoding="utf-8").read()
        except OSError:
            missing.append((r[0], rel))
            continue
        d = page_desc(text)
        if d is None:
            missing.append((r[0], rel + " (no <p class=desc>)"))
            continue
        if d != " ".join(r[di].split()):
            mismatch.append((r[0], r[di], d))

    for sku, _ in dead_link:
        print("DEAD-LINK", sku)
    for sku, rel in missing:
        print("MISSING", sku, rel)
    for sku, old, new in mismatch[:20]:
        print("DIFF", sku)
        print("  FEED:", old[:160])
        print("  PAGE:", new[:160])
    if len(mismatch) > 20:
        print("DIFF ... 另有 %d 条" % (len(mismatch) - 20))

    print("feed_parity: rows=%d mismatch=%d missing=%d dead_link=%d"
          % (len(rows), len(mismatch), len(missing), len(dead_link)))
    if mismatch or missing or dead_link:
        print("先跑 python D:/code/feed_desc_sync.py --write 或在 repo 内同步 feed 后再提交")
        sys.exit(1)


if __name__ == "__main__":
    main()
