# -*- coding: utf-8 -*-
"""生成 sitemap-images.xml：产品页 + 页内真实图片。

规则：
- 只收 products/*.html 与 zh/products/*.html 中未被 _redirects 301 的页面
- 图片只收 /images/ 下、文件真实存在、且 <img> 有 alt 的
- 标题取 alt 原文，不改写
用法：python scripts/gen_image_sitemap.py [--write]
"""
import html
import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOMAIN = "https://cncdisplay.com"
OUT = os.path.join(REPO, "sitemap-images.xml")

IMG_RE = re.compile(r"<img\b[^>]*>", re.I)
SRC_RE = re.compile(r'\bsrc="([^"]+)"', re.I)
ALT_RE = re.compile(r'\balt="([^"]*)"', re.I)
SKIP_NAMES = {"article_default.webp", "logo.png", "logo.webp"}


def load_redirect_sources():
    src = set()
    with open(os.path.join(REPO, "_redirects"), encoding="utf-8") as f:
        for line in f:
            m = re.match(r"^(\S+)\s+(\S+)\s+30[128]\s*$", line.strip())
            if m:
                src.add(m.group(1))
    return src


def is_dead(rel_url, sources):
    return rel_url in sources or rel_url + "/" in sources


def page_images(path):
    with open(path, encoding="utf-8", errors="ignore") as f:
        doc = f.read()
    seen, out = set(), []
    for tag in IMG_RE.findall(doc):
        m = SRC_RE.search(tag)
        if not m:
            continue
        src = html.unescape(m.group(1)).split("?")[0]
        if src.startswith(DOMAIN + "/images/"):
            src = src[len(DOMAIN):]
        if not src.startswith("/images/"):
            continue
        if os.path.basename(src) in SKIP_NAMES:
            continue
        if src in seen:
            continue
        alt_m = ALT_RE.search(tag)
        alt = html.unescape(alt_m.group(1)).strip() if alt_m else ""
        if not alt:
            continue
        local = os.path.join(REPO, src.lstrip("/").replace("/", os.sep))
        if not os.path.isfile(local):
            continue
        seen.add(src)
        out.append((DOMAIN + src, alt))
    return out


def esc(s):
    return (s.replace("&", "&amp;").replace("<", "&lt;")
             .replace(">", "&gt;").replace('"', "&quot;"))


def main():
    sources = load_redirect_sources()
    pages = []
    for d in ("products", "zh/products"):
        full = os.path.join(REPO, d.replace("/", os.sep))
        for name in sorted(os.listdir(full)):
            if not name.endswith(".html") or name == "index.html":
                continue
            rel_url = f"/{d}/{name}"
            if is_dead(rel_url, sources):
                continue
            imgs = page_images(os.path.join(full, name))
            if imgs:
                pages.append((DOMAIN + rel_url, imgs))

    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"',
             '        xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">',
             '']
    total = 0
    for page_url, imgs in pages:
        lines.append("  <url>")
        lines.append(f"    <loc>{esc(page_url)}</loc>")
        for url, title in imgs:
            lines += ["    <image:image>",
                      f"      <image:loc>{esc(url)}</image:loc>",
                      f"      <image:title>{esc(title)}</image:title>",
                      "    </image:image>"]
            total += 1
        lines.append("  </url>")
        lines.append("")
    lines.append("</urlset>")
    data = "\n".join(lines) + "\n"

    print(f"pages={len(pages)} images={total}")
    if "--write" in sys.argv:
        with open(OUT, "w", encoding="utf-8", newline="\n") as f:
            f.write(data)
        print(f"wrote {OUT} ({len(data.encode('utf-8'))} bytes)")


if __name__ == "__main__":
    main()
