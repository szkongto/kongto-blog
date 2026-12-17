# -*- coding: utf-8 -*-
"""统一全站质量门禁 — cncdisplay.com
一键跑全部检查，任何一项失败 exit 1。pre-commit 与 CI 共用。
用法: python scripts/full_gate.py          # 全跑
      python scripts/full_gate.py --quick  # 只跑硬门禁(提交用)
"""
import os, subprocess, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

# (名称, 命令, 是否硬门禁)
GATES = [
    ("site_checker",        ["python", "scripts/site_checker.py"],             True),
    ("redirect_hard",       ["python", "scripts/audit_redirects_hard.py"],     True),
    ("redirect_chains",     ["python", "scripts/gen_redirect_worker.py", "--check"], True),
    ("link_check",          ["python", ".github/scripts/check_links_ci.py"],   True),
    ("dead_source",         ["python", "scripts/check_dead_source_edits.py"],  True),
    ("entry_check(5入口)",  ["python", "scripts/site_map.py", "--check"],      True),
    ("sitemap_quality",     ["python", "scripts/audit_sitemap_quality.py"],    True),
    ("page_standard",       ["python", "scripts/check_page_standard.py"],      True),
    ("canonical",           ["python", "scripts/check_canonical.py"],          False),
    ("lang_switch",         ["python", "scripts/check_lang_switch.py"],        False),
    ("lang_reverse",        ["python", "scripts/check_lang_reverse.py"],       False),
    ("link_correctness",    ["python", "scripts/check_link_correctness.py"],   False),
    ("knowledge_data",      ["python", "scripts/validate_knowledge_data.py"],  False),
    ("redirect_audit",      ["python", "scripts/audit_redirects.py"],          False),
    ("jsonld",              ["python", "scripts/validate_jsonld.py"],          False),
    ("aggressive_dup",      ["python", "scripts/audit_aggressive.py"],         True),
    ("product_similarity",  ["python", "scripts/product_similarity.py"],       True),
    ("model_naming",        ["python", "scripts/check_model_naming.py"],        True),
    ("image_size",          ["python", "scripts/check_image_size.py"],          True),
    ("price_consistency",   ["python", "scripts/check_price_consistency.py"],   True),
    ("price_mentions",      ["python", "scripts/check_price_mentions.py"],      True),
    ("checkout_payload",    ["python", "scripts/check_checkout_payload.py"],    True),
    ("catalog_sync",        ["python", "scripts/check_catalog_sync.py"],       True),
    ("llms_index",          ["python", "scripts/check_llms.py"],                True),
    ("css_comments",        ["python", "scripts/check_css_comments.py"],        True),
    ("cta_links",           ["python", "scripts/check_cta_links.py"],           True),
    ("claims_audit",        ["python", "scripts/check_claims.py"],              True),
    ("feed_parity",         ["python", "scripts/check_feed_parity.py"],         True),
]


def run():
    quick = '--quick' in sys.argv
    results = []
    for name, cmd, hard in GATES:
        if quick and not hard:
            continue
        # encoding='utf-8' 不可省: 子脚本都以 utf-8 输出, 而 Windows 下
        # text=True 走 locale(GBK), 结果每条 PASS/FAIL 的原因都是乱码 ——
        # 门禁拦下提交时, 用户看不到为什么被拦。
        r = subprocess.run(cmd, capture_output=True, text=True,
                           encoding='utf-8', errors='replace')
        tail = (r.stdout or '').strip().splitlines()
        tail = tail[-1] if tail else ''
        ok = r.returncode == 0
        results.append((name, ok, tail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {tail[:80]}")

    failed = [n for n, ok, _ in results if not ok]
    print(f"\n{'='*50}")
    if failed:
        print(f"FAIL: {len(failed)} 项未过 — {', '.join(failed)}")
        print("先修这些再提交，别用 --no-verify 绕过")
        sys.exit(1)
    print("ALL GATES PASSED")
    sys.exit(0)


if __name__ == '__main__':
    run()
