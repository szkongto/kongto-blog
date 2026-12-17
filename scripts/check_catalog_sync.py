# -*- coding: utf-8 -*-
"""硬门禁: Worker 结账目录与产品页/feed 价格一致。

背景: 2026-12-12 把 HEIDENHAIN BC110 页面和 feed 改成 $480，但没重跑
gen_catalog.py，Worker 仍按 catalog.js 里的 $299 建 PayPal 订单。
Google Merchant Center 要求结账价格与 feed 一致。

检查:
1. worker/src/catalog.js 与 scripts/gen_catalog.py 从 products/*.html 生成的内容一致
2. feeds/google-merchant.tsv 每行 price 与该产品页 JSON-LD price 一致

用法: python scripts/check_catalog_sync.py
"""
import glob
import io
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
import gen_catalog  # noqa: E402
sys.stdout.reconfigure(encoding='utf-8', errors='replace')


def parse_catalog():
    src = io.open(os.path.join(ROOT, 'worker', 'src', 'catalog.js'), encoding='utf-8').read()
    m = re.search(r'export default\s+(\{.*\});', src, re.S)
    if not m:
        raise ValueError('worker/src/catalog.js: cannot find export default object')
    return json.loads(m.group(1))


def build_expected():
    products = {}
    for path in sorted(glob.glob(os.path.join(ROOT, 'products', '*.html'))):
        slug = os.path.basename(path)[:-5]
        src = io.open(path, encoding='utf-8').read()
        price, weight = gen_catalog.price_of(src), gen_catalog.weight_of(src)
        if price is None or weight is None:
            continue
        products[slug] = {
            'price': price,
            'weight': weight,
            'title': gen_catalog.title_of(src, slug),
        }
    return products


def check_feed(products):
    lines = io.open(
        os.path.join(ROOT, 'feeds', 'google-merchant.tsv'), encoding='utf-8'
    ).read().splitlines()
    header = lines[0].split('\t')
    li, pi, idi = header.index('link'), header.index('price'), header.index('id')
    problems = []
    checked = 0
    for line in lines[1:]:
        if not line.strip():
            continue
        row = line.split('\t')
        link = row[li]
        if '/products/' not in link:
            continue
        slug = link.split('/products/', 1)[1].split('#')[0].split('?')[0]
        if not slug.endswith('.html'):
            continue
        slug = slug[:-5]
        product = products.get(slug)
        if not product:
            problems.append(f"feed {row[idi]}: 产品页无价格/重量 ({slug})")
            continue
        m = re.match(r'\s*([0-9]+(?:\.[0-9]+)?)', row[pi])
        if not m:
            problems.append(f"feed {row[idi]}: 无法解析 price={row[pi]!r}")
            continue
        checked += 1
        if abs(float(m.group(1)) - product['price']) > 0.001:
            problems.append(
                f"feed {row[idi]}: feed=${m.group(1)} 页面=${product['price']:.2f} ({slug})"
            )
    return checked, problems


def main():
    expected = build_expected()
    try:
        actual = parse_catalog()
    except Exception as exc:
        print(f'FAIL: {exc}')
        return 1

    problems = []
    for slug in sorted(set(expected) | set(actual)):
        if slug not in actual:
            problems.append(f'catalog 缺产品: {slug}')
            continue
        if slug not in expected:
            problems.append(f'catalog 多出无价产品: {slug}')
            continue
        e, a = expected[slug], actual[slug]
        if abs(float(a.get('price', -1)) - e['price']) > 0.001:
            problems.append(
                f'{slug}: catalog 价格=${a.get("price")} 页面=${e["price"]:.2f}'
            )
        if abs(float(a.get('weight', -1)) - e['weight']) > 0.001:
            problems.append(
                f'{slug}: catalog 重量={a.get("weight")} 页面={e["weight"]}'
            )
        if a.get('title') != e['title']:
            problems.append(f'{slug}: catalog 标题与页面 h1 不一致')

    feed_checked, feed_problems = check_feed(expected)
    problems.extend(feed_problems)

    if problems:
        print(f'FAIL: catalog/feed 价格同步问题 {len(problems)} 项')
        for p in problems[:50]:
            print('  ' + p)
        if len(problems) > 50:
            print(f'  ... 另有 {len(problems) - 50} 项')
        print('修法: 改价后跑 python scripts/gen_catalog.py，并同步页面与 feed')
        return 1
    print(
        f'OK: catalog 与 {len(expected)} 个产品页一致; feed {feed_checked} 行价格与页面一致'
    )
    return 0


if __name__ == '__main__':
    sys.exit(main())
