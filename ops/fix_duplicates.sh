#!/bin/bash
# 重複して公開された記事を片付ける（2026-12-16）。オーナーの Mac で1回だけ打つ。
#   ① Mac のリポジトリを直す（途中で止まったリベース・外れたブランチ）＝ main に戻す
#   ② 同じタイトルの公開記事を探し、記録のある1本を残して、余りを「下書きに戻す」（削除はしない）
#   ③ 結果を push する
set -u
cd "$(dirname "$0")/.."
. "$(dirname "$0")/_pybin.sh"
: "${PYBIN:=python3}"
mkdir -p ops/logs
TS="$(date +%Y-%m-%d_%H%M%S)"; LOG="ops/logs/fix_duplicates_${TS}.log"
exec > >(tee -a "$LOG") 2>&1
echo "=== ① リポジトリを main に戻す ==="
git merge --abort 2>/dev/null; git rebase --abort 2>/dev/null
rm -rf .git/rebase-merge .git/rebase-apply
git fetch origin main && git checkout -f -B main origin/main && git status -sb | head -1
echo "=== ② 重複した公開記事を探して、余りを下書きに戻す ==="
"$PYBIN" CDO/outputs/note_publisher/_cowork_find_duplicates.py --go
echo "=== ③ 記録を push ==="
git add -f "$LOG" ops/intentional_drafts.tsv 2>/dev/null
git commit -q -m "fix_duplicates: 重複公開の余りを下書きへ (${TS})" 2>/dev/null
git pull --no-rebase --no-edit -X ours -q origin main 2>/dev/null || git merge --abort 2>/dev/null
git push -q origin main && echo "（結果を code に送りました）"
echo "=== 完了 ==="
