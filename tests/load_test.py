#!/usr/bin/env python3
"""Giả lập nhiều người mở website cùng một lúc.

  python tests/load_test.py --local index.html --users 75       thử trên máy này
  python tests/load_test.py https://USER.github.io/REPO/ --users 75    thử trang thật của bạn

Chỉ dùng với website của chính bạn. Tối đa 200 người và 5 đợt, để không bị xem là tấn công.
"""
import argparse, gzip, http.server, os, pathlib, sys, threading, time, urllib.error, urllib.request
p = argparse.ArgumentParser(); p.add_argument('url', nargs='?'); p.add_argument('--local'); p.add_argument('--users', type=int, default=75); p.add_argument('--waves', type=int, default=1)
a = p.parse_args()
if bool(a.url) == bool(a.local): sys.exit('Cho biết địa chỉ website, hoặc --local index.html')
if not (1 <= a.users <= 200 and 1 <= a.waves <= 5): sys.exit('Tối đa 200 người và 5 đợt')
if a.local:
    data = pathlib.Path(a.local).read_bytes(); packed = gzip.compress(data, 6)
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200); self.send_header('Content-Type', 'text/html; charset=utf-8'); self.send_header('Content-Encoding', 'gzip'); self.send_header('Content-Length', str(len(packed))); self.end_headers(); self.wfile.write(packed)
        def log_message(self, *x): pass
    class S(http.server.ThreadingHTTPServer): request_queue_size = 256
    srv = S(('127.0.0.1', 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start(); a.url = f'http://127.0.0.1:{srv.server_port}/'
done, lock, bad = [], threading.Lock(), 0


def visit(gate):
    gate.wait(); t = time.time(); code, size, whole = 'lỗi', 0, False
    try:
        q = urllib.request.Request(a.url, headers={'Accept-Encoding': 'gzip', 'User-Agent': 'FinMap load test', 'Cache-Control': 'no-cache'})
        with urllib.request.urlopen(q, timeout=60) as r:
            raw = r.read(); code, size = r.status, len(raw)
            page = gzip.decompress(raw) if r.headers.get('Content-Encoding') == 'gzip' else raw
            whole = page.rstrip().endswith(b'</html>')
    except urllib.error.HTTPError as e: code = e.code
    except Exception as e: code = type(e).__name__
    with lock: done.append((time.time() - t, code, size, whole))


for w in range(a.waves):
    gate = threading.Barrier(a.users); crowd = [threading.Thread(target=visit, args=(gate,)) for _ in range(a.users)]
    [t.start() for t in crowd]; [t.join() for t in crowd]
    if w + 1 < a.waves: time.sleep(5)
good = sorted(x[0] for x in done if x[1] == 200 and x[3]); total = len(done); mb = max((x[2] for x in done), default=0) / 1e6
at = lambda q: good[min(len(good) - 1, int(len(good) * q))] if good else 0
codes = {str(c): sum(1 for x in done if x[1] == c) for c in {x[1] for x in done}}
text = f"""## Thử tải: {a.users} người mở cùng lúc, {a.waves} đợt

| | Kết quả |
|---|---|
| Nhận đủ trang | {len(good)}/{total} |
| Mã trả lời | {codes} |
| Một nửa số người chờ | dưới {at(.5):.2f} giây |
| 95% số người chờ | dưới {at(.95):.2f} giây |
| Lâu nhất | {good[-1] if good else 0:.2f} giây |
| Dung lượng mỗi lượt mở | {mb:.2f} MB |
"""
print(text)
if os.environ.get('GITHUB_STEP_SUMMARY'): open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf8').write(text)
sys.exit(len(good) < total * .99)
