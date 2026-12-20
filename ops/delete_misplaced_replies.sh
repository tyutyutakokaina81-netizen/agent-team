#!/bin/bash
# もやしの記事で取り違えて付いた返信2件を消す（2026-12-20・オーナー了承「はい」）。オーナーの Mac で1回だけ打つ。
#   対象＝fit_sage5978 さんのコメント（nca5f355929367）の下に付いた、刻空さん宛ての返信
#         ncc0a8ab0ac9a0（12-18）と ncb8808182691c（12-19）。12-17 の本来の返信（nc14f15aece18a）は消さない。
#   自分の書き込みで、本文が「いつも読んでくださって」で始まるものだけを消す（delete_my_reply.py が確かめる）。
set -u
cd "$(dirname "$0")/.."
. "$(dirname "$0")/_pybin.sh"
: "${PYBIN:=python3}"
mkdir -p ops/logs
TS="$(date +%Y-%m-%d_%H%M%S)"; LOG="ops/logs/delete_misplaced_replies_${TS}.log"
exec > >(tee -a "$LOG") 2>&1
echo "=== ① main に合わせる ==="
git merge --abort 2>/dev/null; git rebase --abort 2>/dev/null
git fetch -q origin main && git checkout -q -f -B main origin/main && git status -sb | head -1
echo "=== ② 取り違えた返信2件を消す ==="
"$PYBIN" CDO/outputs/note_publisher/delete_my_reply.py --note n50cf6078d560 --parent nca5f355929367 \
  --ids ncc0a8ab0ac9a0,ncb8808182691c --expect "いつも読んでくださって" --go
echo "=== ③ 記録を push ==="
git add -f "$LOG" ops/comments/_debug/delete_* 2>/dev/null
git commit -q -m "delete_misplaced_replies: もやしの取り違え返信を削除 (${TS})" 2>/dev/null
git pull --no-rebase --no-edit -X ours -q origin main 2>/dev/null || git merge --abort 2>/dev/null
git push -q origin main && echo "（結果を code に送りました）"
echo "=== 完了 ==="
