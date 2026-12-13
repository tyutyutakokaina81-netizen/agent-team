#!/bin/bash
# ops/publish_drafts_now.sh — 「公開したはずなのに note 上は下書き」の記事を、今すぐ全部公開する（オーナーの Mac で実行）。
# 2026-12-13 オーナー指示「未公開の記事を公開して」。
# 毎朝の便（cowork_run.sh）は1日5本ずつしか回さないので、溜まった分を一度に片づけるための道具。
# 中身は毎朝の便と同じ安全ガード付きの _cowork_publish_draft.py（一覧にある記事だけ・タイトル一致・
# 下書きと確定したときだけ『投稿する』を押す）。既に読者に見えている記事は DONE にして飛ばす。
set -u
cd "$HOME/agent-team-run" || { echo "✗ ~/agent-team-run が見つかりません"; exit 1; }
git stash -q 2>/dev/null || true
git pull -q --rebase origin main || git pull -q origin main
git stash pop -q 2>/dev/null || true
. ops/_pybin.sh 2>/dev/null || PYBIN=python3
: "${PYBIN:=python3}"
TS=$(date +%Y-%m-%d_%H%M%S)
LOG="ops/logs/publish_drafts_now_${TS}.log"
ok=0; ng=0
{
for nid in $(grep -v '^#\|^DONE\|^note_id\|^$' ops/public_fix_todo.tsv | cut -f1); do
  out="$("$PYBIN" CDO/outputs/note_publisher/_cowork_publish_draft.py "$nid" --go 2>&1)"
  echo "$out" | tail -4
  if echo "$out" | grep -qE '既に読者に見えている|→ PUBLISHED'; then
    sed -i.bak "s/^${nid}	/DONE	${nid}	/" ops/public_fix_todo.tsv && rm -f ops/public_fix_todo.tsv.bak
  fi
  if echo "$out" | grep -qE '投稿するを押した|既に読者に見えている'; then ok=$((ok+1)); else ng=$((ng+1)); fi
done
echo "=== 結果: 公開/確認 ${ok} 本・未処理 ${ng} 本 ==="
} 2>&1 | tee "$LOG"
git add "$LOG" ops/public_fix_todo.tsv CDO/outputs/note_publisher/published_registry.json 2>/dev/null
git commit -q -m "owner: 下書きのままだった記事の公開 ${TS}" 2>/dev/null
for i in 1 2 3; do git push -q origin HEAD:main 2>/dev/null && break; git pull -q --rebase --autostash origin main 2>/dev/null; done
echo "（結果を code に送りました）"
