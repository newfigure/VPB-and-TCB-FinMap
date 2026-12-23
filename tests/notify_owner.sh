#!/usr/bin/env bash
# Mở một Issue giao cho chủ repo. GitHub sẽ gửi email về Issue đó.
# Cách dùng: notify_owner.sh "Tiêu đề" file-noi-dung.md     (cần GH_TOKEN, GH_REPO, OWNER)
set -euo pipefail
title="$1"; body="$2"
open=$(gh issue list --state open --limit 100 --json title --jq '.[].title')
if grep -qxF -- "$title" <<<"$open"; then
  echo "Đã có cảnh báo này và chưa đóng, không gửi lại."; exit 0
fi
printf '\n\n@%s Xử lý xong thì đóng Issue này, để lần sau còn báo lại.\n' "$OWNER" >> "$body"
gh issue create --title "$title" --body-file "$body" --assignee "$OWNER" || gh issue create --title "$title" --body-file "$body"
