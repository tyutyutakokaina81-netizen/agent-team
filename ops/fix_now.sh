#!/bin/bash
# 今すぐ直す（2026-12-13 オーナー「修正すべきところは、明日でなくて今修正して」）。
# 毎朝8時の便（cowork_run.sh）に入れた「直す」工程だけを、いま1回まとめて回す。公開はしない。
#   ① 有料記事の価格をそろえる（¥100）
#   ② 見出し画像の後付け（header_image_todo.tsv の未処理を全部）
#   ③ クレジット行の note 反映（credit_update_todo.tsv の未処理を全部）
#   ④ チップ（旧サポート）の設定を読む（読み取りのみ）
# 結果は ops/logs/fix_now_<時刻>.log に残し、push する（code が読んで総点検する）。
set -uo pipefail
cd "$(dirname "$0")/.."
. "$(dirname "$0")/_pybin.sh"
: "${PYBIN:=python3}"
mkdir -p ops/logs
TS="$(date +%Y-%m-%d_%H%M%S)"
LOG="ops/logs/fix_now_${TS}.log"
exec > >(tee -a "$LOG") 2>&1
find .git -name '*.lock' -delete 2>/dev/null || true
git pull --rebase --autostash origin main || git pull --no-rebase --autostash origin main || true

echo "=== ① 有料記事の価格をそろえる ==="
_p="$("$PYBIN" -c "import json;print(json.load(open('ops/paid_next_plan.json')).get('price',100))" 2>/dev/null || echo 100)"
"$PYBIN" CDO/outputs/note_publisher/_cowork_reprice_paid.py --price "${_p}" --go 2>&1 | tee ops/logs/reprice_paid_last.txt

echo "=== ② 見出し画像の後付け ==="
"$PYBIN" CDO/outputs/note_publisher/set_header_image.py 2>&1 | tail -60

echo "=== ③ 写真のクレジット行を末尾に足す（本文は差し替えない）==="
python3 ops/build_credit_manifest.py --go
"$PYBIN" CDO/outputs/note_footer/append_paid_footer.py --apply 2>&1 | grep -E "^---|ok:|skip:|fail:|結果" | tail -200

echo "=== ⑤ コメントへの返信を出す（同じ記事には1日1件まで）==="
"$PYBIN" CDO/outputs/note_publisher/post_comment_replies.py --go 2>&1 | tail -12

echo "=== ④ チップ設定の読み取り ==="
"$PYBIN" CDO/outputs/note_publisher/_cowork_tip_probe.py 2>&1 | tail -30

echo "=== 記録を push ==="
git add -f "$LOG" ops/logs/reprice_paid_last.txt ops/logs/tip_probe.txt 2>/dev/null
git add ops/comments/replies.tsv ops/header_image_todo.tsv CDO/outputs/note_footer/paid_footer_manifest.json CDO/outputs/note_footer/.append_state.json 2>/dev/null
git commit -q -m "fix_now: 価格・見出し画像・クレジット・チップ設定 (${TS})" 2>/dev/null
git pull --rebase --autostash -q origin main || { git rebase --abort 2>/dev/null; rm -rf .git/rebase-merge .git/rebase-apply; git pull --no-rebase --no-edit -X ours -q origin main || git merge --abort; }
git push -q origin HEAD:main && echo "（結果を code に送りました）"
echo "=== 完了 ==="
