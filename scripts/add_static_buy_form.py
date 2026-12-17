# -*- coding: utf-8 -*-
"""Add a no-JavaScript purchase form to every product page.

The PayPal Buttons widget is injected by JavaScript into a cross-origin
iframe, so the raw HTML Google fetches has no visible "Buy Now" control.
This adds a plain HTML form that posts to the Worker, which creates the
PayPal order server-side and redirects to PayPal. The JS widget stays.

Idempotent: skips pages already carrying staticBuyForm.
"""
import glob
import io
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

COUNTRIES = [
    ('CN', 'China'), ('US', 'United States'), ('DE', 'Germany'),
    ('GB', 'United Kingdom'), ('FR', 'France'), ('IT', 'Italy'),
    ('ES', 'Spain'), ('NL', 'Netherlands'), ('BE', 'Belgium'),
    ('CH', 'Switzerland'), ('SG', 'Singapore'), ('JP', 'Japan'),
    ('KR', 'S.Korea'), ('AU', 'Australia'), ('CA', 'Canada'),
    ('BR', 'Brazil'), ('IN', 'India'), ('ZA', 'South Africa'),
    ('OT', 'Other'),
]

OPTIONS = '\n'.join(
    '                <option value="%s">%s</option>' % (code, name)
    for code, name in COUNTRIES
)

FORM = '''          <form id="staticBuyForm" method="post" action="/api/checkout" style="margin:12px 0">
            <input type="hidden" name="sku" value="{sku}">
            <input type="hidden" name="qty" id="staticQty" value="1">
            <button type="submit" class="btn btn-primary" style="background:#ff6b00;color:#fff;border:0;border-radius:6px;padding:12px 28px;font-size:1rem;font-weight:700;cursor:pointer">Buy Now &mdash; <span id="staticPrice">${price}</span></button>
            <p id="staticBuyError" role="alert" style="display:none;color:#c00;font-size:13px;margin:6px 0 0"></p>
            <p style="margin:6px 0 0;font-size:13px;color:#555">Secure checkout. PayPal account or credit/debit card. Select country and phone above first.</p>
          </form>
'''

VALIDATION = '''<script>
/* staticBuyForm validation */
(function () {
  var f = document.getElementById('staticBuyForm');
  if (!f) return;
  f.noValidate = true;
  var zh = (document.documentElement.lang || 'en').toLowerCase().indexOf('zh') === 0;
  var msgDest = zh ? '请选择收货国家 / 地区。' : 'Please select a shipping country.';
  var msgPhone = zh ? '请输入带国家代码的电话号码（7-15 位数字）。' : 'Please enter a phone number with country code (7-15 digits).';
  function show(msg, el) {
    var e = document.getElementById('staticBuyError');
    if (e) { e.textContent = msg; e.style.display = 'block'; }
    if (el && el.focus) el.focus();
  }
  function hide() {
    var e = document.getElementById('staticBuyError');
    if (e) { e.textContent = ''; e.style.display = 'none'; }
  }
  f.addEventListener('submit', function (ev) {
    var c = document.getElementById('shippingCountry');
    var p = document.getElementById('buyerPhone');
    if (!c || !c.value) { ev.preventDefault(); show(msgDest, c); return; }
    var digits = p ? String(p.value || '').replace(/\\D/g, '') : '';
    if (digits.length < 7 || digits.length > 15) { ev.preventDefault(); show(msgPhone, p); return; }
  });
  ['shippingCountry', 'buyerPhone'].forEach(function (id) {
    var el = document.getElementById(id);
    if (el) {
      el.addEventListener('change', hide);
      el.addEventListener('input', hide);
    }
  });
})();
</script>
'''

SYNC = '''<script>
(function () {
  var q = document.getElementById('staticQty');
  var d = document.getElementById('qtyDisplay');
  if (!q || !d) return;
  var sync = function () {
    var n = parseInt(String(d.textContent).replace(/\\D/g, ''), 10);
    q.value = String(n >= 1 && n <= 20 ? n : 1);
  };
  if (window.MutationObserver) {
    new MutationObserver(sync).observe(d, { childList: true, characterData: true, subtree: true });
  }
  sync();
})();
</script>
'''


def price_of(src):
    m = re.search(r'<script type="application/ld\+json">(.*?)</script>', src, re.S)
    if m:
        import json
        try:
            data = json.loads(m.group(1))
        except ValueError:
            data = None
        if data:
            if isinstance(data, list):
                data = next((x for x in data if x.get('@type') == 'Product'), data[0])
            offer = data.get('offers') or {}
            if isinstance(offer, list):
                offer = offer[0]
            v = str(offer.get('price') or offer.get('lowPrice') or '')
            if v and v != '0':
                return '%.2f' % float(v)
    m = re.search(r'class="price"[^>]*>\s*\$?\s*([0-9]+(?:\.[0-9]+)?)', src)
    return '%.2f' % float(m.group(1)) if m else None


def add_attr(tag, name, form='staticBuyForm'):
    if re.search(r'\bname=', tag) or 'form="' in tag:
        return tag
    m = re.match(r'<(select|input)(\s)', tag)
    return '<%s name="%s" form="%s"%s%s' % (m.group(1), name, form, m.group(2), tag[m.end():])


def patch(src, slug):
    if 'staticBuyForm' in src:
        return None, 'already'

    # gift-wrap inputs so no JS is needed to submit them
    src, n1 = re.subn(r'(<select id="shippingCountry")', lambda m: add_attr(m.group(1), 'dest'), src)
    src, n2 = re.subn(r'(<input id="buyerPhone")', lambda m: add_attr(m.group(1), 'phone'), src)
    src, n3 = re.subn(r'(<select id="buyerSource")', lambda m: add_attr(m.group(1), 'src'), src)
    src = re.sub(
        r'(<select[^>]*id="shippingCountry"[^>]*?)(\s*>)',
        lambda m: m.group(1) + ('' if 'required' in m.group(1) else ' required aria-required="true"') + m.group(2),
        src, count=1,
    )

    # static country list, so a no-JS browser has something to pick
    src, n4 = re.subn(
        r'<option value="">[^<]*Select[^<]*</option>',
        '<option value="">&mdash; Select &mdash;</option>\n' + OPTIONS,
        src, count=1,
    )

    price = price_of(src)
    form = FORM.format(sku=slug, price=price or '')
    src, n5 = re.subn(r'(<div id="paypal-button-container")', form + r'\1', src, count=1)

    # the widget appends the same options again; keep the static ones
    src = src.replace(
        'Object.keys(DHL).forEach(',
        'Object.keys(DHL).filter(function(k){return !sel.querySelector(\'option[value="\'+k+\'"]\');}).forEach(',
    )
    src = src.replace(
        'Object.keys(window._DHL).forEach(',
        'Object.keys(window._DHL).filter(function(k){return !sel.querySelector(\'option[value="\'+k+\'"]\');}).forEach(',
    )

    src = src.replace('</body>', SYNC + VALIDATION + '</body>', 1)
    return src, 'n=%d,%d,%d,%d,%d' % (n1, n2, n3, n4, n5)


def main(apply):
    changed = skipped = 0
    problems = []
    for path in sorted(glob.glob(os.path.join(ROOT, 'products', '*.html'))):
        slug = os.path.basename(path)[:-5]
        src = io.open(path, encoding='utf-8').read()
        if 'paypal.Buttons' not in src:
            continue
        out, note = patch(src, slug)
        if out is None:
            skipped += 1
            continue
        if note != 'n=1,1,1,1,1':
            problems.append((slug, note))
        if apply:
            io.open(path, 'w', encoding='utf-8', newline='\n').write(out)
        changed += 1
    print('apply=%s changed=%d skipped=%d problems=%d' % (apply, changed, skipped, len(problems)))
    for p in problems:
        print('PROBLEM', p)


if __name__ == '__main__':
    main('--apply' in sys.argv)
