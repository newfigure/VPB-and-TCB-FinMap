#!/usr/bin/env python3
"""Chặn file riêng tư và khóa bí mật (API key, mật khẩu, token) trước khi đăng.

  check_secrets.py                   xem các file đang có trong repo
  check_secrets.py --range CU MOI    xem cả từng lần lưu, để bắt file đã thêm rồi xóa

Kết quả không in ra nội dung của khóa, vì nhật ký trên GitHub ai cũng đọc được.
"""
import re, subprocess, sys
# Chỉ những file sau được nằm trong repo. File khác bị xem là riêng tư.
ALLOWED = re.compile(r'(index\.html|\.gitignore|README\.md|LICENSE|CNAME|robots\.txt|sitemap\.xml|google[0-9a-f]+\.html|photos/[A-Z]{3}-(1280|2560|front)\.webp|tests/[\w-]+\.(py|sh|txt|html)|\.github/workflows/[\w-]+\.yml)')
KEYS = {
    'khóa GitHub': r'gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,}',
    'khóa Anthropic hoặc OpenAI': r'sk-(?:ant-|proj-)?[A-Za-z0-9_-]{32,}',
    'khóa Google': r'AIza[A-Za-z0-9_-]{35}',
    'khóa AWS': r'AKIA[A-Z0-9]{16}',
    'khóa Slack': r'xox[abprs]-[A-Za-z0-9-]{20,}',
    'khóa riêng': r'-----BEGIN [A-Z ]*PRIVATE KEY-----',
}
KEYS = {name: re.compile(r'(?<![A-Za-z0-9])(?:' + x + ')') for name, x in KEYS.items()}
PICTURE = re.compile(r'base64,[A-Za-z0-9+/=]+')  # ảnh và phông chữ nhúng, không phải khóa


def git(*a): return subprocess.run(['git', '-c', 'core.quotepath=off', *a], capture_output=True, check=True).stdout
def names(raw): return [n for n in raw.decode('utf8', 'replace').split('\0') if n]


def look(ref, name):
    if not ALLOWED.fullmatch(name): return ['file riêng tư, không được có trong repo']
    text = PICTURE.sub(lambda m: '', git('show', f'{ref}:{name}').decode('utf8', 'replace'))
    return [f'có {kind}, dòng {text.count(chr(10), 0, m.start()) + 1}' for kind, x in KEYS.items() for m in x.finditer(text)]


found = {}
for n in names(git('ls-tree', '-r', '-z', '--name-only', 'HEAD')):
    for why in look('HEAD', n): found[(n, why)] = 'đang có trong repo'
if '--range' in sys.argv:
    old, new = sys.argv[sys.argv.index('--range') + 1:][:2]
    try: commits = git('rev-list', new, '^' + old).decode().split()
    except subprocess.CalledProcessError: commits = git('rev-list', '-1', new).decode().split()  # nhánh mới, hoặc lịch sử bị ghi đè
    for c in commits:
        for n in names(git('diff-tree', '--root', '--no-commit-id', '-r', '-z', '--name-only', '--diff-filter=d', c)):
            for why in look(c, n): found.setdefault((n, why), f'nằm trong lần lưu {c[:7]}')
for (n, why), where in sorted(found.items()): print(f'- `{n}`: {why} ({where})')
if found: sys.exit(1)
print('Không thấy file riêng tư hay khóa bí mật.')
