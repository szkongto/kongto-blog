#!/usr/bin/env python3
"""产品页重复度门禁：任意两页不得共享过多正文。

背景：产品页长期靠模板扩写，页面之间大段复用“安全须知/拆装步骤/质保说明”，
搜索引擎会把它们当作薄内容。本脚本只比较产品页正文（去掉导航、页头、页脚、
脚本与样式），用两种口径判定：

  1. 5-gram Jaccard > 0.20         —— 整体措辞高度雷同
  2. 共享句子占较短页 > 10%        —— 整句照搬（Jaccard 会被少量改写稀释）

任一超限即失败。用 --report 只看结果不返回非零退出码。

用法：
    python scripts/product_similarity.py            # 门禁用，超限退出 1
    python scripts/product_similarity.py --report   # 只报告
    python scripts/product_similarity.py --pair a.html b.html   # 单对详情
"""

from __future__ import annotations

import argparse
import io
import itertools
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
PRODUCTS = ROOT / "products"

JACCARD_LIMIT = 0.20
SHARED_SENTENCE_LIMIT = 0.10
MIN_SENTENCE_WORDS = 6
# 正文句子数低于此值的页面属于“薄页”，单列 backlog，不参与硬判定：
# 句子太少时任何一条共用模板句都会把比例推过阈值，判定没有区分度。
MIN_SUBSTANTIVE_SENTENCES = 25
BASELINE = ROOT / "scripts" / "product_similarity_baseline.txt"

DROP_BLOCKS = re.compile(
    r"<(script|style|header|footer|nav|table|select|label|button|form)\b[^>]*>.*?</\1>",
    re.S | re.I,
)
# 结账表单、政策条、页尾 CTA 是站点组件，逐页必需，不计入正文重复度。
DROP_COMPONENTS = re.compile(
    r'<div class="(?:info-box-lg|ctr-pad)"[^>]*>.*?</div>|<p class="hint-sm"[^>]*>.*?</p>',
    re.S | re.I,
)
SELF_CLOSING = re.compile(r"<(?:input|img|br|meta|link|hr)\b[^>]*/?>", re.I)
TAG = re.compile(r"<[^>]+>")
WORD = re.compile(r"[a-z0-9]+")
SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
SPACE = re.compile(r"\s+")


HERO_START = re.compile(r'<div class="product-info"[^>]*>', re.I)


def drop_hero(html: str) -> str:
    """去掉购买区（型号标题/价格/加入购物车/支付按钮）。

    这一块每页结构相同、措辞由模板生成，属于站点组件而非正文，
    不参与重复度比较；否则所有产品页都会因同一段价格与 CTA 互相判重。
    按 div 深度配对截取，不能用非贪婪正则 —— 购买区内部还有嵌套 div。
    """
    m = HERO_START.search(html)
    if not m:
        return html
    depth = 0
    for tag in re.finditer(r"<(/?)div\b[^>]*>", html[m.start():], re.I):
        depth += -1 if tag.group(1) else 1
        if depth == 0:
            end = m.start() + tag.end()
            return html[: m.start()] + " " + html[end:]
    return html


def visible_text(path: Path) -> str:
    html = path.read_text(encoding="utf-8", errors="ignore")
    body = html.split("<body", 1)
    html = body[1] if len(body) == 2 else html
    html = drop_hero(html)
    html = DROP_COMPONENTS.sub(" ", html)
    html = SELF_CLOSING.sub(" ", html)
    html = DROP_BLOCKS.sub(" ", html)
    text = TAG.sub(" ", html)
    return SPACE.sub(" ", text).strip()


def normalize(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^a-z0-9!.?]+", " ", text)
    return SPACE.sub(" ", text).strip()


def shingles(text: str, size: int = 5) -> set[tuple[str, ...]]:
    words = WORD.findall(text)
    return {tuple(words[i : i + size]) for i in range(len(words) - size + 1)}


def sentences(text: str) -> set[str]:
    out = set()
    for raw in SENTENCE_SPLIT.split(text):
        norm = SPACE.sub(" ", raw).strip()
        if len(WORD.findall(norm)) >= MIN_SENTENCE_WORDS:
            out.add(norm)
    return out


def redirect_sources() -> set[str]:
    """_redirects 源页在边缘被 301，永远不下发，不参与重复度比较。"""
    path = ROOT / "_redirects"
    srcs = set()
    if path.exists():
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) >= 2:
                src = parts[0]
                srcs.add(src)
                srcs.add(src.rstrip("/") + "/")
    return srcs


def page_list() -> list[Path]:
    srcs = redirect_sources()
    pages = []
    for page in sorted(PRODUCTS.glob("*.html")):
        if page.name == "index.html":
            continue
        if "/products/" + page.name in srcs:
            continue
        pages.append(page)
    return pages


def analyse() -> list[dict]:
    pages = page_list()
    data = {}
    for page in pages:
        text = normalize(visible_text(page))
        data[page.name] = {
            "shingles": shingles(text),
            "sentences": sentences(text),
        }

    results = []
    for a, b in itertools.combinations(sorted(data), 2):
        da, db = data[a], data[b]
        union = da["shingles"] | db["shingles"]
        jac = len(da["shingles"] & db["shingles"]) / len(union) if union else 0.0
        shared = da["sentences"] & db["sentences"]
        denom = min(len(da["sentences"]), len(db["sentences"]))
        ratio = len(shared) / denom if denom else 0.0
        results.append(
            {
                "a": a,
                "b": b,
                "jaccard": jac,
                "shared": len(shared),
                "ratio": ratio,
                "sentences_a": len(da["sentences"]),
                "sentences_b": len(db["sentences"]),
                "shared_sentences": sorted(shared)[:5],
            }
        )
    return results


def in_scope(r: dict) -> bool:
    return (
        r["sentences_a"] >= MIN_SUBSTANTIVE_SENTENCES
        and r["sentences_b"] >= MIN_SUBSTANTIVE_SENTENCES
    )


def failed(results: list[dict]) -> list[dict]:
    return [
        r
        for r in results
        if in_scope(r)
        and (r["jaccard"] > JACCARD_LIMIT or r["ratio"] > SHARED_SENTENCE_LIMIT)
    ]


def pair_key(r: dict) -> str:
    return "	".join(sorted((r["a"], r["b"])))


def load_baseline() -> set[str]:
    if not BASELINE.exists():
        return set()
    return {
        line.strip()
        for line in BASELINE.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }


def thin_pages(results: list[dict]) -> set[str]:
    names = set()
    for r in results:
        if r["sentences_a"] < MIN_SUBSTANTIVE_SENTENCES:
            names.add(r["a"])
        if r["sentences_b"] < MIN_SUBSTANTIVE_SENTENCES:
            names.add(r["b"])
    return names


def print_pair(r: dict) -> None:
    print(
        f"{r['a']} <> {r['b']}: jaccard={r['jaccard']:.3f} "
        f"shared_sentences={r['shared']} ({r['ratio']:.1%})"
    )
    for s in r["shared_sentences"]:
        print(f"    | {s[:160]}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true", help="只报告，不按失败退出")
    ap.add_argument("--pair", nargs=2, metavar=("A", "B"), help="查看单对详情")
    ap.add_argument(
        "--update-baseline",
        action="store_true",
        help="把当前全部超限对写入基线（只在人工确认后使用）",
    )
    args = ap.parse_args()

    if args.pair:
        a, b = (Path(x).name for x in args.pair)
        ta = normalize(visible_text(PRODUCTS / a))
        tb = normalize(visible_text(PRODUCTS / b))
        union = shingles(ta) | shingles(tb)
        shared = sentences(ta) & sentences(tb)
        denom = min(len(sentences(ta)), len(sentences(tb)))
        r = {
            "a": a,
            "b": b,
            "jaccard": len(shingles(ta) & shingles(tb)) / len(union) if union else 0.0,
            "shared": len(shared),
            "ratio": len(shared) / denom if denom else 0.0,
            "shared_sentences": sorted(shared),
        }
        print_pair(r)
        return 0

    results = analyse()
    bad = failed(results)
    baseline = load_baseline()

    if args.update_baseline:
        BASELINE.write_text(
            "# 产品页重复度存量基线，2026-11-29 生成。\n"
            "# 同日重建一次：比较前移除了购买区（型号标题/价格/购物车/支付按钮），\n"
            "# 该块由模板生成、每页必备，算进正文会让所有产品页互相判重。\n"
            "# 每行一对（tab 分隔）。新页面或改写页面不得新增对；\n"
            "# 修好一对就从这里删一行，基线只减不增。\n"
            + "".join(f"{pair_key(r)}\n" for r in sorted(bad, key=pair_key)),
            encoding="utf-8",
        )
        print(f"基线已写入 {BASELINE}：{len(bad)} 对")
        return 0

    new_bad = [r for r in bad if pair_key(r) not in baseline]
    debt = len(bad) - len(new_bad)
    thin = thin_pages(results)

    if new_bad:
        for r in sorted(new_bad, key=lambda r: (r["jaccard"], r["ratio"]), reverse=True):
            print_pair(r)

    stale = baseline - {pair_key(r) for r in bad}
    if stale:
        print(f"基线里有 {len(stale)} 对已不再超限，可从基线删除。")

    if not new_bad:
        worst = sorted(
            (r for r in bad if pair_key(r) in baseline),
            key=lambda r: (r["jaccard"], r["ratio"]),
            reverse=True,
        )[:3]
        for r in worst:
            print_pair(r)

    if new_bad:
        print(
            f"FAIL 产品页重复度新增超限 {len(new_bad)} 对 "
            f"(jaccard>{JACCARD_LIMIT} 或 共享句>{SHARED_SENTENCE_LIMIT:.0%})；"
            f"存量基线 {debt} 对"
        )
    else:
        print(
            f"OK 产品页重复度无新增超限；存量基线 {debt} 对，"
            f"薄页 {len(thin)} 个待扩写(<{MIN_SUBSTANTIVE_SENTENCES} 句)"
        )

    if new_bad and not args.report:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
