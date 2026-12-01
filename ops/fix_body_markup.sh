#!/bin/bash
# ops/fix_body_markup.sh — 公開済み記事の本文から ★/⚠️/過剰な太字を外す（owner の Mac で実行）
#
#   bash ops/fix_body_markup.sh            # ①1本だけ試す（既定。安全）
#   bash ops/fix_body_markup.sh --all      # TODO を全部やる
#   bash ops/fix_body_markup.sh --only n24009d30d300
#
# なぜ要るのか（2026-11-29・オーナー指摘「記事の文章が読みづらい／修正して欲しい」）:
#   数えたら **11月の記事は本文の行の 49%（最新は 78%）が ★ で始まり、84% が太字**だった。
#   5月〜10月26日の410本は 0% で、**2026-10-27 から code が持ち込んだ癖**。
#   ★ は code が自分用に使っていた強調の段階で、**読者には意味が伝わらない。**
#   md は `python3 ops/clean_body_markup.py --go` で直したので、ここで note 側を差し替える。
#
# 中身は `CDO/outputs/note_publisher/update_article.py`（押すのは「更新する」だけ・
# 差し替える前の本文をファイルに保存する・下書きへ戻した記事は弾く）。
set -u
cd "$(dirname "$0")/.." || exit 1
. "$(dirname "$0")/_pybin.sh"
TS="$(date +%Y-%m-%d_%H%M%S)"
LOG="ops/logs/body_markup_${TS}.log"
TODO="ops/body_markup_todo.tsv"
mkdir -p ops/logs
[ -f "$TODO" ] || { echo "✗ $TODO が無い"; exit 1; }

echo "== 最新を取得 =="
git pull --rebase --autostash || echo "⚠️ git pull に失敗。ローカルのまま続行します"

MODE="one"; ONLY=""
# 2026-12-01: ここも fix_header_images.sh と同じ壊れ方をしていた。
#   `sed 's/[^A-Za-z0-9_=-]*$//'` は **末尾の日本語を全部落とす**ので、説明文つきで貼られると
#   別の語に化けて n* に当たり、**ありもしない note id で「対象なし」になって黙って終わる**。
#   こちらは落ちずに成功したように見えるぶん、header 側より質が悪い。
#   ①`#` 以降は読まない ②知らない引数は黙って無視せず、ここで止める。
for a in "$@"; do
  case "$a" in '#'*) break ;; esac
  a="${a%"${a##*[!]\)\"\'\`,.;:]}"}"
  case "$a" in
    --all)  MODE="all" ;;
    --only) MODE="only" ;;
    n[0-9a-f]*) ONLY="$a"; MODE="only" ;;
    "") : ;;
    *)
      echo "⚠️ 知らない引数です: 「$a」"
      echo "   使えるのは --all / --only <note id> だけです。"
      echo "   コマンドのうしろに説明文を貼っていませんか。コマンドだけを貼ってください:"
      echo "     bash ops/fix_body_markup.sh --all"
      echo "   （何も直さずに終わります）"
      exit 2
      ;;
  esac
done

{
  echo "### 本文の記号外し ${TS}  mode=${MODE} ${ONLY}"
  N=0
  while IFS=$'\t' read -r NID MD ST; do
    case "$NID" in ''|\#*) continue ;; esac
    [ "$ST" = "DONE" ] && continue
    [ -n "$ONLY" ] && [ "$NID" != "$ONLY" ] && continue
    [ -f "$MD" ] || { echo "skip(mdが無い): $NID $MD"; continue; }
    echo; echo "--- $NID  $MD ---"
    if "$PYBIN" CDO/outputs/note_publisher/update_article.py "$NID" "$MD" --go; then
      # 成功した行だけ DONE に書き換える（途中で止まっても、やった分は残る）
      "$PYBIN" - "$TODO" "$NID" <<'PY'
import sys
p,nid=sys.argv[1],sys.argv[2]
ls=open(p,encoding="utf-8").read().split("\n")
for i,l in enumerate(ls):
    c=l.split("\t")
    if len(c)>=3 and c[0]==nid: ls[i]=f"{c[0]}\t{c[1]}\tDONE"
open(p,"w",encoding="utf-8").write("\n".join(ls))
PY
      N=$((N+1))
    else
      echo "⚠️ 失敗: $NID（ここで止めずに次へ）"
    fi
    [ "$MODE" = "one" ] && { echo; echo "（既定は1本だけ。続けるなら --all）"; break; }
  done < "$TODO"
  echo; echo "差し替えた本数: $N"
} 2>&1 | tee "$LOG"

echo
echo "== 結果を code に渡す（commit & push）=="
git add -A ops/logs "$TODO" 2>/dev/null
if git diff --cached --quiet; then
  echo "（変更なし）"
else
  git commit -q -m "owner: 本文の記号外し ${TS}" && echo "commit した"
  BR="$(git rev-parse --abbrev-ref HEAD)"
  if [ "$BR" = "HEAD" ]; then
    echo "⚠️ ブランチから外れているので push しません。git switch main で戻してから、もう一度。"
  else
    for i in 1 2 3 4; do git push -u origin "$BR" && break; echo "push 失敗、$((2**i))秒待って再試行"; sleep $((2**i)); done
  fi
fi
echo
echo "ログ: ${LOG}"
