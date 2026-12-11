# -*- coding: utf-8 -*-
"""型号邻近价格漂移检查 — cncdisplay.com

背景：2026-12-12 发现 0093 已调价到 $175，产品页、og、JSON-LD、CTA 四处都对，
但 6 篇正文页（指南、FAQ、成本对比、恢复的 0093 文章）仍写着 $155。
原因不是哪一处写错，而是价格真源只在产品页：`check_price_consistency.py` 只断言
单个产品页内部一致，从不比较正文页里手写的价格。手写散文没有真源，就会停在旧价。

本检查补这一类盲区，规则：
  1. 型号 → 现价的映射只从产品页取（`<span|div class="price">`），产品页是唯一真源。
  2. 扫描 products/ 与 zh/ 之外的所有 HTML。
  3. 同一行内出现型号 且 出现金额：
     - 只有一个金额且 ≠ 现价 → FAIL（精确命中，几乎不可能是别的东西）
     - 多个金额（区间、竞品对比、停机损失）→ 只 WARN，列出来人工看
  4. `_redirects` 的死源文件跳过：改了也不上线，报出来只是噪音。
  5. 卡片规则：`<a href="/products/xxx.html">` 卡片里写的金额必须等于该产品页现价。
     品牌页会把「同一模块覆盖的兼容型号」也做成卡片（BE411 链到 BC110 页），
     这种卡片没有自己的产品页，型号映射抓不到，只能按链接目标校验。

用法：python scripts/check_price_mentions.py
退出码 0 = 无单值冲突（可能带 WARN），1 = 有单值冲突。
"""
import glob
import io
import os
import re
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

PRICE_RE = re.compile(r'<(?:span|div) class="price">\s*\$?([\d,]+)')
AMOUNT_RE = re.compile(r"\$([\d,]+)")
SUFFIX_RE = re.compile(r"-(?:crt-)?(?:lcd|to-lcd)-upgrade$")


def catalog() -> dict:
    """型号正则 → 现价。型号取自产品页文件名，避免 title 里的交叉型号串价。"""
    out = {}
    for path in sorted(glob.glob("products/*.html")):
        if path.endswith("index.html"):
            continue
        text = open(path, encoding="utf-8").read()
        m = PRICE_RE.search(text)
        if not m:
            continue
        price = int(m.group(1).replace(",", ""))
        slug = os.path.basename(path)[:-5]
        base = SUFFIX_RE.sub("", slug)
        base = re.sub(r"-crt$", "", base)
        variants = {base}
        head, _, tail = base.partition("-")
        if tail.count("-") >= 1 and re.search(r"\d", tail):
            variants.add(tail)
        for v in variants:
            # 纯尺寸/纯数字片段（14-inch、9pin）会在正文里当通用词命中，必须排除。
            # 真型号至少有一段字母与数字混写：a61l、d15cm、mdt962b、6fc3988。
            if not any(re.search(r"[a-z]+\d|\d+[a-z]+", seg) for seg in v.split("-")):
                continue
            pat = re.escape(v).replace(r"\-", r"[- ]?")
            out.setdefault(re.compile(pat, re.I), price)
    return out


def dead_sources() -> set:
    out = set()
    if not os.path.exists("_redirects"):
        return out
    for line in open("_redirects", encoding="utf-8"):
        parts = line.split()
        if len(parts) >= 2 and not line.startswith("#"):
            out.add(parts[0].lstrip("/"))
    return out


def slug_prices() -> dict:
    """产品页 slug → 现价。用于品牌页卡片这类「卡片链到产品页」的写法。"""
    out = {}
    for path in sorted(glob.glob("products/*.html")):
        if path.endswith("index.html"):
            continue
        text = open(path, encoding="utf-8").read()
        m = PRICE_RE.search(text)
        if m:
            out[os.path.basename(path)[:-5]] = int(m.group(1).replace(",", ""))
    return out


# <a href="/products/xxx.html"> ... 卡片内容 ... </a>
CARD_RE = re.compile(r'<a[^>]+href="/products/([a-z0-9\-]+)\.html"[^>]*>(.*?)</a>', re.S | re.I)


def check_cards(f: str, text: str, prices: dict) -> list:
    """卡片链到产品页，卡片里写的价格必须等于该产品页现价。

    品牌页常把「同一模块覆盖的兼容型号」也做成卡片（如 BE411 链到 BC110 页），
    这类卡片没有自己的产品页，正文型号映射抓不到，只能按链接目标校验。
    """
    rows = []
    for m in CARD_RE.finditer(text):
        slug, body = m.group(1), m.group(2)
        if slug not in prices:
            continue
        amounts = {int(a.replace(",", "")) for a in AMOUNT_RE.findall(body)}
        if not amounts or amounts == {prices[slug]}:
            continue
        line = text.count("\n", 0, m.start()) + 1
        plain = re.sub(r"<[^>]+>", " ", body)
        plain = re.sub(r"\s+", " ", plain).strip()[:100]
        rows.append((f, line, prices[slug], sorted(amounts), plain))
    return rows


def main() -> int:
    models = catalog()
    prices = slug_prices()
    dead = dead_sources()
    skip_dirs = ("products" + os.sep, "zh" + os.sep, "_site" + os.sep, ".git" + os.sep)
    files = [f for f in glob.glob("**/*.html", recursive=True)
             if not any(f.startswith(d) for d in skip_dirs)
             and os.path.basename(f)[:4] != "tmp_"]

    hard, warn = [], []
    for f in files:
        if f.replace(os.sep, "/") in dead:
            continue
        raw = open(f, encoding="utf-8", errors="replace").read()
        card_lines = {r[1] for r in check_cards(f, raw, prices)}
        for i, line in enumerate(raw.splitlines(), 1):
            price = None
            for pat, p in models.items():
                if pat.search(line):
                    price = p
                    break
            if price is None:
                continue
            amounts = {int(a.replace(",", "")) for a in AMOUNT_RE.findall(line)}
            if not amounts or amounts == {price}:
                continue
            # 同一行已被卡片规则按链接目标判过，避免重复报。
            if i in card_lines:
                continue
            text = re.sub(r"<[^>]+>", " ", line)
            text = re.sub(r"\s+", " ", text).strip()[:120]
            row = (f, i, price, sorted(amounts), text)
            (hard if len(amounts) == 1 else warn).append(row)
        for row in check_cards(f, raw, prices):
            (hard if row[2] not in row[3] else warn).append(row)

    for row in hard:
        print("FAIL %s:%d 现价 $%d 行内 $%s | %s" % row)
    for row in warn:
        print("WARN %s:%d 现价 $%d 行内 %s | %s" % row)

    print("[PRICE-MENTIONS] files=%d models=%d hard=%d warn=%d"
          % (len(files), len(models), len(hard), len(warn)))
    return 1 if hard else 0


if __name__ == "__main__":
    raise SystemExit(main())
