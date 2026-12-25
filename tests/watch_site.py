#!/usr/bin/env python3
"""So trang đang chạy với các bản đã lưu trong repo.  watch_site.py https://USER.github.io/REPO/ canh-bao.md
Khi có chuyện, ghi nội dung cảnh báo vào file và in tiêu đề vào GITHUB_OUTPUT."""
import datetime, hashlib, os, pathlib, subprocess, sys, time, urllib.error, urllib.request
url, out = sys.argv[1], pathlib.Path(sys.argv[2]); wait = float(os.environ.get('WATCH_WAIT', 60))
git = lambda *a: subprocess.run(['git', *a], capture_output=True, check=True).stdout
closed = os.environ.get('TRANG_THAI') == 'dong'  # công tắc đóng/mở web


def saved(name):
    found = {}
    for c in git('log', '-40', '--format=%H', '--', name).decode().split():
        try: found.setdefault(hashlib.sha256(git('show', f'{c}:{name}')).hexdigest(), c[:7])
        except subprocess.CalledProcessError: pass  # lần lưu đó đã xóa file
    return found


site, notice = saved('index.html'), saved('tests/dong-cua.html')
known = notice if closed else site


def look():
    try:
        q = urllib.request.Request(f'{url}?canhgac={int(time.time())}', headers={'User-Agent': 'FinMap watch', 'Cache-Control': 'no-cache'})
        with urllib.request.urlopen(q, timeout=40) as r: return r.status, r.read(), r.geturl()
    except urllib.error.HTTPError as e: return e.code, b'', url
    except Exception as e: return type(e).__name__, b'', url


def alarm(title, text):
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=7))).strftime('%H:%M ngày %d/%m/%Y')
    out.write_text(f'Lúc {now} (giờ Việt Nam), trang {url}\n\n{text}\n', encoding='utf8'); print('CẢNH BÁO:', title); print(text)
    if os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf8') as f: f.write(f'title={title}\n')
    sys.exit(0)


for turn in range(3):  # thử lại để tránh báo nhầm lúc mạng chập chờn hoặc đang đăng bản mới
    code, page, final = look(); mark = hashlib.sha256(page).hexdigest()
    if code == 200 and mark in known: print('Bình thường, đúng bản', known[mark], '(đang tạm đóng)' if closed else ''); sys.exit(0)
    if turn < 2: time.sleep(wait)
if code != 200:
    alarm('Cảnh báo: không mở được trang FinMap', f'Đã thử 3 lần, kết quả: `{code}`.\n\n- Xem GitHub có sự cố không: https://www.githubstatus.com\n- Xem Settings → Pages còn bật không.\n- `429` nghĩa là đang có quá nhiều lượt truy cập.')
if closed and mark in site:
    alarm('Cảnh báo: đã có lệnh đóng web nhưng trang vẫn đang hiện', 'Công tắc đang ở trạng thái đóng, nhưng người xem vẫn thấy website.\n\n- Chạy lại lệnh `3-DONG-WEB`.\n- Nếu vẫn chưa được: Settings → Pages → Unpublish site.')
if mark in notice:
    alarm('Cảnh báo: website đang tạm đóng dù công tắc ở trạng thái mở', 'Người xem đang thấy thông báo tạm đóng.\n\n- Nếu bạn muốn mở: chạy lại lệnh `4-MO-WEB`.\n- **Nếu không phải bạn đóng:** đổi mật khẩu GitHub và xem lại Settings → Collaborators.')
alarm('Cảnh báo an ninh: trang FinMap khác với bản trong repo',
      f'Nội dung đang hiện không trùng với bản nào đã lưu trong repo. Có thể trang đã bị thay hoặc bị chuyển hướng.\n\n- Địa chỉ nhận được: `{final}`\n- Dấu vân tay: `{mark[:16]}`\n\n**Nên làm ngay:**\n1. Đổi mật khẩu GitHub, bật xác thực hai lớp.\n2. Vào Settings của tài khoản → Sessions, đăng xuất thiết bị lạ.\n3. Xem Settings → Collaborators và Settings → Pages của repo.\n4. Tải lại `index.html` đúng.')
