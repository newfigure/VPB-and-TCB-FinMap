#!/usr/bin/env python3
"""Kiểm tra tự động cho website FinMap.

  python tests/check_site.py index.html                      kiểm tra đầy đủ bằng Chromium
  python tests/check_site.py index.html --browser firefox    dùng trình duyệt khác (firefox, webkit)
  python tests/check_site.py index.html --links              chỉ kiểm tra link nguồn, chỉ cảnh báo

Trả về mã 1 khi có lỗi, để GitHub không đăng bản hỏng.
"""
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

    def open_page(lang='vi', width=1366, height=900, motion='reduce', **kw):
        ctx = browser.new_context(viewport={'width': width, 'height': height}, reduced_motion=motion, **kw)
        g = ctx.new_page(); g.set_default_timeout(TIMEOUT); g.errors = []; g.outside = []
        g.on('pageerror', lambda e: g.errors.append(str(e).splitlines()[0]))
        g.on('request', lambda r: g.outside.append(r.url) if r.url.startswith('http') else None)
        g.goto(FILE.as_uri()); choose(g, lang); return g

    def choose(g, lang):
        g.evaluate("l=>document.querySelector(`[data-lang=${l}]`).click()", lang); g.wait_for_timeout(200)

    def go(g, route, wait=110):
        g.evaluate("r=>{document.querySelectorAll('dialog[open]').forEach(d=>d.close());location.hash=r}", route); g.wait_for_timeout(wait)

    def text_ok(c, g, where):
        t = g.inner_text('body'); m = BAD.search(t)
        if g.evaluate("document.documentElement.lang") == 'ko':
            left = re.search(r'\{[vt|#]|VND (?:billion|trillion)|\btỷ đồng\b|\d\d/\d\d/\d{4}|\b(?:the|and|with) \w+', t); c.check(not left, f"{where}: còn chữ chưa dịch \"{t[max(0, left.start() - 30):left.end() + 20] if left else ''}\"".replace('\n', ' '))
        c.check(not m, f"{where}: có chữ lỗi \"{t[max(0, m.start() - 30):m.end() + 15] if m else ''}\"".replace('\n', ' '))

    def shot(g, name):
        SHOTS.mkdir(parents=True, exist_ok=True); g.screenshot(path=str(SHOTS / f'{A.browser}-{name}.png'))

    g = open_page()
    D = g.evaluate("""()=>({ledger,board,sectorBook,photos:Object.keys(newsPhotos),links:Object.keys(newsLinks),
      en:newsItems((e,v)=>e),vi:newsItems((e,v)=>v),ko:newsItems((e,v,k)=>k)})""")
    ids = [n['id'] for n in D['en']]
    cards = [json.JSONDecoder().raw_decode(SRC[m.end():])[0] for m in re.finditer(r'const metrics=(?=\{"macro")', SRC)]
    routes = ['home', 'metrics', *[f'map/{i}' for i in range(1, 6)], *[f'guide/{i}' for i in range(1, 6)], 'years', 'loans', 'compare', 'simulators', 'news', 'conclusion', 'sources']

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

    # ---------- Tin tức ----------
    with Case('Tin tức', f'{len(ids)} tin có đủ ngày, ảnh, nội dung và nguồn') as c:
        c.check(len(set(ids)) == len(ids), 'Có hai tin trùng mã'); imgs = [n['img'] for n in D['en']]
        c.check(len(set(imgs)) == len(imgs), 'Có hai tin dùng chung một ảnh')
        for e, v, h in zip(D['en'], D['vi'], D['ko']):
            c.check(e['img'] in D['photos'], f"{e['id']}: thiếu ảnh"); c.check(datetime.date.fromisoformat(e['date']) <= datetime.date.today() + datetime.timedelta(days=1), f"{e['id']}: ngày trong tương lai")
            for n, l in ((e, 'tiếng Anh'), (v, 'tiếng Việt'), (h, 'tiếng Hàn')): c.check(n['title'] and n['lead'] and n['body'], f"{n['id']}: thiếu nội dung {l}")
            c.check(e['title'] != v['title'], f"{e['id']}: tiêu đề chưa dịch"); c.check(re.search('[가-힣]', h['title'] or ''), f"{e['id']}: chưa có tiếng Hàn")
            keys = [k for part in e['body'] for k in (part[2] if len(part) > 2 and part[2] else [])]
            c.check(keys, f"{e['id']}: không có nguồn")
    with Case('Tin tức', 'Mọi ảnh đều mở được') as c:
        broken = g.evaluate("(async()=>{const b=[];for(const [k,v] of Object.entries(newsPhotos)){const i=new Image();i.src=v[0];try{await i.decode()}catch{b.push(k)}}return b})()")
        c.check(not broken, 'Ảnh hỏng: ' + ', '.join(broken))

    # ---------- Hiển thị ----------
    for lang, label in (('vi', 'tiếng Việt'), ('en', 'tiếng Anh'), ('ko', 'tiếng Hàn')):
        g = open_page(lang)
        with Case('Hiển thị', f'Mọi trang và mọi kỳ số liệu, {label}') as c:
            for r in routes:
                go(g, r); n = g.locator('#main [data-period]').count()
                c.check(len(g.inner_text('#main')) > 150, f'{r}: trang gần như trống')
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
    with Case('Điều kiện', 'Điện thoại: menu mở được và chuyển trang') as c:
        g = open_page('vi', 390, 844, has_touch=True); b = g.locator('#mobileMenu')
        c.check(b.count() == 1 and b.is_visible(), 'Không thấy nút menu')
        b.click(); g.wait_for_timeout(300); a = g.locator('#navigation a[href="#compare"]').first; c.check(a.is_visible(), 'Menu không mở'); a.click(); g.wait_for_timeout(300); c.check(g.url.endswith('#compare'), 'Bấm menu không chuyển trang'); g.context.close()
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
