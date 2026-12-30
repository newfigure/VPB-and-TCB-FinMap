#!/usr/bin/env python3
"""Kiểm tra tự động cho website FinMap.

  python tests/check_site.py index.html                      kiểm tra đầy đủ bằng Chromium
  python tests/check_site.py index.html --browser firefox    dùng trình duyệt khác (firefox, webkit)
  python tests/check_site.py index.html --links              chỉ kiểm tra link nguồn, chỉ cảnh báo

Trả về mã 1 khi có lỗi, để GitHub không đăng bản hỏng.
"""
import html as html_lib
import argparse, base64, concurrent.futures, datetime, hashlib, json, os, pathlib, re, sys, tempfile, time, urllib.error, urllib.parse, urllib.request

P = argparse.ArgumentParser()
P.add_argument('page'); P.add_argument('--browser', default='chromium', choices=['chromium', 'firefox', 'webkit'])
P.add_argument('--links', action='store_true'); P.add_argument('--shots', default='test-results')
A = P.parse_args()
FILE = pathlib.Path(A.page).resolve(); SRC = FILE.read_text(encoding='utf8')
SHOTS = pathlib.Path(A.shots); BAD = re.compile(r'NaN|undefined|\bnull\b|Infinity|\[object')
WIDTHS = (320, 360, 390, 768, 1024, 1366, 1920)
results = []


class Case:
    """Một trường hợp kiểm tra. Lỗi được gom lại để thấy hết trong một lần chạy."""
    def __init__(self, group, name): self.group, self.name, self.problems = group, name, []
    def __enter__(self): self.t = time.time(); return self
    def check(self, ok, message):
        if not ok: self.problems.append(message)
    def __exit__(self, kind, error, tb):
        if error and not isinstance(error, KeyboardInterrupt):
            self.problems.append('Không chạy được: ' + str(error).splitlines()[0][:200])
        results.append(self)
        print(('ĐẠT ' if not self.problems else 'LỖI ') + f'[{self.group}] {self.name} ({time.time() - self.t:.1f}s)', flush=True)
        for p in self.problems[:8]: print('     - ' + p)
        if len(self.problems) > 8: print(f'     - và {len(self.problems) - 8} lỗi khác')
        return not isinstance(error, KeyboardInterrupt)


def summary(title, warn=False):
    failed = [c for c in results if c.problems]; mark = '⚠️' if warn else '❌'
    text = f'## {title}\n\n**{len(results) - len(failed)}/{len(results)} trường hợp đạt**\n\n| | Nhóm | Trường hợp | Chi tiết |\n|---|---|---|---|\n'
    for c in failed + [c for c in results if not c.problems]:
        text += f"| {mark if c.problems else '✅'} | {c.group} | {c.name} | {'<br>'.join(p.replace('|', '/') for p in c.problems[:5])} |\n"
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf8') as f: f.write(text + '\n')
    print(f'\n{len(results) - len(failed)}/{len(results)} trường hợp đạt'); return failed


def vn(x): return float(x.replace('.', '').replace(',', '.').replace('−', '-'))
def en(x): return float(x.replace(',', '').replace('−', '-'))


def check_links():
    urls = sorted({u.split('#')[0] for u in re.findall(r'''["'](https://[^"'\s<>\\`$]+)["']''', SRC) if 'fonts' not in u})
    def ask(u):
        for method in ('HEAD', 'GET'):
            try:
                r = urllib.request.Request(u, method=method, headers={'User-Agent': 'Mozilla/5.0 (FinMap link check)'})
                with urllib.request.urlopen(r, timeout=25) as a: return u, a.status
            except urllib.error.HTTPError as e: code = e.code
            except Exception as e: code = type(e).__name__
        return u, code
    with concurrent.futures.ThreadPoolExecutor(8) as pool: answers = list(pool.map(ask, urls))
    with Case('Link', f'{len(urls)} link nguồn còn mở được') as c:
        # 403/429 thường là trang chặn máy tự động, không phải link hỏng.
        for u, code in answers: c.check(code in (200, 202, 204, 206, 401, 403, 405, 406, 429, 999), f'{code}: {u}')
    summary('Kiểm tra link nguồn FinMap', warn=True); sys.exit(0)


if A.links: check_links()
from playwright.sync_api import sync_playwright

with Case('File', 'Trang là một file hoàn chỉnh') as c:
    c.check(SRC.lstrip().lower().startswith('<!doctype html'), 'Thiếu <!doctype html> ở đầu file')
    c.check(SRC.rstrip().lower().endswith('</html>'), 'File bị cắt giữa chừng, thiếu </html> ở cuối')
    c.check(len(SRC.encode()) < 25_000_000, 'File lớn hơn 25 MB, trang sẽ tải rất chậm')
    c.check('{{media:' not in SRC, 'Còn chỗ trống chưa ghép ảnh')
with Case('Google', 'Có tiêu đề, mô tả và cho phép tìm kiếm') as c:
    head = SRC[:SRC.find('</head>')]
    c.check(re.search(r'<title>[^<]{10,}</title>', head), 'Thiếu tiêu đề trang')
    c.check(re.search(r'<meta name="description" content="[^"]{50,}"', head), 'Thiếu mô tả trang')
    c.check('noindex' not in head, 'Trang đang cấm Google (noindex)')

# ---------- An ninh ----------
ALLOWED = {x.strip().lower() for x in (pathlib.Path(__file__).parent / 'allowed_domains.txt').read_text(encoding='utf8').splitlines() if x.strip() and not x.startswith('#')}
CSP = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]*)">', SRC); CSP = CSP[1] if CSP else ''
with Case('An ninh', 'Chỉ dẫn link tới tên miền đã duyệt (chặn quảng cáo lạ)') as c:
    hosts = {(urllib.parse.urlsplit(u).hostname or '').lower() for u in re.findall(r'''(?:https?:)?//[A-Za-z0-9][A-Za-z0-9.-]*\.[a-z]{2,}(?=[/"'\\s?#:]|$)[^"'\s<>\\`$]*''', SRC)}
    for h in sorted(hosts - ALLOWED - {''}): c.check(h.endswith('w3.org'), f'Tên miền chưa duyệt: {h}')
with Case('An ninh', 'Lớp khóa nội dung còn nguyên, đúng dấu vân tay mã lệnh') as c:
    c.check(CSP, 'Thiếu lớp khóa (Content-Security-Policy). Hãy tạo lại file bằng make_public.py')
    for need in ("default-src 'none'", "base-uri 'none'", "form-action 'none'"): c.check(need in CSP, f'Thiếu {need}')
    rule = re.search(r'script-src ([^;]*)', CSP); c.check(rule and not re.search(r"unsafe|https?:|\*|'self'|data:", rule[1]), 'Lớp khóa cho phép chạy mã lạ')
    c.check(SRC.find('Content-Security-Policy') < SRC.find('<script'), 'Lớp khóa phải nằm trước mọi mã lệnh')
    for i, x in enumerate(re.findall(r'<script>(.*?)</script>', SRC, re.S), 1): c.check(base64.b64encode(hashlib.sha256(x.encode()).digest()).decode() in CSP, f'Đoạn mã {i} đã bị sửa sau khi khóa')
    c.check(not re.search(r'<script\s|<iframe|<object|<embed|<form|http-equiv="refresh"', re.sub(r'<script>.*?</script>', '', SRC, flags=re.S)), 'Có thẻ lạ (script, iframe, form hoặc chuyển trang)')
with Case('An ninh', 'Link ngoài không điều khiển được trang này') as c:
    for x in re.findall(r'<a [^>]*target="_blank"[^>]*>', SRC): c.check('noopener' in x, 'Link thiếu rel="noopener": ' + x[:80])

with sync_playwright() as pw:
    browser = getattr(pw, A.browser).launch()
    TIMEOUT = 8000

    def open_page(lang='vi', width=1366, height=900, motion='reduce', opening=False, **kw):
        ctx = browser.new_context(viewport={'width': width, 'height': height}, reduced_motion=motion, **kw)
        g = ctx.new_page(); g.set_default_timeout(TIMEOUT); g.errors = []; g.outside = []
        g.on('pageerror', lambda e: g.errors.append(str(e).splitlines()[0]))
        g.on('request', lambda r: g.outside.append(r.url) if r.url.startswith('http') else None)
        g.goto(FILE.as_uri()); choose(g, lang)
        if not opening: skip(g)
        return g

    def skip(g):
        # Hiệu ứng mở đầu che trang trong vài giây; khách bấm một cái là qua.
        if g.locator('#opening').count(): g.mouse.click(5, 500); g.wait_for_timeout(60)

    def choose(g, lang):
        g.evaluate("l=>document.querySelector(`[data-lang=${l}]`).click()", lang); g.wait_for_timeout(200)

    def go(g, route, wait=110):
        g.evaluate("r=>{document.querySelectorAll('dialog[open]').forEach(d=>d.close());location.hash=r}", route); g.wait_for_timeout(wait)

    def text_ok(c, g, where):
        t = g.inner_text('body'); m = BAD.search(t)
        if g.evaluate("document.documentElement.lang") == 'ko':
            for name in g.evaluate("[...document.querySelectorAll('.wRefs a,.wCredits a,.wBasket span,.wSoon h2')].map(a=>a.innerText)"): t = t.replace(name, '')  # tên tài liệu gốc giữ tiếng Anh
            left = re.search(r'\{[vt|#]|VND (?:billion|trillion)|\btỷ đồng\b|\d\d/\d\d/\d{4}|\b(?:the|and|with) \w+', t); c.check(not left, f"{where}: còn chữ chưa dịch \"{t[max(0, left.start() - 30):left.end() + 20] if left else ''}\"".replace('\n', ' '))
        c.check(not m, f"{where}: có chữ lỗi \"{t[max(0, m.start() - 30):m.end() + 15] if m else ''}\"".replace('\n', ' '))

    def shot(g, name):
        SHOTS.mkdir(parents=True, exist_ok=True); g.screenshot(path=str(SHOTS / f'{A.browser}-{name}.png'))

    g = open_page()
    D = g.evaluate("""()=>({ledger,board,sectorBook,photos:Object.keys(newsPhotos),links:Object.keys(newsLinks),
      en:allNews((e,v)=>e),vi:allNews((e,v)=>v),ko:allNews((e,v,k)=>k),hosts:newsHosts,spare:Object.keys(spareAlts((e,v)=>e))})""")
    ids = [n['id'] for n in D['en']]
    cards = [json.JSONDecoder().raw_decode(SRC[m.end():])[0] for m in re.finditer(r'const metrics=(?=\{"macro")', SRC)]
    routes = ['home', 'metrics', *[f'map/{i}' for i in range(1, 6)], *[f'guide/{i}' for i in range(1, 6)], 'years', 'loans', 'compare', 'simulators', 'news', 'conclusion', 'sources']
    LANDS = g.evaluate("typeof worldCountries==='undefined'?[]:worldCountries.map(c=>({...c,id:c.id.toLowerCase()}))")
    TRADES = g.evaluate("typeof worldIndustries==='undefined'?[]:[...worldIndustries,...(typeof worldShares==='undefined'?[]:[worldShares])].map(c=>({id:c.id,name:c.name}))")
    BANKS = g.evaluate("worldBanks.map(b=>({id:b.id,name:b.name}))"); routes += [f'micro/{b["id"]}' for b in BANKS]
    routes += ['intro', 'macro', *[f'macro/{x["id"]}' for x in LANDS], 'micro', *[f'micro/{x["id"]}' for x in TRADES]]

    # ---------- Giới thiệu và kinh tế vĩ mô ----------
    with Case('Vĩ mô', 'Có đủ 6 nền kinh tế, mỗi nơi đủ 6 nhóm số liệu gốc, 4 kỳ và nguồn') as c:
        c.check([x['id'] for x in LANDS] == ['vnm', 'usa', 'chn', 'jpn', 'euu', 'gbr'], f"Danh sách: {[x['id'] for x in LANDS]}")
        for x in LANDS:
            for k in ('gdp', 'cpi', 'une', 'rate', 'debt'): c.check(len(x[k]) == 4 and all(isinstance(v, (int, float)) for v in x[k]), f"{x['id']}: thiếu số {k}")
            c.check(len(x['elec']) == 3 and -12 <= sum(x['use']) - 100 <= .6, f"{x['id']}: điện thiếu số hoặc tỷ trọng cộng ra {sum(x['use']):.1f}")
            for k in ('name', 'late', 'rateName'): c.check(len(x[k]) == 3 and all(x[k]), f"{x['id']}: thiếu ngôn ngữ ở {k}")
        bad = g.evaluate("typeof worldCountries==='undefined'?[]:worldCountries.flatMap(c=>[c.gdpSrc,c.cpiSrc,c.uneSrc,c.rateSrc,c.parts.src,c.sepSrc||'',c.now?c.now.src:''].join(' ').split(' ').filter(k=>k&&!worldSources[k]).map(k=>c.id+': '+k)).concat(worldTotals.flatMap(m=>m.src.split(' ')).filter(k=>!worldSources[k]))")
        c.check(not bad, f'Nguồn không tồn tại: {bad}')
    with Case('Vĩ mô', 'Các nhóm góp vào CPI cộng lại khớp với mức tăng chung') as c:
        c.check(LANDS, 'Chưa có dữ liệu')
        for x in LANDS:
            p = x['parts']; total = sum(i[1] for i in p['items']); head = x['cpi'][3] if p['at'] == '9m' else x.get('head', x['sep'])
            if p['by'] != 'rate': c.check(abs(total - head) <= .16, f"{x['id']}: cộng ra {total:.2f}, mức chung {head}")
    with Case('Vĩ mô', 'Các chỉ số chuyên sâu có đủ số, đơn vị và nguồn ở cả 6 nền kinh tế') as c:
        num = lambda v: isinstance(v, (int, float))
        for x in LANDS:
            i = x['id']
            c.check(len(x['gni']['v']) == 3 and all(num(x['gni'][k]) for k in ('gdp', 'pc', 'ppp')), f'{i}: thiếu GNI')
            for k in ('fdi', 'trade'): c.check(2 <= len(x[k]['v']) == len(x[k]['at']) and all(map(num, x[k]['v'])) and len(x[k]['unit']) == 3 and len(x[k]['text']) == 3, f'{i}: thiếu {k}')
            c.check(len(x['ip']['v']) == 4 and len(x['bud']['v']) == 4 and len(x['res']['tot']) == 3, f'{i}: thiếu sản xuất, ngân sách hoặc dự trữ')
            c.check(('fx' in x) == (i != 'usa'), f'{i}: tỷ giá với USD sai chỗ')
        bad = g.evaluate("typeof worldCountries==='undefined'?['x']:worldCountries.flatMap(c=>['gni','fdi','trade','ip','bud','res','fx','pmi','pop'].flatMap(k=>c[k]?(c[k].src||'thiếu').split(' ').filter(s=>!worldSources[s]).map(s=>c.id+' '+k+': '+s):k==='fx'?[]:[c.id+' '+k+': thiếu']))")
        c.check(not bad, f'Nguồn sai: {bad}')
    with Case('Vĩ mô', 'Tháp dân số cộng đủ 100%, dự trữ ngoại hối cộng đúng tổng, PMI đủ 24 tháng') as c:
        pop = g.evaluate("typeof worldPeople==='undefined'?{}:worldPeople"); pmi = g.evaluate("typeof worldPmi==='undefined'?{}:worldPmi")
        for x in LANDS:
            q = pop.get(x['id'].upper()); c.check(q and len(q['m']) == len(q['f']) == 17 and abs(sum(q['m']) + sum(q['f']) - 100) < .4, f"{x['id']}: tháp dân số không đủ 100%")
            if q: c.check(abs(sum(q['m'][:3]) + sum(q['f'][:3]) - x['pop']['young']) < .25 and abs(sum(q['m'][13:]) + sum(q['f'][13:]) - x['pop']['old']) < .25, f"{x['id']}: tỷ lệ trẻ, già không khớp tháp dân số")
            r = x.get('res'); c.check(r and abs(r['fx'] + r['imf'] + (r['gold'] or 0) + r.get('oth', 0) - r['now']) < .15, f"{x['id']}: dự trữ không cộng đúng")
            m = pmi.get(x['id'].upper(), []); c.check(len(m) == 24 and all(35 < v < 65 for v in m), f"{x['id']}: PMI {len(m)} tháng")
    with Case('Vĩ mô', 'Trang nền kinh tế hiện đủ các phần, mỗi phần có nguồn; Mỹ không có mục tỷ giá') as c:
        h = open_page('vi')
        for x in LANDS:
            go(h, 'macro/' + x['id']); want = ['gdp', 'gni', 'ppp', 'cpi', 'rate', 'ip', 'une', 'pmi', 'elec', 'trade', 'fdi', 'fx', 'res', 'bud', 'debt', 'pop']
            if x['id'] == 'usa': want.remove('fx')
            have = h.evaluate("[...document.querySelectorAll('.wLandBody [id^=w-]')].map(e=>e.id.slice(2))"); c.check(have == want, f"{x['id']}: {have}")
            none = h.evaluate("[...document.querySelectorAll('.wLandBody [id^=w-]')].filter(e=>!e.querySelector('.wRefs a')).map(e=>e.id)"); c.check(not none, f"{x['id']}: thiếu nguồn ở {none}")
            c.check(h.evaluate("[...document.querySelectorAll('.wIndex a')].every(a=>document.getElementById(a.dataset.wjump))") and h.locator('.wIndex a').count() == 6, f"{x['id']}: mục lục trong trang sai")
        old = h.evaluate("['Úc','Thái Lan','Brazil','Ai Cập','Indonesia'].filter(n=>JSON.stringify(worldCountries).includes(n))"); c.check(not old, f'Còn nước đã bỏ: {old}')
        h.context.close()
    with Case('Vĩ mô', 'Hiệu ứng chữ: tên hiện từng chữ, số cuộn rồi dừng đúng giá trị; tắt khi máy giảm chuyển động') as c:
        h = open_page('vi', motion='no-preference'); go(h, 'macro/vnm')
        c.check(h.evaluate("document.querySelectorAll('.wFrame h1 .wLetter').length") == 7, 'Tên nước không tách từng chữ')
        c.check(h.evaluate("document.querySelector('.wFrame h1').getAttribute('aria-label')").endswith('Việt Nam'), 'Trình đọc màn hình không đọc được tên')
        h.wait_for_timeout(2600); h.evaluate("document.querySelector('.wKey').scrollIntoView({behavior:'instant'})"); h.wait_for_timeout(250)
        c.check(h.locator('.wList .fxGlyph').count() > 0, 'Số không cuộn'); h.wait_for_timeout(2600); c.check(h.locator('.wList .fxGlyph').count() == 0, 'Số cuộn không dừng')
        c.check(h.inner_text('.wList a:first-child b').strip() == '9,01%', h.inner_text('.wList a:first-child b')); h.click('[data-wyear="2"]'); h.wait_for_timeout(120); c.check(h.locator('.wList .fxGlyph').count() > 0, 'Đổi năm mà số không cuộn')
        h.wait_for_timeout(2600); c.check(h.inner_text('.wList a:first-child b').strip() == '8,02%', h.inner_text('.wList a:first-child b')); h.context.close()
        h = open_page('vi'); go(h, 'macro/vnm'); c.check(h.locator('.fxGlyph').count() == 0 and h.evaluate("document.getAnimations().length") == 0, 'Vẫn chạy khi máy giảm chuyển động'); h.context.close()
    with Case('Vĩ mô', 'Trang mở đầu là Giới thiệu, thanh chính có Giới thiệu, Kinh tế vĩ mô, Kinh tế vi mô') as c:
        h = open_page('vi')
        c.check(h.evaluate("document.querySelector('#navigation').innerText.trim().split(/\\s*\\n\\s*|\\t+/).join('|')").replace(' |', '|') in ('Giới thiệu|Kinh tế vĩ mô|Kinh tế vi mô', 'Giới thiệu Kinh tế vĩ mô Kinh tế vi mô'), h.inner_text('#navigation'))
        c.check(h.title() == 'FinMap', h.title())
        c.check(h.evaluate("/Finance Club|picture_/.test(document.documentElement.outerHTML)") is False, 'Còn tên hoặc logo câu lạc bộ')
        go(h, 'macro/vnm'); h.click('header .clubBrand'); h.wait_for_timeout(200)
        c.check(h.evaluate('location.hash') == '#intro', 'Bấm logo không về trang Giới thiệu')
        go(h, 'macro'); c.check(h.title() == 'Kinh tế vĩ mô | FinMap', h.title()); go(h, 'macro/vnm'); c.check(h.title() == 'Việt Nam · Kinh tế vĩ mô | FinMap', h.title())
        c.check(h.locator('#banknav').is_hidden(), 'Thanh hai ngân hàng hiện ở phần vĩ mô'); go(h, 'home'); c.check(h.locator('#banknav').is_visible(), 'Mất thanh điều hướng của phần hai ngân hàng')
        h.context.close()
    with Case('Vĩ mô', 'Trang Liên minh Châu Âu và trang Anh tách riêng, không còn khu vực đồng Euro làm một nền kinh tế') as c:
        h = open_page('en'); go(h, 'macro'); t = h.inner_text('.wCards'); c.check('European Union' in t and 'United Kingdom' in t and 'Euro area' not in t, t)
        for i, rate in (('euu', '21'), ('gbr', 'Bank Rate')): go(h, 'macro/' + i); c.check(rate in h.inner_text('#w-rate'), f'{i}: mục lãi suất chưa nói rõ')
        go(h, 'macro/euu'); c.check('27' in h.inner_text('#w-pmi') and '21' in h.inner_text('#w-pmi'), 'Chưa nói PMI chỉ đo khu vực đồng euro'); h.context.close()
    with Case('Vĩ mô', 'Số ở biểu đồ, đường biểu diễn, dự trữ và dân số cũng cuộn rồi dừng đúng giá trị') as c:
        still = open_page('vi'); go(still, 'macro/vnm'); h = open_page('vi', motion='no-preference'); go(h, 'macro/vnm')
        for q in ('#w-gdp .wPlot b', '#w-elec .wLatest b', '#w-pmi .wRead b', '#w-res .wStackKey b', '#w-pop .wFacts dd'):
            h.evaluate("q=>document.querySelector(q).scrollIntoView({behavior:'instant',block:'center'})", q); h.wait_for_timeout(260)
            c.check(h.evaluate("q=>[...document.querySelectorAll(q)].some(e=>e.querySelector('.fxGlyph'))", q), f'{q}: số không cuộn'); h.wait_for_timeout(2700)
            a = [' '.join(v.split()) for v in h.locator(q).all_inner_texts()]; b = [' '.join(v.split()) for v in still.locator(q).all_inner_texts()]; c.check(a == b, f'{q}: {a} khác {b}')
        c.check(h.evaluate("[...document.querySelectorAll('.wPyr small,.wParts .wBars b')].every(e=>!e.querySelector('.fxGlyph'))"), 'Bảng dày số cũng cuộn'); go(h, 'macro'); h.evaluate("document.querySelector('.wWorld .wCols').scrollIntoView({behavior:'instant',block:'center'})"); h.wait_for_timeout(260)
        c.check(h.locator('.wWorld .fxGlyph').count() > 0, 'Số toàn cầu không cuộn'); h.context.close(); still.context.close()
    with Case('Vĩ mô', 'Dân số trong độ tuổi lao động khớp tháp dân số, có khung tuổi riêng của từng nền kinh tế và nguồn') as c:
        h = open_page('vi')
        for x in LANDS:
            p = x['pop']; w = p.get('work') or {}; n = w.get('own') or {}
            c.check(w and abs(w['n'] / p['total'] * 100 - (100 - p['young'] - p['old'])) < .3, f"{x['id']}: số người 15-64 tuổi không khớp tỷ lệ")
            c.check(n and len(n.get('age', [])) == 3 and len(n.get('text', [])) == 3 and (not n.get('pct') or abs(n['n'] / p['total'] * 100 - n['pct']) < 1.2), f"{x['id']}: thiếu hoặc sai khung tuổi riêng")
            go(h, 'macro/' + x['id']); t = h.locator('#w-pop .wAge'); t = t.inner_text() if t.count() else ''
            c.check(all(f"{v:.1f}".replace('.', ',') in t for v in (w.get('n', -1), n.get('n', -1))) and '15' in t, f"{x['id']}: trang chưa hiện dân số trong độ tuổi lao động")
        h.context.close()
    with Case('Vi mô', 'Ảnh Bất động sản: lớp trước chỉ là tòa tháp, không tạo vệt sáng dọc chân trời') as c:
        h = open_page('vi'); go(h, 'micro/property'); c.check(h.locator('.wFront').count() == 1, 'Mất lớp trước của ảnh Bất động sản')
        cut = FILE.parent / 'photos' / 'PRP-front.webp'
        side, tower = h.evaluate("""async u=>{const i=new Image;i.src=u;await i.decode();const k=document.createElement('canvas'),W=k.width=800,H=k.height=450,x=k.getContext('2d');x.drawImage(i,0,0,W,H);const d=x.getImageData(0,0,W,H).data;let s=0;for(let r=0;r<H*.74;r++)for(let q=0;q<W;q++)if(q<W*.46||q>W*.54)s=Math.max(s,d[(r*W+q)*4+3]);return [s/255,d[(135*W+398)*4+3]/255]}""", 'data:image/webp;base64,' + base64.b64encode(cut.read_bytes()).decode())
        c.check(side < .02, f'Lớp trước còn phủ phần thành phố ({side:.2f}), sẽ hiện vệt sáng'); c.check(tower > .9, f'Lớp trước mất tòa tháp ({tower:.2f})'); h.context.close()
    with Case('Vi mô', 'Có mục Kinh tế vi mô với 6 nhóm ngành và nhóm VN30, mỗi mũi tên mở đúng trang') as c:
        h = open_page('vi'); c.check([x['id'] for x in TRADES] == ['bank', 'property', 'retail', 'making', 'farm', 'telecom', 'vn30'], str([x['id'] for x in TRADES]))
        h.click('#navigation a[href="#micro"]'); h.wait_for_timeout(200); c.check(h.title() == 'Kinh tế vi mô | FinMap' and h.locator('.wCard').count() == len(TRADES) == 7, f"{h.title()}: {h.locator('.wCard').count()} thẻ")
        for i, x in enumerate(TRADES):
            go(h, 'micro'); h.locator('.wArrow').nth(i).click(); h.wait_for_timeout(150); c.check(h.evaluate('location.hash') == '#micro/' + x['id'] and x['name'][1].lower() in h.get_attribute('#main h1', 'aria-label').lower(), f"{x['id']}: mở nhầm {h.evaluate('location.hash')}")
            c.check(h.title() == x['name'][1] + ' · Kinh tế vi mô | FinMap', h.title())
        go(h, 'micro/bank'); h.click('#main a[href="#home"]'); h.wait_for_timeout(200); c.check(h.locator('#banknav').is_visible() and h.evaluate("document.querySelector('#navigation a[aria-current]')?.hash") == '#micro', 'Ngành ngân hàng không dẫn tới phần so sánh hai ngân hàng')
        go(h, 'micro/khong-co'); c.check(h.locator('.wCard').count() == 7, 'Địa chỉ ngành sai không quay về danh sách'); h.context.close()
    with Case('Vi mô', 'Trang Ngân hàng tách 7 ngân hàng, mũi tên mở đúng trang, nút trước và sau đi vòng trong nhóm ngân hàng') as c:
        h = open_page('vi'); c.check([b['id'] for b in BANKS] == ['acb', 'ctg', 'vcb', 'bid', 'eib', 'vpb', 'tcb'], str(BANKS))
        c.check(h.evaluate("new Set(worldBanks.map(b=>b.photo)).size===6&&!worldThumbs.VPB&&!worldThumbs.TCB&&worldBanks.every(b=>worldThumbs[b.photo]&&worldShots.some(s=>s[0]===b.photo))"), 'ngan hang thieu anh rieng hoac thieu nguon anh')
        for i, b in enumerate(BANKS):
            go(h, 'micro/bank'); h.locator('.wArrow').nth(i).click(); h.wait_for_timeout(150); c.check(h.evaluate('location.hash') == '#micro/' + b['id'] and h.title().startswith(b['name'][1] + ' · '), f"{b['id']}: mở nhầm {h.evaluate('location.hash')}")
            near = h.evaluate("[...document.querySelectorAll('.wNext a')].map(a=>a.hash)"); c.check(near == ['#micro/' + BANKS[(i + k) % len(BANKS)]['id'] for k in (-1, 1)], f"{b['id']}: {near}")
            c.check(h.get_attribute('.wUp', 'href') == '#micro/bank' and h.locator('.wSoon a[href="#home"]').count() == (b['id'] in ('vpb', 'tcb')), f"{b['id']}: sai nút quay lại hoặc nút so sánh")
        h.context.close()
    with Case('Vi mô', 'Trang VN30 có đủ 30 mã, không trùng, có tên công ty, ngày hiệu lực và nguồn, ở ba thứ tiếng') as c:
        for lang, day in (('vi', 'ngày 3 tháng 8 năm 2026'), ('en', '3 August 2026'), ('ko', '2026년 8월 3일')):
            h = open_page(lang); go(h, 'micro/vn30'); t = h.inner_text('#main'); codes = h.locator('.wBasket b').all_inner_texts(); names = h.locator('.wBasket span').all_inner_texts()
            c.check(len(codes) == len(set(codes)) == len(names) == 30 and codes == sorted(codes) and all(re.fullmatch('[A-Z]{3}', x) for x in codes), f'{lang}: {codes}')
            c.check({'MCH', 'TCX', 'TCB', 'VPB'} <= set(codes) and not {'PLX', 'TPB'} & set(codes), f'{lang}: sai kỳ danh mục'); c.check(all(len(x) > 2 for x in names), f'{lang}: thiếu tên công ty')
            c.check(day in t, f'{lang}: thiếu ngày hiệu lực'); c.check(h.locator('#main .wRefs a').count() >= 2, f'{lang}: thiếu nguồn'); h.context.close()
    with Case('Vĩ mô', 'Cuộn xuống thì trang đứng yên tại chỗ, không tự trượt lên, kể cả khi số đang cuộn') as c:
        h = open_page('vi', 1366, 800, motion='no-preference')
        for r in ('macro', 'macro/vnm', 'micro', 'micro/vn30', 'intro'):
            go(h, r, 300); h.mouse.move(700, 420)
            c.check(h.evaluate("['html','body','#main'].every(q=>getComputedStyle(document.querySelector(q)).overflowAnchor==='none')"), f'{r}: trình duyệt còn được tự chỉnh vị trí cuộn')
            top = h.evaluate('document.documentElement.scrollHeight-innerHeight')
            for step in (350, 350, 500):
                h.mouse.wheel(0, step); h.wait_for_timeout(450); a = h.evaluate('scrollY'); h.wait_for_timeout(900); b = h.evaluate('scrollY'); c.check(abs(a - b) < 2 and (a > 60 or top < 80), f'{r}: vị trí cuộn tự đổi từ {a:.0f} thành {b:.0f}')
        h.context.close()
    with Case('Vi mô', 'Tên nền kinh tế và tên ngành nằm gọn trong khung, không đè nút, ở điện thoại và máy tính, ba thứ tiếng') as c:
        for lang in ('vi', 'en', 'ko'):
            for w, t in ((390, 844), (1366, 800)):
                h = open_page(lang, w, t)
                for r in [f"macro/{x['id']}" for x in LANDS] + [f"micro/{x['id']}" for x in TRADES + BANKS]:
                    go(h, r); bad = h.evaluate("(()=>{const f=document.querySelector('.wFrame').getBoundingClientRect(),up=document.querySelector('.wUp').getBoundingClientRect(),small=document.querySelector('.wFrame h1 small'),n=document.createRange();n.selectNodeContents(small);const q=n.getBoundingClientRect(),letters=[...document.querySelectorAll('.wFrame .wLetter')].map(e=>e.getBoundingClientRect());return [letters.some(b=>b.left<f.left||b.right>f.right)?'tràn khung':'',[q,...letters].some(b=>b.left<up.right&&b.right>up.left&&b.top<up.bottom-2&&b.bottom>up.top)?'đè nút':''].join('')})()")
                    c.check(not bad, f'{r} {lang} {w}px: {bad}')
                h.context.close()
    with Case('Vi mô', 'Thẻ ảnh có bóng, nổi lên khi rê chuột, góc khuyết là vùng trong suốt thật') as c:
        h = open_page('vi')
        for r in ('macro', 'micro'):
            go(h, r); q = h.locator('.wCard').nth(1); q.scroll_into_view_if_needed()
            c.check('drop-shadow' in h.evaluate("getComputedStyle(document.querySelectorAll('.wCard')[1].querySelector('.wLift')).filter"), f'{r}: thẻ không có bóng')
            c.check(h.evaluate("(()=>{const s=getComputedStyle(document.querySelectorAll('.wCard')[1].querySelector('.wFace'));return (s.maskImage||s.webkitMaskImage||'none')!=='none'||s.clipPath!=='none'})()"), f'{r}: góc khuyết chỉ được tô màu nền')
            y0 = h.evaluate("document.querySelectorAll('.wCard')[1].querySelector('.wLift').getBoundingClientRect().top"); q.hover(); h.wait_for_timeout(500); y1 = h.evaluate("document.querySelectorAll('.wCard')[1].querySelector('.wLift').getBoundingClientRect().top"); c.check(y1 < y0 - 4, f'{r}: thẻ không nổi lên ({y0:.0f} đến {y1:.0f})'); h.mouse.move(2, 2)
        h.context.close()
    with Case('Vĩ mô', 'Hiệu ứng mở đầu chạy một lần, tự hết, bấm để bỏ qua, tắt khi máy giảm chuyển động') as c:
        h = open_page('vi', motion='no-preference', opening=True); c.check(h.locator('#opening').count() == 1, 'Không thấy hiệu ứng'); h.wait_for_timeout(6200)
        c.check(h.locator('#opening').count() == 0, 'Hiệu ứng không tự hết'); go(h, 'macro'); go(h, 'intro'); c.check(h.locator('#opening').count() == 0, 'Hiệu ứng chạy lại'); h.context.close()
        h = open_page('vi', motion='no-preference', opening=True); h.wait_for_selector('#opening', state='detached', timeout=6000); go(h, 'macro'); h.click('header .clubBrand'); c.check(h.locator('#opening').count() == 1 and h.locator('.wIntro').count() == 1, 'Bấm logo không về trang giới thiệu kèm hiệu ứng'); h.context.close()
        h = open_page('vi', motion='no-preference', opening=True); h.mouse.click(600, 400); h.wait_for_timeout(150); c.check(h.locator('#opening').count() == 0, 'Bấm mà không bỏ qua')
        h.wait_for_timeout(2600); c.check(h.evaluate("[...document.querySelectorAll('.wIntroIn>*,header a')].every(e=>+getComputedStyle(e).opacity>.98)"), 'Bỏ qua xong mà chữ còn ẩn'); h.context.close()
        h = open_page('vi'); c.check(h.locator('#opening').count() == 0, 'Vẫn chạy khi máy giảm chuyển động'); h.context.close()
    with Case('Vĩ mô', 'Mở đầu: chấm sáng thành logo, chữ FinMap hiện từng chữ, rồi chữ và nút của trang Giới thiệu hiện lần lượt') as c:
        for w, t in ((1366, 800), (390, 844)):
            h = open_page('vi', w, t, motion='no-preference', opening=True); q = "i=>{const b=document.querySelector(i).getBoundingClientRect();return [b.left,b.right,b.width]}"
            c.check(h.locator('#opening .oRing').count() == 1 and h.locator('#opening .clubLogo svg').count() == 1, 'Thiếu vòng sáng hoặc logo'); c.check(''.join(h.locator('#opening .oWord i').all_inner_texts()) == 'FinMap', 'Chữ không tách thành F, i, n, M, a, p')
            if h.locator('#opening .oLogo').count():
                at = "t=>document.getAnimations().filter(a=>a.effect.target.closest('#opening')).forEach(a=>{a.pause();a.currentTime=t})"  # dừng đúng thời điểm, không phụ thuộc máy nhanh hay chậm
                h.evaluate(at, 1000); x0 = h.evaluate(q, '#opening .oLogo'); c.check(abs((x0[0] + x0[1]) / 2 - w / 2) < 3, f'{w}: logo không bắt đầu ở giữa'); h.evaluate(at, 2600); x1 = h.evaluate(q, '#opening .oLogo'); word = h.evaluate(q, '#opening .oWord'); c.check(x1[0] < x0[0] - 20, f'{w}: logo không dời sang trái'); c.check(word[0] >= x1[1] - 2 and word[1] <= w + 1 and x1[0] >= 0, f'{w}: logo và chữ tràn hoặc đè nhau {x1} {word}')
            h.evaluate("document.getAnimations().filter(a=>a.effect.target.closest('#opening')).forEach(a=>a.play())"); h.wait_for_selector('#opening', state='detached', timeout=5000); c.check(h.locator('.wIntro .wBeam').count() == 1, 'Thiếu luồng sáng'); h.wait_for_timeout(2600)
            c.check(h.evaluate("[...document.querySelectorAll('.wIntroIn>*,header a')].every(e=>+getComputedStyle(e).opacity>.98)"), f'{w}: còn chữ bị ẩn'); c.check(h.inner_text('.wIntro .wLead') == 'Đọc hiểu nền kinh tế và doanh nghiệp qua số liệu đã công bố.', h.inner_text('.wIntro .wLead')); h.context.close()
    with Case('Vĩ mô', 'Bấm mũi tên mở đúng nước, đổi năm, quay lại, sang nước kế tiếp') as c:
        h = open_page('vi'); go(h, 'macro')
        c.check(h.locator('.wCard').count() == 6, f"Có {h.locator('.wCard').count()} thẻ nước")
        for i, x in enumerate(LANDS):
            go(h, 'macro'); h.locator('.wArrow').nth(i).click(); h.wait_for_timeout(120)
            c.check(h.evaluate('location.hash') == '#macro/' + x['id'] and x['name'][1].lower() in ' '.join(h.inner_text('#main h1').split()).lower(), f"{x['id']}: mở nhầm {h.evaluate('location.hash')}")
            c.check(h.evaluate('scrollY') < 5, f"{x['id']}: không bắt đầu từ đầu trang")
        go(h, 'macro/vnm'); a = h.inner_text('.wList'); h.click('[data-wyear="0"]'); b = h.inner_text('.wList'); c.check(a != b and '2023' in b, 'Đổi năm mà số không đổi')
        h.click('.wNext a:last-child'); h.wait_for_timeout(150); c.check(h.evaluate('location.hash') == '#macro/' + LANDS[1]['id'], 'Nước kế tiếp sai')
        h.locator('.wChips a').nth(1).click(); h.wait_for_timeout(200); c.check(h.evaluate("location.hash==='#macro/'+worldCountries[1].id.toLowerCase()&&document.querySelector('#w-cpi').getBoundingClientRect().top<260"), 'Ô số liệu không đưa tới phần giải thích')
        h.context.close()
    with Case('Vĩ mô', 'Ảnh lớn tải được; thiếu ảnh lớn thì vẫn còn ảnh nhỏ trong trang') as c:
        h = open_page('vi'); go(h, 'macro/vnm', 900)
        c.check(h.evaluate("(document.querySelector('.wFrame .wPhoto img')?.naturalWidth||0)>=1280"), 'Ảnh lớn không tải được'); h.context.close()
        ctx = browser.new_context(viewport={'width': 1366, 'height': 900}, reduced_motion='reduce'); h = ctx.new_page(); h.route('**/photos/**', lambda r: r.abort()); errs = []; h.on('pageerror', lambda e: errs.append(str(e)))
        h.goto(FILE.as_uri() + '#macro/vnm'); h.wait_for_timeout(500)
        c.check(h.evaluate("(()=>{const p=document.querySelector('.wFrame .wPhoto');return !!p&&!p.querySelector('img')&&!document.querySelector('.wFront')&&getComputedStyle(p).backgroundImage.startsWith('url(\"data:image')})()"), 'Không giữ được ảnh nhỏ'); c.check(not errs, str(errs)); ctx.close()
    with Case('Vĩ mô', 'Công cụ thử ở trang Giới thiệu tính đúng lợi nhuận trước thuế') as c:
        h = open_page('vi'); go(h, 'intro'); L = D['ledger'][3]['h']
        c.check(vn(h.inner_text('#wPbt').split()[0]) == round(L['pbt'][0] / 1000), h.inner_text('#wPbt'))
        for v in (10000, 35000):
            h.evaluate("v=>{const e=document.querySelector('#wProv');e.value=v;e.dispatchEvent(new Event('input',{bubbles:true}))}", v)
            c.check(vn(h.inner_text('#wPbt').split()[0]) == round(L['ppop'][0] / 1000 - v), f"{v}: {h.inner_text('#wPbt')}")
        h.context.close()

    # ---------- Số liệu ----------
    with Case('Số liệu', 'Bảng cân đối: tài sản = nợ phải trả + vốn chủ') as c:
        for y, L in enumerate(D['ledger']):
            for i, b in enumerate(('VPB', 'TCB')):
                h = L['h']
                if 'liab' in h: c.check(abs(h['assets'][i] - h['liab'][i] - h['equity'][i]) <= 2, f'{b}, kỳ {y + 1}: lệch {h["assets"][i] - h["liab"][i] - h["equity"][i]:,.0f} triệu đồng')
    with Case('Số liệu', 'Năm nhóm nợ cộng lại đúng tổng, nợ xấu = nhóm 3 đến 5') as c:
        for y, L in enumerate(D['ledger']):
            h = L['h']
            for i, b in enumerate(('VPB', 'TCB')):
                if h.get('classified') and h['classified'][i]: c.check(abs(sum(h[f'g{k}'][i] for k in range(1, 6)) - h['classified'][i]) <= 5, f'{b}, kỳ {y + 1}: tổng nhóm nợ không khớp')
                if h.get('npl'): c.check(abs(sum(h[f'g{k}'][i] for k in (3, 4, 5)) - h['npl'][i]) <= 5, f'{b}, kỳ {y + 1}: nợ xấu không khớp')
    with Case('Số liệu', 'Lợi nhuận đi đúng từng bước từ thu nhập đến sau thuế') as c:
        for y, L in enumerate(D['ledger']):
            h = L['h']
            for i, b in enumerate(('VPB', 'TCB')):
                if all(k in h for k in ('toi', 'opex', 'prov', 'pbt', 'tax', 'pat')):
                    c.check(abs(h['toi'][i] - h['opex'][i] - h['prov'][i] - h['pbt'][i]) <= 5, f'{b}, kỳ {y + 1}: lợi nhuận trước thuế không khớp')
                    c.check(abs(h['pbt'][i] - h['tax'][i] - h['pat'][i]) <= 5, f'{b}, kỳ {y + 1}: lợi nhuận sau thuế không khớp')
    with Case('Số liệu', 'Tám mục đích vay cộng lại đúng tổng dư nợ') as c:
        for y, L in enumerate(D['ledger']):
            h = L['h']; keys = [k for k in h if k.startswith('p_')]
            for i, b in enumerate(('VPB', 'TCB')):
                if keys and h.get('purposeTotal'): c.check(abs(sum(h[k][i] or 0 for k in keys) - h['purposeTotal'][i]) <= 10, f'{b}, kỳ {y + 1}: tổng mục đích vay không khớp')
    with Case('Số liệu', 'Vốn hóa, P/B, P/E khớp với bảng giá') as c:
        B = D['board']
        for i, b in enumerate(('VPB', 'TCB')):
            c.check(abs(B['price'][i] * B['shares'][i] / 1000 - B['cap'][i]) < 1, f'{b}: vốn hóa khác giá × số cổ phiếu')
            for key, base in (('pb', 'equity'), ('pe', 'profit')):
                for m, read in zip(cards, (en, vn, en)): c.check(abs(read(m[key]['values'][i]) - B['cap'][i] / B[base][i]) < .006, f"{b} {key.upper()}: thẻ ghi {m[key]['values'][i]}, bảng giá tính ra {B['cap'][i] / B[base][i]:.2f}")
        d = datetime.datetime.strptime(B['date'], '%d/%m/%Y').date()
        c.check(d <= datetime.date.today() + datetime.timedelta(days=1), f"Ngày giá {B['date']} nằm trong tương lai")
        c.check(d.weekday() < 5, f"Ngày giá {B['date']} là cuối tuần, không có phiên giao dịch")
        for m in cards: c.check(all(re.search(r'\d{1,2}/\d{1,2}/\d{4}|\d{1,2} \w{3} \d{4}|\d{4}년 \d{1,2}월 \d{1,2}일', m[k]['period']) for k in ('pb', 'pe')), 'Thẻ P/B hoặc P/E thiếu ngày')
    with Case('Số liệu', 'Bản tiếng Anh, tiếng Việt và tiếng Hàn ghi cùng con số') as c:
        c.check(len(cards) == 3 and list(cards[0]) and set(cards[0]) == set(cards[1]) == set(cards[2]), 'Ba ngôn ngữ có số thẻ khác nhau')
        for k in cards[0]: c.check(cards[0][k]['values'] == cards[-1].get(k, {}).get('values'), f'{k}: tiếng Hàn ghi khác tiếng Anh')
        for k in cards[0]:
            for a, b in zip(cards[0][k]['values'], cards[1].get(k, {}).get('values', [])):
                try: same = a is None and b is None or abs(en(a) - vn(b)) < 1e-9
                except (ValueError, AttributeError): same = re.sub(r'\D', '', str(a)) == re.sub(r'\D', '', str(b))
                c.check(same, f'{k}: tiếng Anh {a}, tiếng Việt {b}')

    with Case('Số liệu', 'Biểu đồ tỷ lệ an toàn vốn có mức toàn hệ thống, kỳ chưa công bố ghi rõ') as c:
        for lang, word, want in (('vi', 'Toàn hệ thống', ['11,74%', '12,33%', '12,06%', '—']), ('en', 'System', ['11.74%', '12.33%', '12.06%', '—']), ('ko', '은행권', ['11.74%', '12.33%', '12.06%', '—'])):
            w = open_page(lang); go(w, 'years'); w.locator('[data-trend="car"]').first.click(); w.wait_for_timeout(400); box = w.locator('.yTrend')
            c.check(word in box.locator('.yKey').inner_text(), f'{lang}: chú giải thiếu mức toàn hệ thống')
            got = [x.strip() for x in box.locator('td.sysInk').all_inner_texts()]; c.check(got == want, f'{lang}: cột toàn hệ thống ghi {got}')
            c.check(box.locator('.trendSvg line[stroke-dasharray="6 3"]').count() == 3, f'{lang}: biểu đồ phải có 3 vạch toàn hệ thống')
            c.check(box.locator('a[href*="data.imf.org"]').count() >= 3, f'{lang}: thiếu liên kết nguồn IMF')
            for r in ('map', 'metrics', 'metrics/car'): go(w, r, 300); c.check(not re.search(r'NaN|undefined|null', w.evaluate("document.body.innerText")), f'{lang}: {r} hiện chữ lỗi')
            c.check(not w.errors, '; '.join(w.errors[:3])); w.context.close()

    with Case('Số liệu', 'Mỗi chỉ số trong 32 chỉ số có mức toàn hệ thống, hoặc ghi rõ vì sao không có') as c:
        SYSTEM = dict(car=(11.74, 12.33, 12.06), tier=(10.39, 10.91, 10.59), npl=(5.41, 4.85, 4.21), cover=(66.84, 68.62, 66.77), property=(8.00, 9.17, 11.45), cir=(52.71, 45.05, 42.58), roa=(-1.37, 1.07, 1.16), roe=(-20.10, 18.43, 19.95), assets=(12.13, 14.71, 22.00), lev=(17.94, 17.15, 17.67), rwa=(0, 10.82, 31.35), capital=(0, 16.40, 34.98))
        for lang, why in (('vi', 'toàn hệ thống'), ('en', 'system level'), ('ko', '은행권')):
            w = open_page(lang); go(w, 'years'); keys = w.evaluate("[...document.querySelectorAll('#yrMetric option')].map(o=>o.value)"); c.check(len(keys) == 32, f'{lang}: có {len(keys)} chỉ số')
            for k in keys:
                w.select_option('#yrMetric', k); w.wait_for_timeout(60); box = w.locator('.yTrend'); got = [x.strip() for x in box.locator('td.sysInk').all_inner_texts()]
                cut = w.evaluate("(()=>{const L=[...document.querySelectorAll('.trendSvg line')].filter(e=>e.getAttribute('stroke-dasharray')==='6 3').map(e=>e.getBoundingClientRect());return [...document.querySelectorAll('.trendSvg .yColumnValue')].filter(t=>{const r=t.getBoundingClientRect(),m=r.height*.2;return L.some(l=>l.right>r.left&&l.left<r.right&&l.y>r.top+m&&l.y<r.bottom-m)}).map(t=>t.textContent)})()")
                c.check(not cut, f'{lang} {k}: vạch toàn hệ thống gạch qua số {cut}')
                if k in SYSTEM:
                    num = [float(re.sub(r'[^\d,.-]', '', x.replace('−', '-')).replace(',', '.')) for x in got[:3]]
                    c.check(num == list(SYSTEM[k]) and got[3] == '—', f'{lang} {k}: cột toàn hệ thống ghi {got}'); c.check(box.locator('.trendSvg line[stroke-dasharray="6 3"]').count() == 3, f'{lang} {k}: thiếu vạch toàn hệ thống trên biểu đồ')
                    c.check(box.locator('td.sysInk a[href*="data.imf.org"]').count() >= 3, f'{lang} {k}: thiếu nguồn')
                    c.check(re.search(r'31/12/2025|31 December 2025|2025년 12월 31일', box.locator('.marketFoot').inner_text() or ''), f'{lang} {k}: ghi chú thiếu ngày số liệu')
                elif k in ('credit', 'deposits'): c.check(len(got) == 4 and '—' not in got, f'{lang} {k}: {got}')
                else: c.check(not got and why in box.locator('.noSystem').inner_text() if box.locator('.noSystem').count() else False, f'{lang} {k}: không giải thích vì sao thiếu mức toàn hệ thống')
            go(w, 'metrics', 300); c.check(not re.search(r'NaN|undefined|null', w.evaluate("document.body.innerText")), f'{lang}: bảng số liệu hiện chữ lỗi'); c.check(not w.errors, '; '.join(w.errors[:3])); w.context.close()

    with Case('Số liệu', 'Mức toàn hệ thống có phép tính từng năm và nguồn, tính lại ra đúng số') as c:
        for lang in ('vi', 'en', 'ko'):
            w = open_page(lang); go(w, 'years'); keys = w.evaluate("[...document.querySelectorAll('#yrMetric option')].map(o=>o.value)"); seen = 0
            read = lambda x: float(x.replace('−', '-').replace('.', '').replace(',', '.') if lang == 'vi' else x.replace('−', '-').replace(',', ''))
            for k in keys:
                w.select_option('#yrMetric', k); w.wait_for_timeout(50); box = w.locator('.yTrend'); col = [x.strip() for x in box.locator('td.sysInk').all_inner_texts()]
                if not col: c.check(box.locator('.sysCalc').count() == 0, f'{lang} {k}: có phần cách tính dù không có mức toàn hệ thống'); continue
                seen += 1; d = box.locator('.sysCalc')
                if d.count() != 1: c.check(False, f'{lang} {k}: thiếu phần cách tính và nguồn'); continue
                d.locator('summary').click(); rows = d.locator('tbody tr'); c.check(rows.count() == (4 if k in ('credit', 'deposits') else 3), f'{lang} {k}: có {rows.count()} dòng năm')
                for i in range(rows.count()):
                    out = rows.nth(i).locator('.sysOut').inner_text().strip(); c.check(out == col[i], f'{lang} {k} dòng {i + 1}: phép tính ra {out}, biểu đồ ghi {col[i]}')
                    if k in ('credit', 'deposits'): c.check(rows.nth(i).locator('a[href^="http"]').count() == 1, f'{lang} {k} dòng {i + 1}: thiếu nguồn'); continue
                    e = rows.nth(i).locator('.sysStep'); a, b = float(e.get_attribute('data-a')), float(e.get_attribute('data-b')); want = {'lev': a / b, 'assets': (a / b - 1) * 100, 'rwa': (a / b - 1) * 100, 'capital': (a / b - 1) * 100}.get(k, a / b * 100)
                    shown = [read(x) for x in re.findall(r'-?\d[\d.,]*', e.inner_text())[:2]]; c.check(shown == [a, b], f'{lang} {k} dòng {i + 1}: hiện {shown}, dùng {[a, b]}')
                    c.check(abs(read(re.sub(r'[^\d.,−-]', '', out)) - want) < .0051, f'{lang} {k} dòng {i + 1}: tính lại ra {want:.3f}, ghi {out}')
                if k not in ('credit', 'deposits'): c.check(d.locator('a[href*="data.imf.org"]').count() >= 1 and re.search(r'[A-Z0-9]+_(PT|XDC)', d.inner_text()), f'{lang} {k}: thiếu liên kết hoặc mã chuỗi IMF')
            c.check(seen == 14, f'{lang}: có {seen} chỉ số có mức toàn hệ thống'); go(w, 'metrics/npl', 500); c.check(w.locator('dialog[open] .sysCalc').count() == 1, f'{lang}: bảng chi tiết chỉ số thiếu phép tính'); c.check(not w.errors, '; '.join(w.errors[:3])); w.context.close()

    # ---------- Tin tức ----------
    with Case('Tin tức', f'{len(ids)} tin có đủ ngày, ảnh, nội dung và nguồn') as c:
        c.check(len(set(ids)) == len(ids), 'Có hai tin trùng mã'); imgs = [n['img'] for n in D['en']]
        c.check(all(len(set(imgs[i:i + 6])) == len(imgs[i:i + 6]) for i in range(len(imgs))), 'Hai tin gần nhau dùng chung một ảnh')
        c.check([n['date'] for n in D['en']] == sorted((n['date'] for n in D['en']), reverse=True), 'Tin chưa xếp từ mới đến cũ')
        for e, v, h in zip(D['en'], D['vi'], D['ko']):
            c.check(e['img'] in D['photos'], f"{e['id']}: thiếu ảnh"); c.check(datetime.date.fromisoformat(e['date']) <= datetime.date.today() + datetime.timedelta(days=1), f"{e['id']}: ngày trong tương lai")
            for n, l in ((e, 'tiếng Anh'), (v, 'tiếng Việt'), (h, 'tiếng Hàn')): c.check(n['title'] and n['lead'] and n['body'], f"{n['id']}: thiếu nội dung {l}")
            c.check(e['title'] != v['title'], f"{e['id']}: tiêu đề chưa dịch"); c.check(re.search('[가-힣]', h['title'] or ''), f"{e['id']}: chưa có tiếng Hàn")
            keys = [k for part in e['body'] for k in (part[2] if len(part) > 2 and part[2] else [])]
            c.check(keys, f"{e['id']}: không có nguồn")
    with Case('Tin tức', 'Trang tin gọn, bộ lọc năm khớp với các tin đang có') as c:
        years = sorted({n['date'][:4] for n in D['en']}, reverse=True)
        for lang in ('vi', 'en', 'ko'):
            w = open_page(lang); go(w, 'news', 250)
            c.check(w.locator('#main .heading p').count() == 0, f'{lang}: vẫn còn dòng giới thiệu dưới tiêu đề')
            c.check([x for x in w.eval_on_selector_all('[data-news=year]', 'a=>a.map(x=>x.dataset.v)') if x] == years, f'{lang}: nút năm không khớp {years}'); w.context.close()
    MARK = '<!-- news:next -->'
    with Case('Tin tức', 'Tin thêm hằng ngày hiện đủ ba thứ tiếng, có nguồn được duyệt') as c:
        c.check(SRC.count(MARK) == 1, f'Có {SRC.count(MARK)} chỗ nhận tin mới, cần đúng 1'); c.check(set(D['hosts']) <= ALLOWED, f"Nguồn tin chưa duyệt: {set(D['hosts']) - ALLOWED}")
        blocks = [json.loads(html_lib.unescape(x)) for x in re.findall(r'<template class="newsDay">(.*?)</template>', SRC, re.S)]; c.check(blocks, 'Chưa có tin nào thêm theo cách tự động')
        for b in blocks: c.check(b['id'] in ids, f"{b['id']}: có trong trang nhưng không hiện")
        c.check(set(D['spare']) <= set(D['photos']), 'Kho ảnh dự phòng thiếu ảnh')
    with Case('Tin tức', 'Tin tự động viết sai thì bị bỏ qua, trang vẫn chạy, không chèn được mã') as c:
        tri = lambda x: {'en': x + ' en', 'vi': x + ' vi', 'ko': x + ' 한국어'}
        ok = {'id': 'thu-tin-dung', 'date': '2026-12-20', 'bank': 'b', 'scope': 'i', 'img': 'imf', 'title': tri('Tin <img src=x onerror="window.hacked=1"> & thử'), 'lead': tri('Tóm tắt'), 'change': [[tri('Mức'), '1%', '2%']], 'body': [[tri('Phần'), [tri('Câu')], ['a']]], 'links': {'a': ['IMF', 'https://www.imf.org/en/News']}}
        bad = {'ngày tương lai': {'date': '2199-01-01'}, 'ngày sai': {'date': '2026-13-40'}, 'ảnh không có': {'img': 'khong-co'}, 'thiếu tiếng Hàn': {'title': {'en': 'a', 'vi': 'b'}}, 'nguồn lạ': {'links': {'a': ['Ads', 'https://ads.example/x']}}, 'link chạy mã': {'links': {'a': ['x', 'javascript:alert(1)']}}, 'không nguồn': {'body': [[tri('Phần'), [tri('Câu')], []]]}, 'phạm vi sai': {'scope': 'z'}, 'trùng mã': {'id': ids[-1]}}
        rows = ['{hỏng', json.dumps(ok, ensure_ascii=False)] + [json.dumps({**ok, 'id': f'thu-sai-{i}', **v}, ensure_ascii=False) for i, v in enumerate(bad.values())]
        with tempfile.TemporaryDirectory() as tmp:
            f = pathlib.Path(tmp) / 'thu.html'; f.write_text(SRC.replace(MARK, ''.join(f'<template class="newsDay">{html_lib.escape(x)}</template>\n' for x in rows) + MARK), encoding='utf8')
            for lang in ('en', 'vi', 'ko'):
                ctx = browser.new_context(); w = ctx.new_page(); errs = []; w.on('pageerror', lambda e: errs.append(str(e))); w.goto(f.as_uri()); w.wait_for_timeout(300); choose(w, lang)
                got = w.evaluate("allNews((e,v)=>e).map(n=>n.id)"); c.check('thu-tin-dung' in got, f'{lang}: tin viết đúng không hiện')
                for i, k in enumerate(bad): c.check(f'thu-sai-{i}' not in got, f'{lang}: vẫn nhận tin có {k}')
                c.check(len(got) == len(ids) + 1, f'{lang}: có {len(got)} tin, cần {len(ids) + 1}'); w.evaluate("location.hash='news/thu-tin-dung'"); w.wait_for_timeout(300)
                t = w.inner_text('#main h1'); c.check('<img src=x' in t and t.endswith({'en': ' en', 'vi': ' vi', 'ko': '한국어'}[lang]), f'{lang}: tiêu đề hiện sai "{t}"')
                c.check(not w.evaluate('window.hacked||0'), f'{lang}: mã trong tin đã chạy'); c.check(w.locator('#main a[href="https://www.imf.org/en/News"]').count() >= 1, f'{lang}: thiếu link nguồn'); c.check(not errs, f"{lang}: {'; '.join(errs[:2])}"); ctx.close()
    with Case('Tin tức', 'Mọi ảnh đều mở được') as c:
        broken = g.evaluate("(async()=>{const b=[];for(const [k,v] of Object.entries(newsPhotos)){const i=new Image();i.src=v[0];try{await i.decode()}catch{b.push(k)}}return b})()")
        c.check(not broken, 'Ảnh hỏng: ' + ', '.join(broken))

    # ---------- Hiển thị ----------
    for lang, label in (('vi', 'tiếng Việt'), ('en', 'tiếng Anh'), ('ko', 'tiếng Hàn')):
        g = open_page(lang)
        with Case('Hiển thị', f'Mọi trang và mọi kỳ số liệu, {label}') as c:
            for r in routes:
                go(g, r); n = g.locator('#main [data-period]').count()
                c.check(len(g.inner_text('#main')) > (20 if r.startswith('micro') else 150) and (not r.startswith('micro') or g.locator('#main h1').count() == 1 and g.locator('#main .wPhoto').count() > 1), f'{r}: trang gần như trống')
                for y in range(4 if n else 1):
                    if n: g.evaluate("y=>document.querySelector(`#main [data-period=\"${y}\"]`)?.click()", y); g.wait_for_timeout(35)
                    text_ok(c, g, f'{r}, kỳ {y + 1}')
        with Case('Hiển thị', f'{len(cards[0])} bảng chi tiết chỉ số, {label}') as c:
            for k in cards[0]:
                go(g, 'metrics/' + k, 45); text_ok(c, g, 'metrics/' + k); c.check(g.locator('dialog[open]').count() == 1, f'{k}: bảng chi tiết không mở')
        with Case('Hiển thị', f'{len(ids)} bài tin, {label}') as c:
            for i in ids: go(g, 'news/' + i, 60); text_ok(c, g, i); c.check(g.locator('.nZoom img').count() == 1, f'{i}: thiếu ảnh lớn')
        with Case('Hiển thị', f'Không có lỗi script, không tải gì từ web khác, {label}') as c:
            c.check(not g.errors, 'Lỗi script: ' + '; '.join(dict.fromkeys(g.errors))); c.check(not g.outside, 'Tải từ ngoài: ' + ', '.join(sorted(set(g.outside))[:3]))
        g.context.close()
    for w in WIDTHS:
        g = open_page('vi', w)
        with Case('Màn hình', f'Rộng {w}px không bị tràn ngang') as c:
            for r in routes + ['news/' + ids[0], 'metrics/roe']:
                go(g, r, 70); n = g.evaluate('document.documentElement.scrollWidth')
                if n > w + 1: c.check(False, f'{r}: rộng {n}px'); shot(g, f"tran-{w}-{r.replace('/', '-')}")
        g.context.close()

    for w in (320, 390, 1024):
        g = open_page('ko', w)
        with Case('Màn hình', f'Tiếng Hàn, rộng {w}px không bị tràn ngang') as c:
            for r in routes + ['news/' + ids[0], 'metrics/roe']:
                go(g, r, 70); n = g.evaluate('document.documentElement.scrollWidth')
                if n > w + 1: c.check(False, f'{r}: rộng {n}px'); shot(g, f"tran-ko-{w}-{r.replace('/', '-')}")
        g.context.close()

    # ---------- Lỗi từng gặp ngày 25/12/2026 ----------
    CHART_TEXT = """()=>{const out=[],seen=e=>{const r=e.getBoundingClientRect();return r.width>0&&r.height>0};
      for(const s of document.querySelectorAll('#main svg')){const b=s.getBoundingClientRect(),cut=getComputedStyle(s).overflow!=='visible';
        const T=[...s.querySelectorAll('text')].filter(t=>t.textContent.trim()&&seen(t)).map(t=>{
          // Fonts reserve different empty space above and below the letters, so measure the letters: 0.8 of the font size around the middle of each line.
          const r=t.getBoundingClientRect(),n=t.querySelectorAll('tspan').length||1,k=t.getScreenCTM().a,cut=Math.max(0,(r.height/n-parseFloat(getComputedStyle(t).fontSize)*k*.8)/2);
          return [t.textContent.trim(),{left:r.left,right:r.right,top:r.top+cut,bottom:r.bottom-cut}]});
        T.forEach(([x,r],i)=>{if(cut&&(r.left<b.left-1.5||r.right>b.right+1.5))out.push('bị cắt: '+x);
          for(const [y,q] of T.slice(i+1)){const w=Math.min(r.right,q.right)-Math.max(r.left,q.left),h=Math.min(r.bottom,q.bottom)-Math.max(r.top,q.top);if(w>2&&h>1)out.push('chồng lên nhau: '+x+' và '+y)}})}
      for(const e of document.querySelectorAll('.stack i'))if(e.textContent&&e.scrollWidth>e.clientWidth+1)out.push('số trên thanh bị cắt: '+e.textContent);
      return [...new Set(out)]}"""
    for w in (320, 390, 768):
        with Case('Màn hình', f'Chữ trên biểu đồ không bị cắt hay chồng nhau, rộng {w}px') as c:
            for lang in ('vi', 'en', 'ko'):
                g = open_page(lang, w)
                for r in ('compare', 'years', 'loans', 'conclusion'):
                    go(g, r, 200)
                    for x in g.evaluate(CHART_TEXT): c.check(False, f'{lang}, {r}: {x}')
                g.context.close()
    with Case('Màn hình', 'Số trên thanh màu đủ tương phản để đọc') as c:
        g = open_page()
        for r in ('loans', 'compare'):
            go(g, r, 200)
            low = g.evaluate("""()=>{const L=c=>{const v=c.match(/[\\d.]+/g).slice(0,3).map(x=>{x/=255;return x<=.03928?x/12.92:((x+.055)/1.055)**2.4});return .2126*v[0]+.7152*v[1]+.0722*v[2]};
              return [...new Set([...document.querySelectorAll('.stack i')].filter(e=>e.textContent).map(e=>{const s=getComputedStyle(e),a=L(s.color),b=L(s.backgroundColor);return [s.backgroundColor,(Math.max(a,b)+.05)/(Math.min(a,b)+.05)]}).filter(x=>x[1]<4.5).map(x=>x[0]+' '+x[1].toFixed(2)))]}""")
            for x in low: c.check(False, f'{r}: {x}, cần ít nhất 4.5')
        g.context.close()
    with Case('Màn hình', 'Chạm vào biểu đồ trên điện thoại thì hiện số') as c:
        g = open_page('vi', 390, 844, has_touch=True); go(g, 'compare', 400)
        for box in ('#labTrend', '#labQuarter'):
            g.evaluate("s=>document.querySelector(s).scrollIntoView({block:'center'})", box); g.wait_for_timeout(250)
            b = g.evaluate("s=>{const r=document.querySelector(s+' svg').getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]}", box)
            g.touchscreen.tap(*b); g.wait_for_timeout(200)
            c.check(re.search(r'\d', g.evaluate("s=>{const t=document.querySelector(s+' .labTip');return t&&!t.hidden?t.innerText:''}", box)), f'{box}: chạm vào không thấy số')
        g.context.close()
    with Case('Thao tác', 'Tìm bằng tên hoặc chữ viết tắt thì đúng chỉ số đó đứng đầu') as c:
        for lang, book in zip(('en', 'vi', 'ko'), cards):
            g = open_page(lang); go(g, 'home'); g.keyboard.press('/'); g.wait_for_timeout(100)
            for k, m in book.items():
                for field in ('abbr', 'short', 'name'):
                    g.fill('#findInput', m[field]); first = g.evaluate("document.querySelector('#matches [data-open]')?.dataset.open")
                    c.check(first == k, f'{lang}: tìm "{m[field]}" ra {first}, đúng phải là {k}')
            g.context.close()
    PANEL = "[!!document.querySelector('dialog[open]'),location.hash]"
    with Case('Thao tác', 'Nút quay lại đóng bảng đang mở và giữ nguyên trang') as c:
        g = open_page('vi', 390, 844); go(g, 'home'); go(g, 'metrics')
        g.locator('#main [data-open]').nth(5).click(); g.wait_for_timeout(200); g.go_back(); g.wait_for_timeout(250)
        c.check(g.evaluate(PANEL) == [False, '#metrics'], f'Bảng chi tiết: {g.evaluate(PANEL)}')
        go(g, 'news/' + ids[0], 200); g.click('.nZoom'); g.wait_for_timeout(200); g.go_back(); g.wait_for_timeout(250)
        c.check(g.evaluate(PANEL) == [False, '#news/' + ids[0]], f'Ảnh phóng to: {g.evaluate(PANEL)}')
        g.context.close()
    with Case('Thao tác', 'Đóng bảng bằng nút Đóng rồi quay lại thì về đúng trang trước, không thừa bước') as c:
        g = open_page('vi'); go(g, 'home'); go(g, 'metrics')
        g.locator('#main [data-open]').nth(5).click(); g.wait_for_timeout(200); g.click('#sheet [data-act=close]'); g.wait_for_timeout(250)
        c.check(g.evaluate(PANEL) == [False, '#metrics'], f'Sau khi đóng: {g.evaluate(PANEL)}')
        g.go_back(); g.wait_for_timeout(250); c.check(g.evaluate('location.hash') == '#home', f"Quay lại ra {g.evaluate('location.hash')}")
        go(g, 'metrics'); g.locator('#main [data-open]').nth(5).click(); g.wait_for_timeout(200); g.click('#sheet a[href^="#map/"]'); g.wait_for_timeout(300)
        c.check(g.evaluate('location.hash').startswith('#map/'), 'Link trong bảng không mở bản đồ'); g.go_back(); g.wait_for_timeout(300)
        c.check(g.evaluate(PANEL) == [False, '#metrics'], f'Từ bản đồ quay lại: {g.evaluate(PANEL)}')
        g.go_back(); g.wait_for_timeout(250); c.check(g.evaluate('location.hash') == '#home', 'Bị thừa một bước quay lại')
        g.context.close()
    with Case('Thao tác', 'Đổi ngôn ngữ khi đang mở bảng, nút quay lại vẫn đóng bảng') as c:
        g = open_page('vi'); go(g, 'home'); go(g, 'metrics'); g.locator('#main [data-open]').nth(5).click(); g.wait_for_timeout(200); choose(g, 'ko')
        c.check(g.evaluate(PANEL) == [True, '#metrics'], f'Sau khi đổi: {g.evaluate(PANEL)}'); g.go_back(); g.wait_for_timeout(250)
        c.check(g.evaluate(PANEL) == [False, '#metrics'], f'Quay lại: {g.evaluate(PANEL)}'); g.context.close()
    with Case('Thao tác', 'Đóng bảng mở từ link thì địa chỉ không còn trỏ vào bảng') as c:
        g = open_page('vi'); go(g, 'metrics/roe', 250); g.click('#sheet [data-act=close]'); g.wait_for_timeout(250)
        c.check(g.evaluate(PANEL) == [False, '#metrics'], f'{g.evaluate(PANEL)}'); go(g, 'metrics/roe', 250)
        c.check(g.evaluate(PANEL)[0], 'Mở lại đúng link đó thì không ra bảng'); g.context.close()
    with Case('Thao tác', 'Link trong câu có gạch chân, bảng cuộn ngang dùng được bằng bàn phím') as c:
        g = open_page('vi', 390, 844); go(g, 'news', 200)
        c.check(g.evaluate("getComputedStyle(document.querySelector('.nNote a')).textDecorationLine") == 'underline', 'Link ở cuối trang Tin tức trông như chữ thường')
        for r in ('loans', 'years', 'metrics', 'conclusion'):
            go(g, r, 200); n = g.evaluate("[...document.querySelectorAll('#main *')].filter(e=>/auto|scroll/.test(getComputedStyle(e).overflowX)&&e.scrollWidth>e.clientWidth+1&&e.tabIndex<0&&!e.querySelector('a,button,input,select,summary,[tabindex]')).length")
            c.check(n == 0, f'{r}: {n} bảng cuộn ngang không chọn được bằng bàn phím')
        g.context.close()

    # ---------- Thao tác ----------
    g = open_page('vi', motion='no-preference')
    with Case('Thao tác', 'Đổi ngôn ngữ giữ nguyên trang đang xem') as c:
        go(g, 'compare'); choose(g, 'en'); c.check(g.evaluate('location.hash') == '#compare', 'Bị chuyển sang trang khác'); c.check(g.evaluate('document.documentElement.lang') == 'en', 'Không đổi sang tiếng Anh')
        for l in ('vi', 'ko', 'en') * 4: g.evaluate("l=>document.querySelector(`[data-lang=${l}]`).click()", l)
        choose(g, 'vi'); text_ok(c, g, 'sau khi đổi ngôn ngữ liên tục')
    with Case('Thao tác', 'Bấm đổi năm liên tục, số vẫn dừng đúng') as c:
        go(g, 'home', 1800); read = lambda: g.evaluate("[...document.querySelectorAll('.snapAmounts')].map(e=>{const k=e.cloneNode(true);k.querySelectorAll('.fxGlyph').forEach(x=>x.remove());return k.textContent.trim()})")
        want = {}
        for y in (0, 3): g.evaluate("y=>document.querySelector(`.snapIntro [data-period=\"${y}\"]`).click()", y); g.wait_for_timeout(1900); want[y] = read()
        for y in (0, 1, 2, 3, 1, 0, 2, 0, 3): g.evaluate("y=>document.querySelector(`.snapIntro [data-period=\"${y}\"]`).click()", y); g.wait_for_timeout(60)
        g.wait_for_timeout(1900); c.check(read() == want[3], f'Số cuối sai: {read()} thay vì {want[3]}'); c.check(want[0] != want[3], 'Đổi năm nhưng số không đổi'); c.check(g.locator('.fxNumber').count() == 0, 'Còn số chưa chạy xong')
    with Case('Thao tác', 'Tìm kiếm chỉ số, có dấu và không dấu') as c:
        go(g, 'home')
        for q in ('ROE', 'no xau', 'nợ xấu'):
            g.evaluate("document.querySelector('[data-act=search]').click()"); g.wait_for_selector('#findInput'); g.fill('#findInput', q); g.wait_for_timeout(150)
            c.check(g.locator('#lookup [data-open], #lookup a[href]').count() > 0, f'Tìm "{q}" không ra kết quả')
            for _ in range(2): g.keyboard.press('Escape'); g.wait_for_timeout(100)  # lần đầu xóa chữ, lần hai đóng ô
        c.check(g.locator('#lookup[open]').count() == 0, 'Phím Esc không đóng ô tìm kiếm')
    with Case('Thao tác', 'Mở tin, phóng to ảnh, đóng lại') as c:
        go(g, 'news', 400); g.locator('[data-news=all]').click(); g.wait_for_timeout(200) if g.locator('[data-news=all]').count() else None
        go(g, 'news/' + ids[0], 400); g.locator('.nZoom').click(); g.wait_for_timeout(250); c.check(g.locator('dialog.nLight[open]').count() == 1, 'Ảnh không phóng to'); g.keyboard.press('Escape'); g.wait_for_timeout(200); c.check(g.locator('dialog.nLight').count() == 0, 'Không đóng được ảnh')
    with Case('Thao tác', 'Trình mô phỏng: kéo hết cỡ hai đầu') as c:
        go(g, 'simulators', 300); n = g.locator('#main input[type=range]').count(); c.check(n > 0, 'Không thấy thanh kéo')
        for edge in ('min', 'max'):
            g.evaluate("e=>document.querySelectorAll('#main input[type=range]').forEach(i=>{i.value=i[e];i.dispatchEvent(new Event('input',{bubbles:true}))})", edge); g.wait_for_timeout(120); text_ok(c, g, f'kéo về {edge}')
    with Case('Thao tác', 'Đánh giá của nhóm: 5 trụ cột, mọi kỳ đều có lời giải thích') as c:
        go(g, 'conclusion', 400); num = lambda sel: [vn(x) for x in g.locator(sel).all_inner_texts()]
        c.check('tham khảo' in g.inner_text('#groupScore'), 'Thiếu dòng chỉ dùng để tham khảo')
        for y in ('all', '0', '1', '2', '3'):
            g.click(f'[data-score-year="{y}"]'); rows = [num(f'#rdList [data-pillar="{k}"] b') for k in range(5)]; total = num('.rdTotal b')
            for i, b in enumerate(('VPB', 'TCB')):
                c.check(all(0 <= r[i] <= 10 for r in rows), f'{b}, kỳ {y}: điểm nằm ngoài 0 đến 10')
                c.check(abs(sum(r[i] for r in rows) / 5 - total[i]) < .11, f'{b}, kỳ {y}: điểm trung bình không khớp năm trụ cột')
            for k in range(5):
                g.locator(f'#rdList [data-pillar="{k}"]').click(); why = g.inner_text('#rdWhy'); c.check(len(why) > 400 and not BAD.search(why), f'Trụ cột {k + 1}, kỳ {y}: thiếu lời giải thích')
                c.check(num('#rdWhy .rdSumLine b') == rows[k], f'Trụ cột {k + 1}, kỳ {y}: điểm trong bảng khác điểm trong danh sách')
                items = g.locator('.rdItem'); c.check(items.count() >= 6, f'Trụ cột {k + 1}: chỉ có {items.count()} chỉ số, cần ít nhất 6')
                if y == 'all':
                    g.click('[data-open-all]')
                    for n in range(items.count()):
                        text = items.nth(n).inner_text(); c.check(len(text) > 500 and all(p in text for p in ('2023', '2024', '2025', '2026')), f'Trụ cột {k + 1}, chỉ số {n + 1}: thiếu lý do hoặc thiếu năm')
                g.locator(f'#rdList [data-pillar="{k}"]').click()
        g.locator('#rdChart [data-pillar="3"]').click(); c.check(g.locator('.rdItem[open]').count() == 1, 'Bấm trên biểu đồ không mở lời giải thích')
    with Case('Thao tác', 'Nút quay lại và tiến tới của trình duyệt') as c:
        go(g, 'years', 250); go(g, 'compare', 250); g.go_back(); g.wait_for_timeout(300); c.check('years' in g.url, f'Quay lại sai trang: {g.url[-20:]}'); g.go_forward(); g.wait_for_timeout(300); c.check('compare' in g.url, 'Tiến tới sai trang')
    with Case('Thao tác', 'Địa chỉ sai không làm hỏng trang') as c:
        for r in ('khong-co-trang-nay', 'metrics/xyz', 'news/xyz', 'map/99', 'guide/0', '%E0%A4%A'): go(g, r, 200); c.check(len(g.inner_text('#main')) > 150, f'#{r}: trang trống')
        go(g, 'home', 300); c.check(len(g.inner_text('#main')) > 150, 'Không về được trang chủ')
    with Case('Thao tác', 'Không có lỗi script trong lúc thao tác') as c: c.check(not g.errors, '; '.join(dict.fromkeys(g.errors)))
    g.context.close()

    # ---------- Điều kiện đặc biệt ----------
    # ---------- Bản đồ chỉ số ----------
    with Case('Bản đồ', 'Lăn chuột khi con trỏ đang ở trên bản đồ thì trang vẫn cuộn') as c:
        g = open_page('vi', 1280, 800); go(g, 'map', 500)
        for zoom in (0, 5):
            for _ in range(zoom): g.click('[data-act="larger"]')
            g.evaluate("scrollTo({top:0,behavior:'instant'})"); g.wait_for_timeout(150)
            box = g.locator('#frame').bounding_box(); g.mouse.move(box['x'] + 200, min(780, box['y'] + 250))
            for _ in range(5): g.mouse.wheel(0, 160); g.wait_for_timeout(60)
            g.wait_for_timeout(500); y = g.evaluate('scrollY'); c.check(y > 500, f'phóng {100 + zoom * 10}%: lăn xuống 800px nhưng trang chỉ đi {y:.0f}px')
            for _ in range(8): g.mouse.wheel(0, -160); g.wait_for_timeout(60)
            g.wait_for_timeout(500); y = g.evaluate('scrollY'); c.check(y < 60, f'phóng {100 + zoom * 10}%: lăn lên nhưng trang còn ở {y:.0f}px')
        g.context.close()
    with Case('Bản đồ', 'Phóng to thì kéo được bằng chuột, bấm vào ô vẫn chọn đúng chỉ số') as c:
        g = open_page('vi', 1280, 1000); go(g, 'map', 500)
        for _ in range(6): g.click('[data-act="larger"]')
        at = lambda: g.evaluate("(()=>{const f=document.querySelector('#frame');return [f.scrollLeft,f.scrollTop]})()")
        box = g.locator('#frame').bounding_box(); x, y = box['x'] + box['width'] / 2, box['y'] + 330; a0 = at(); chosen = g.locator('[data-node][aria-pressed=true]').get_attribute('data-node')
        g.mouse.move(x, y); g.mouse.down(); g.mouse.move(x - 60, y - 50, steps=4); g.mouse.move(x - 120, y - 100, steps=4); g.mouse.up(); g.wait_for_timeout(200); a1 = at()
        c.check(a1[0] > a0[0] + 80 and a1[1] > a0[1] + 60, f'kéo bản đồ không dịch: {a0} thành {a1}')
        c.check(g.locator('[data-node][aria-pressed=true]').get_attribute('data-node') == chosen, 'kéo bản đồ lại chọn nhầm chỉ số khác')
        g.click('#zoom'); g.click('[data-node="nim"]'); g.wait_for_timeout(200); c.check(g.locator('[data-node="nim"]').get_attribute('aria-pressed') == 'true', 'bấm vào ô không chọn chỉ số')
        g.context.close()

    # ---------- Giao diện sáng và tối ----------
    LOOK = """()=>{
      const num=v=>{const m=v.match(/[\\d.]+/g).map(Number);if(v.startsWith('color(')){m.splice(0,3,...m.slice(0,3).map(x=>x*255))}return [m[0],m[1],m[2],m[3]??1]},over=(a,b)=>[0,1,2].map(i=>a[i]*a[3]+b[i]*(1-a[3])).concat(1);
      const lum=c=>{const f=[0,1,2].map(i=>{const v=c[i]/255;return v<=.03928?v/12.92:((v+.055)/1.055)**2.4});return .2126*f[0]+.7152*f[1]+.0722*f[2]};
      const out=[],seen=new Set(),walk=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
      while(walk.nextNode()){const n=walk.currentNode,e=n.parentElement;if(!n.data.trim()||!e||e.closest('[aria-hidden=true],script,style,noscript,.fxNumber,option,[disabled]'))continue;
        const r=e.getBoundingClientRect();if(r.width<2||r.height<2||!e.checkVisibility?.({opacityProperty:true,visibilityProperty:true}))continue;
        const s=getComputedStyle(e),svg=e instanceof SVGElement;let bg=null,p=e,stack=[];
        if(svg){const o=e.ownerSVGElement;if(!o)continue;e.scrollIntoView({block:'center',behavior:'instant'});const q=e.getBoundingClientRect();
          const under=document.elementsFromPoint(q.x+q.width/2,q.y+q.height/2).filter(x=>x instanceof SVGGeometryElement&&getComputedStyle(x).fill!=='none'&&+getComputedStyle(x).opacity>.05);
          if(under.some(x=>getComputedStyle(x).fill.startsWith('url')))continue;for(const x of under){const k=num(getComputedStyle(x).fill);k[3]*=getComputedStyle(x).opacity*getComputedStyle(x).fillOpacity;if(k[3]>.02)stack.push(k);if(k[3]>=.99)break}
          p=stack.at(-1)?.[3]>=.99?null:o}
        const whole=stack.at(-1)?.[3]>=.99;
        for(;p;p=p.parentElement){const q=getComputedStyle(p);if(q.backgroundImage!=='none'){stack=null;break}const k=num(q.backgroundColor);if(k[3]>0){stack.push(k);if(k[3]===1)break}}
        if(!stack)continue;bg=[255,255,255,1];if(!p&&!whole){const h=num(getComputedStyle(document.documentElement).backgroundColor);if(h[3])bg=h}
        for(const k of stack.reverse())bg=over(k,bg);
        const fg=over(num(svg?s.fill:s.color),bg),a=lum(fg),b=lum(bg),ratio=(Math.max(a,b)+.05)/(Math.min(a,b)+.05),size=parseFloat(s.fontSize),need=size>=24||size>=18.6&&+s.fontWeight>=700?3:4.5;
        const key=(e.className.baseVal??e.className)+'|'+(svg?s.fill:s.color)+'|'+bg.map(Math.round);if(ratio<need-.05&&!seen.has(key)){seen.add(key);out.push(`"${n.data.trim().slice(0,28)}" ${ratio.toFixed(2)}:1 (${String(e.className.baseVal??e.className).slice(0,30)||e.tagName})`)}
      }return out}"""
    SWITCH = '#themeSwitch'
    with Case('Sáng tối', 'Công tắc đổi sáng và tối, nhớ lựa chọn khi tải lại') as c:
        g = open_page('vi', motion='no-preference'); mode = lambda: g.evaluate("[document.documentElement.dataset.mode||'light',getComputedStyle(document.documentElement).backgroundColor,document.querySelector('#themeSwitch').getAttribute('aria-checked')]")
        a = mode(); c.check(a[0] == 'light' and a[2] == 'false', f'Mở lần đầu phải là nền sáng, đang là {a}')
        g.click(SWITCH); g.wait_for_timeout(700); b = mode(); c.check(b[0] == 'dark' and b[2] == 'true' and b[1] != a[1], f'Bấm công tắc không đổi sang tối: {b}')
        g.reload(); g.wait_for_timeout(300); skip(g); c.check(mode()[0] == 'dark', 'Tải lại trang thì quên lựa chọn')
        g.focus(SWITCH); g.keyboard.press('Space'); g.wait_for_timeout(700); c.check(mode()[0] == 'light', 'Phím cách không đổi lại được sang sáng')
        g.click(SWITCH); go(g, 'news'); choose(g, 'en'); c.check(mode()[0] == 'dark' and mode()[2] == 'true', 'Đổi trang hoặc đổi ngôn ngữ làm mất nền tối')
        c.check(not g.errors, '; '.join(g.errors[:3])); g.context.close()
    with Case('Sáng tối', 'Công tắc ngay ngắn, núm có mặt trời hoặc mặt trăng, bấm được trên điện thoại nhỏ') as c:
        ICON = "(()=>{const see=q=>{const e=document.querySelector('#themeSwitch .tsKnob '+q);return !!e&&+getComputedStyle(e).opacity>.9&&e.getBoundingClientRect().width>=12};return [see('.tsSun'),see('.tsMoon')]})()"
        for lang, word, width in (('vi', 'nền tối', 1366), ('vi', 'nền tối', 320), ('en', 'Dark mode', 390), ('ko', '어두운 화면', 320)):
            g = open_page(lang, width, 640); s1 = g.locator(SWITCH); box = s1.bounding_box(); where = f'{lang} {width}px'
            c.check(word.lower() in (s1.get_attribute('aria-label') or '').lower(), f"{where}: tên công tắc là \"{s1.get_attribute('aria-label')}\"")
            c.check(g.evaluate("(()=>{const s=getComputedStyle(document.querySelector('#themeSwitch'));return s.rotate==='none'&&s.transform==='none'})()"), f'{where}: công tắc bị nghiêng')
            c.check(box and box['x'] >= 0 and box['x'] + box['width'] <= width and box['height'] >= 24, f'{where}: công tắc nằm ngoài màn hình')
            c.check(g.evaluate(ICON) == [True, False], f'{where}: nền sáng phải hiện mặt trời, đang là {g.evaluate(ICON)}'); s1.click(); g.wait_for_timeout(150)
            c.check(g.evaluate(ICON) == [False, True], f'{where}: nền tối phải hiện mặt trăng, đang là {g.evaluate(ICON)}')
            hit = g.evaluate("[...document.querySelectorAll('#mast .headTools>*,#mast .clubBrand')].map(e=>e.getBoundingClientRect()).filter(r=>r.width).some((r,i,l)=>l.some((q,j)=>j>i&&Math.min(r.right,q.right)-Math.max(r.left,q.left)>1&&Math.min(r.bottom,q.bottom)-Math.max(r.top,q.top)>1))"); c.check(not hit, f'{where}: các nút trên đầu trang đè lên nhau'); g.context.close()
    with Case('Sáng tối', 'Mặt trăng trắng tím khác hẳn mặt trời, công tắc ghi WHITE hoặc DARK') as c:
        INK = """q=>{const rgb=v=>v.match(/[\\d.]+/g).slice(0,3).map(Number),e=document.querySelector('#themeSwitch .tsKnob '+q),k=document.querySelector('#themeSwitch .tsKnob');
          const lum=c=>{const f=c.map(v=>(v/=255)<=.03928?v/12.92:((v+.055)/1.055)**2.4);return .2126*f[0]+.7152*f[1]+.0722*f[2]},a=rgb(getComputedStyle(e).color),b=lum(a);
          return {ink:a,contrast:Math.min(...getComputedStyle(k).backgroundImage.match(/rgba?\\([^)]*\\)/g).map(x=>{const l=lum(rgb(x));return (Math.max(b,l)+.05)/(Math.min(b,l)+.05)}))}}"""
        for lang, width in (('vi', 1366), ('en', 1121), ('ko', 768), ('vi', 412)):
            w = open_page(lang, width, 700); sw = w.locator(SWITCH); where = f'{lang} {width}px'; sun = w.evaluate(INK, '.tsSun')
            c.check(sw.inner_text().strip() == 'WHITE', f'{where}: phía mặt trời ghi "{sw.inner_text().strip()}"'); sw.click(); w.wait_for_timeout(150)
            c.check(sw.inner_text().strip() == 'DARK', f'{where}: phía mặt trăng ghi "{sw.inner_text().strip()}"'); moon = w.evaluate(INK, '.tsMoon'); r, gr, b = moon['ink']
            c.check(b > r > gr and b - gr >= 15, f"{where}: mặt trăng chưa ngả tím: {moon['ink']}"); c.check(sun['ink'][0] - sun['ink'][2] > 60, f"{where}: mặt trời phải giữ màu vàng: {sun['ink']}")
            c.check(moon['contrast'] >= 4.5 and sun['contrast'] >= 3, f"{where}: hình trên núm khó thấy: trăng {moon['contrast']:.1f}, trời {sun['contrast']:.1f}")
            c.check(w.evaluate("(()=>{const k=document.querySelector('.tsKnob').getBoundingClientRect(),s=document.querySelector('#themeSwitch').getBoundingClientRect();return [...document.querySelectorAll('.tsWord')].filter(e=>getComputedStyle(e).visibility==='visible').every(e=>{const r=document.createRange();r.selectNodeContents(e);const q=r.getBoundingClientRect();return q.width&&q.left>=s.left+3&&q.right<=s.right-3&&(q.left>=k.right||q.right<=k.left)})})()"), f'{where}: chữ đè lên núm hoặc tràn khỏi công tắc'); w.context.close()
    with Case('Sáng tối', 'Công tắc DARK nền đen, trăng khuyết màu tím sáng có hai ngôi sao') as c:
        w = open_page('vi', 1366, 700); w.click(SWITCH); w.wait_for_timeout(200)
        for q in ('#themeSwitch', '#themeSwitch .tsKnob'):
            cols = w.evaluate("q=>getComputedStyle(document.querySelector(q)).backgroundImage.match(/rgba?\\([^)]*\\)/g).map(x=>x.match(/[\\d.]+/g).slice(0,3).map(Number))", q)
            c.check(all(max(x) <= 52 and max(x) - min(x) <= 12 for x in cols), f'{q}: nền chưa phải màu đen: {cols}')
        c.check(w.locator('.tsKnob .tsMoon .tsStar').count() == 2, 'Mặt trăng chưa có hai ngôi sao'); w.context.close()
    with Case('So sánh', 'Vòng tỷ lệ thắng: VPB nằm bên trái cả tên lẫn màu, TCB nằm bên phải') as c:
        ARC = """()=>{const d=document.querySelector('.labDonut'),C=2*Math.PI*+d.querySelector('circle').getAttribute('r'),box=d.getBoundingClientRect(),mid=box.x+box.width/2;
          const arcs=[...d.querySelectorAll('circle[data-side]')].map(e=>{const len=+e.getAttribute('stroke-dasharray').split(' ')[0],o=-e.getAttribute('stroke-dashoffset'),turn=+(e.getAttribute('transform')||'rotate(0').match(/rotate\\((-?[\\d.]+)/)[1];return [e.dataset.side,Math.cos(((o+len/2)/C*360+turn)*Math.PI/180),len/C]});
          return {arcs,names:[...document.querySelectorAll('.labSide')].map(e=>{const r=e.getBoundingClientRect();return [e.querySelector('b').textContent,r.x+r.width/2-mid]}),lists:[...document.querySelectorAll('.labWins>div')].map(e=>[e.querySelector('b').textContent,e.getBoundingClientRect().x])}}"""
        for lang, width in (('vi', 1366), ('en', 390), ('ko', 820)):
            w = open_page(lang, width, 900); go(w, 'compare', 500)
            for i in range(w.locator('.labPresets button').count()):
                w.locator('.labPresets button').nth(i).click(); w.wait_for_timeout(250)
                if not w.locator('.labDonut').count(): continue
                a = w.evaluate(ARC); where = f'{lang} {width}px, nhóm {i + 1}'
                for side, x, share in a['arcs']: c.check(share > .98 or (x < -.98 if side == 'VPB' else x > .98), f'{where}: cung {side} nằm sai bên (x={x:.2f})')
                c.check([n for n, x in a['names']] == ['VPB', 'TCB'] and a['names'][0][1] < 0 < a['names'][1][1], f"{where}: tên đặt sai bên {a['names']}")
                c.check([n for n, x in a['lists']] == ['VPB', 'TCB'] and a['lists'][0][1] < a['lists'][1][1], f"{where}: danh sách chỉ số sai bên {a['lists']}")
            w.context.close()
    with Case('So sánh', 'Biểu đồ chỉ số hóa có chú giải nét liền là VPB, nét đứt là TCB') as c:
        for lang, width in (('vi', 1366), ('en', 390), ('ko', 390)):
            w = open_page(lang, width, 900); go(w, 'compare', 500); w.click('[data-k="index"]'); w.wait_for_timeout(700)
            got = w.evaluate("[...document.querySelectorAll('#labTrendKey .labStroke')].map(e=>[e.textContent.trim(),!!e.querySelector('line').getAttribute('stroke-dasharray')])")
            c.check([x[1] for x in got] == [False, True] and got[0][0].endswith('VPB') and got[1][0].endswith('TCB') if len(got) == 2 else False, f'{lang}: chú giải kiểu nét là {got}')
            dash = w.evaluate("[...document.querySelectorAll('#labTrend .labLine path')].map(e=>e.hasAttribute('stroke-dasharray'))"); c.check(dash == [False, True] * (len(dash) // 2) and dash, f'{lang}: đường vẽ không khớp chú giải')
            c.check(w.evaluate("document.documentElement.scrollWidth<=innerWidth"), f'{lang}: trang bị tràn ngang'); w.click('[data-k="focus"][data-lab="mode"]'); w.wait_for_timeout(300)
            c.check(w.locator('#labTrendKey .labStroke').count() == 0, f'{lang}: chế độ một chỉ số không cần chú giải kiểu nét'); w.context.close()
    with Case('Sáng tối', 'Kéo núm sang bên nào thì đổi sang bên đó') as c:
        w = open_page('vi', 1366, 700); mode = lambda: w.evaluate("document.documentElement.dataset.mode||'light'")
        def pull(dx):
            k = w.locator('.tsKnob').bounding_box(); x, y = k['x'] + k['width'] / 2, k['y'] + k['height'] / 2
            w.mouse.move(x, y); w.mouse.down(); w.mouse.move(x + dx / 2, y, steps=3); w.mouse.move(x + dx, y, steps=3); w.mouse.up(); w.wait_for_timeout(200); return mode()
        c.check(pull(60) == 'dark', 'Kéo sang mặt trăng không đổi sang nền tối'); c.check(pull(12) == 'dark', 'Kéo nhẹ về phía cũ lại đổi nền'); c.check(pull(-60) == 'light', 'Kéo về mặt trời không đổi sang nền sáng')
        c.check(pull(15) == 'light', 'Kéo chưa quá nửa đường đã đổi nền'); w.click(SWITCH); c.check(mode() == 'dark', 'Sau khi kéo, bấm không còn tác dụng'); w.context.close()
    with Case('Sáng tối', 'Nền sáng: chữ ở mọi trang đủ tương phản để đọc') as c:
        g = open_page('vi', 1366, 1000)
        for r in routes:
            go(g, r, 350)
            for x in g.evaluate(LOOK): c.check(False, f'{r}: {x}')
        g.context.close()
    with Case('Sáng tối', 'Nền tối: chữ ở mọi trang đủ tương phản để đọc') as c:
        g = open_page('vi', 1366, 1000); g.click(SWITCH)
        for r in routes:
            go(g, r, 350)
            for x in g.evaluate(LOOK): c.check(False, f'{r}: {x}')
        go(g, 'home'); g.evaluate("location.hash='metrics/roe'"); g.wait_for_timeout(500)
        for x in g.evaluate(LOOK): c.check(False, f'bảng ROE: {x}')
        go(g, 'home'); n = g.evaluate("""()=>{let n=0;for(const e of document.querySelectorAll('main,main section,.paper,footer')){const c=getComputedStyle(e).backgroundColor.match(/[\\d.]+/g).map(Number);if((c[3]??1)>.5&&(c[0]+c[1]+c[2])/3>200)n++}return n}"""); c.check(n == 0, f'Còn {n} mảng nền sáng ở trang chủ khi đã bật nền tối'); shot(g, 'nen-toi'); g.context.close()
    with Case('Sáng tối', 'In ra giấy vẫn là nền trắng') as c:
        g = open_page('vi'); g.click(SWITCH); go(g, 'metrics'); g.emulate_media(media='print'); g.wait_for_timeout(200)
        col = g.evaluate("getComputedStyle(document.querySelector('td,main p')).color.match(/[\\d.]+/g).slice(0,3).map(Number)"); c.check(sum(col) / 3 < 130, f'Chữ khi in có màu quá nhạt: {col}'); g.context.close()
    with Case('Nút', 'Rê chuột lên lựa chọn chưa chọn thì ô đó sáng rõ hơn nền, ở cả hai giao diện') as c:
        SHADE = """e=>{const num=v=>{const m=v.match(/[\\d.]+/g).map(Number);return [m[0],m[1],m[2],m[3]??1]},lum=c=>{const f=[0,1,2].map(i=>{const v=c[i]/255;return v<=.03928?v/12.92:((v+.055)/1.055)**2.4});return .2126*f[0]+.7152*f[1]+.0722*f[2]};
          const flat=n=>{const st=[];for(let p=n;p;p=p.parentElement){const q=getComputedStyle(p),image=q.backgroundImage.match(/rgba?\\([^)]*\\)/g),k=num(image&&!q.backgroundImage.includes('url')&&p!==n?image.at(-1):q.backgroundColor);if(k[3]>0){st.push(k);if(k[3]===1)break}}let b=[255,255,255];for(const k of st.reverse())b=[0,1,2].map(i=>k[i]*k[3]+b[i]*(1-k[3]));return b};
          const a=lum(flat(e)),b=lum(flat(e.parentElement)),t=lum(num(getComputedStyle(e).color));return {step:(a+.05)/(b+.05),text:(Math.max(a,t)+.05)/(Math.min(a,t)+.05)}}"""
        for dark in (False, True):
            g = open_page('vi', motion='no-preference')
            if dark: g.click(SWITCH); g.wait_for_timeout(700)
            for r, q in (('home', '.timeControl button:not([aria-pressed=true])'), ('home', '.yrPick button:not([aria-pressed=true])'), ('years', '.yDual button:not([aria-pressed=true])'), ('compare', '.lab .yrPick button:not([aria-pressed=true])'), ('compare', '.labPresets button:not([aria-pressed=true])'), ('metrics', '.showMethod button'), ('conclusion', '.rdYears button:not([aria-pressed=true])')):
                go(g, r, 700); el = g.locator(q).locator('visible=true').first; el.scroll_into_view_if_needed(); g.mouse.move(2, 400); g.wait_for_timeout(350); a = el.evaluate(SHADE); el.hover(); g.wait_for_timeout(450); b = el.evaluate(SHADE); where = f"{'nền tối' if dark else 'nền sáng'}, {r} {q[:22]}"
                if dark or '.lab' in q: c.check(b['step'] >= 1.35, f"{where}: ô đang rê chuột chỉ sáng gấp {b['step']:.2f} lần nền"); c.check(b['step'] > a['step'], f'{where}: rê chuột vào lại tối đi')
                else: c.check(b['step'] != a['step'] or a['step'] > 1, f'{where}: rê chuột không đổi màu')
                c.check(b['text'] >= 4.5, f"{where}: chữ khi rê chuột chỉ tương phản {b['text']:.2f}")
            g.context.close()
    with Case('Nút', 'Nút có bóng, rê chuột thì nổi lên và to ra, không làm xê dịch chữ xung quanh') as c:
        g = open_page('vi', motion='no-preference'); state = lambda q: g.evaluate("q=>{const e=[...document.querySelectorAll(q)].find(e=>e.offsetParent),s=getComputedStyle(e),r=e.getBoundingClientRect();return [s.boxShadow,r.width,e.offsetWidth,document.documentElement.scrollHeight]}", q)
        for r, q in (('home', '.coverActions a'), ('home', '.timeControl button:not([aria-pressed=true])'), ('compare', '.labPresets button:not([aria-pressed=true])'), ('news', '.nAll'), ('map', '.deep')):
            go(g, r, 900)
            if not g.evaluate("q=>[...document.querySelectorAll(q)].some(e=>e.offsetParent)", q): c.check(False, f'{r}: không thấy nút {q}'); continue
            el = g.locator(q).locator('visible=true').first; el.scroll_into_view_if_needed(); g.mouse.move(2, 400); g.wait_for_timeout(400); a = state(q); el.hover(); g.wait_for_timeout(500); b = state(q)
            c.check(b[1] > a[1] * 1.01, f'{r} {q[:24]}: rê chuột không to ra ({a[1]:.1f} thành {b[1]:.1f})'); c.check(b[0] != a[0] and b[0] != 'none', f'{r} {q[:24]}: bóng không đổi khi rê chuột'); c.check(a[2:] == b[2:], f'{r} {q[:24]}: trang bị xê dịch')
        g.context.close(); g = open_page('vi', motion='reduce'); go(g, 'home'); el = g.locator('.coverActions a').first; w = el.bounding_box()['width']; el.hover(); g.wait_for_timeout(300); c.check(abs(el.bounding_box()['width'] - w) < .5, 'Người chọn giảm chuyển động vẫn thấy nút phóng to'); g.context.close()

    with Case('Điều kiện', 'Điện thoại: menu mở được và chuyển trang') as c:
        g = open_page('vi', 390, 844, has_touch=True); b = g.locator('#mobileMenu')
        c.check(b.count() == 1 and b.is_visible(), 'Không thấy nút menu')
        b.click(); g.wait_for_timeout(300); a = g.locator('#navigation a[href="#macro"]').first; c.check(a.is_visible(), 'Menu không mở'); c.check(g.locator('#navigation .wHomeRow').count() == 0, 'Menu điện thoại còn link về trang câu lạc bộ'); a.click(); g.wait_for_timeout(300); c.check(g.url.endswith('#macro'), 'Bấm menu không chuyển trang')
        go(g, 'home'); g.locator('#banknav a[href="#compare"]').click(); g.wait_for_timeout(300); c.check(g.url.endswith('#compare'), 'Thanh hai ngân hàng không chuyển trang'); g.context.close()
    with Case('Điều kiện', 'Mở thẳng một đường link con') as c:
        ctx = browser.new_context(); g = ctx.new_page(); errs = []; g.on('pageerror', lambda e: errs.append(str(e)))
        for r in ('compare', 'news/' + ids[0], 'metrics/pb'): g.goto('about:blank'); g.goto(FILE.as_uri() + '#' + r); g.wait_for_timeout(400); c.check(len(g.inner_text('body')) > 300, f'#{r}: trống')
        c.check(not errs, '; '.join(errs)); ctx.close()
    with Case('Điều kiện', 'Trình duyệt chặn bộ nhớ (chế độ riêng tư)') as c:
        ctx = browser.new_context(); g = ctx.new_page(); errs = []; g.on('pageerror', lambda e: errs.append(str(e)))
        g.add_init_script("for(const k of ['localStorage','sessionStorage'])Object.defineProperty(window,k,{get(){throw new Error('blocked')}})"); g.goto(FILE.as_uri()); g.wait_for_timeout(400); choose(g, 'vi'); c.check(len(g.inner_text('#main')) > 150, 'Trang trống'); c.check(not errs, '; '.join(errs)); ctx.close()
    with Case('Điều kiện', 'Trình duyệt phóng to 200%') as c:
        g = open_page('vi', 683, 450, device_scale_factor=2)  # phóng to 200% trên màn hình 1366px
        for r in ('home', 'news', 'compare', 'years'): go(g, r, 200); n = g.evaluate('document.documentElement.scrollWidth'); c.check(n <= 684, f'{r}: tràn ngang {n}px')
        g.context.close()
    with Case('An ninh', 'Thử chèn quảng cáo và mã lạ: phải bị chặn') as c:
        g = open_page('vi')
        out = g.evaluate("""async()=>{
          const seen=[];document.addEventListener('securitypolicyviolation',e=>seen.push(e.effectiveDirective));
          const add=(tag,o)=>{const e=document.createElement(tag);Object.assign(e,o);document.body.append(e)};
          add('script',{textContent:'window.hacked=1'});add('script',{src:'https://ads.example/a.js'});
          add('iframe',{src:'https://ads.example/'});add('img',{src:'https://ads.example/a.png'});
          document.body.insertAdjacentHTML('beforeend','<img src=data:, onerror="window.hacked=2">');
          let sent=true;try{await fetch('https://ads.example/')}catch{sent=false}
          await new Promise(r=>setTimeout(r,500));return {hacked:window.hacked||0,sent,seen:[...new Set(seen)]}}""")
        c.check(not out['hacked'], 'Mã lạ vẫn chạy được'); c.check(not out['sent'], 'Vẫn gửi dữ liệu ra ngoài được')
        for part in ('script-src', 'frame-src', 'img-src', 'connect-src'): c.check(any(x.startswith(part) for x in out['seen']), f'Không chặn {part}')
        g.context.close()
    with Case('An ninh', 'Trang khác nhúng website vào khung thì chỉ thấy link về trang gốc') as c:
        with tempfile.TemporaryDirectory() as tmp:
            host = pathlib.Path(tmp) / 'host.html'; host.write_text(f'<p>Quảng cáo</p><iframe src="{FILE.as_uri()}" width=900 height=600></iframe>', encoding='utf8')
            ctx = browser.new_context(); g = ctx.new_page(); g.goto(host.as_uri(), wait_until='commit'); g.wait_for_timeout(2500)
            t = g.frames[1].inner_text('body') if len(g.frames) > 1 else ''; c.check('trang gốc' in t and len(t) < 200, 'Website vẫn chạy bên trong trang lạ'); ctx.close()
    browser.close()

failed = summary(f'Kiểm tra FinMap trên {A.browser}')
sys.exit(bool(failed))
