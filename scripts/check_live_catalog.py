# -*- coding: utf-8 -*-
"""硬门禁: 线上 cncdisplay-orders Worker 的结账目录与仓库 catalog.js 一致。

背景: 2026-12-25 页面和 feed 把 Okuma OSP5000/5020 改成 $380、新增 OSP7000 $420，
但 orders Worker 不在自动部署里，线上仍是 12-17 的 $350/无 OSP7000，导致
OSP7000 下单 400、另两款结账价与页面不一致。local check_catalog_sync.py
只能证明仓库同步，证明不了线上已部署。

检查: 从 Cloudflare API 拉生产 Worker 脚本，逐个 SKU 比对 price。
用法: python scripts/check_live_catalog.py
环境: CLOUDFLARE_API_TOKEN, CLOUDFLARE_ACCOUNT_ID（本地缺省读 site_analytics_config.json）
"""
import io
import json
import os
import re
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

LOCAL_CFG = r'D:\code\site_analytics_config.json'
SCRIPT = 'cncdisplay-orders'


def cfg():
    token = os.environ.get('CLOUDFLARE_API_TOKEN')
    acct = os.environ.get('CLOUDFLARE_ACCOUNT_ID')
    if (not token or not acct) and os.path.exists(LOCAL_CFG):
        d = json.load(open(LOCAL_CFG, encoding='utf-8'))
        token = token or d.get('cloudflare_api_token')
        acct = acct or d.get('cloudflare_account_id')
    if not token or not acct:
        sys.exit('FAIL: missing CLOUDFLARE_API_TOKEN / CLOUDFLARE_ACCOUNT_ID')
    return token, acct


def repo_catalog():
    src = io.open(
        os.path.join(ROOT, 'worker', 'src', 'catalog.js'), encoding='utf-8'
    ).read()
    m = re.search(r'export default\s+(\{.*\});', src, re.S)
    if not m:
        sys.exit('FAIL: cannot parse worker/src/catalog.js')
    return json.loads(m.group(1))


def live_catalog():
    token, acct = cfg()
    url = (
        f'https://api.cloudflare.com/client/v4/accounts/{acct}/workers/'
        f'services/{SCRIPT}/environments/production/content'
    )
    req = urllib.request.Request(
        url, headers={'Authorization': f'Bearer {token}'}
    )
    try:
        raw = urllib.request.urlopen(req, timeout=60).read()
    except urllib.error.HTTPError as e:
        sys.exit(f'FAIL: Cloudflare API HTTP {e.code}: {e.read()[:300]!r}')
    text = raw.decode('utf-8', 'replace')
    # Bundled worker keeps the catalog object literal with double quotes.
    out = {}
    for m in re.finditer(
        r'"([a-z0-9][a-z0-9.-]+)":\s*\{\s*"price":\s*([0-9]+(?:\.[0-9]+)?)'
        r',\s*"weight":\s*([0-9]+(?:\.[0-9]+)?)',
        text,
    ):
        out[m.group(1)] = {
            'price': float(m.group(2)),
            'weight': float(m.group(3)),
        }
    if not out:
        sys.exit('FAIL: cannot parse catalog from live Worker bundle')
    return out


def main():
    repo = repo_catalog()
    live = live_catalog()
    problems = []
    for slug in sorted(set(repo) | set(live)):
        if slug not in live:
            problems.append(f'线上缺产品: {slug} (页面=${repo[slug]["price"]})')
            continue
        if slug not in repo:
            problems.append(f'线上多出过期产品: {slug} (线上=${live[slug]["price"]})')
            continue
        rp, lp = float(repo[slug]['price']), live[slug]['price']
        rw, lw = float(repo[slug]['weight']), live[slug]['weight']
        if abs(rp - lp) > 0.001:
            problems.append(f'{slug}: 线上价=${lp:.2f} 仓库=${rp:.2f}')
        if abs(rw - lw) > 0.001:
            problems.append(f'{slug}: 线上重量={lw} 仓库={rw}')
    if problems:
        print(f'FAIL: 线上 Worker 与仓库目录不一致 {len(problems)} 项')
        for p in problems[:50]:
            print('  ' + p)
        print('修法: 在 worker/ 下跑 wrangler deploy 重新部署 cncdisplay-orders')
        return 1
    print(f'OK: 线上 {SCRIPT} 目录与仓库 {len(repo)} 个 SKU 的 price/weight 一致')
    return 0


if __name__ == '__main__':
    sys.exit(main())
