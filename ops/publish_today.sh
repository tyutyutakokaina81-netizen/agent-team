#!/bin/bash
# 朝の公開ワンボタン（オーナーのMacで実行）。
#   git lock掃除 → main同期 → drafts/queue の本日記事を順に公開。
# 使い方:
#   bash ops/publish_today.sh            # 本日分を公開（ログイン済み前提）
#   bash ops/publish_today.sh --login    # 先にnoteログインしてから公開
#   bash ops/publish_today.sh --all      # 本日分に限らずキュー全部
#   bash ops/publish_today.sh --max 10   # 1回の上限を変える（既定30本）
#
# 2026-06-23 作成。今朝の不具合（zshグロブでlock消えない／未来日付誤選択／
# タイトル欄タイムアウトでクラッシュ）をまとめて回避するための定型スクリプト。
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

LOGIN=0
ALL=0
DUP=0
for a in "$@"; do
  case "$a" in
    --login) LOGIN=1 ;;
    --all)   ALL=1 ;;
    --dup)   DUP=1 ;;   # 題材トークン重複ゲートを無視（別切り口の別記事を出す時）。タイトル一致dedupは残るので既公開は自動スキップ
  esac
done
EXTRA=""
[ $DUP -eq 1 ] && EXTRA="--allow-topic-dup"

echo "== ① git lock 掃除（場所を問わず再帰削除・zsh安全）=="
find .git -name '*.lock' -print -delete 2>/dev/null || true
# 前回の未完マージ/リベースがあると checkout も詰まるので先に解消（Macはミラー＝origin/main が正）
git merge --abort  2>/dev/null || true
git rebase --abort 2>/dev/null || true

echo "== ② main 同期 =="
git fetch origin main && git checkout -B main origin/main || { echo "✗ git同期失敗。lockが残っていないか確認。"; exit 1; }

PUB="CDO/outputs/note_publisher/publish_to_note.py"
# ★Python3.14/PEP668対策：setup.shが作る専用venvがあれば自動でそれを使う（無ければsystem python3）
PYBIN="python3"; [ -x "$HOME/.note_venv/bin/python" ] && PYBIN="$HOME/.note_venv/bin/python"

if [ $LOGIN -eq 1 ] || [ ! -d "$HOME/.note_publisher_profile" ]; then
  echo "== ③ noteログイン（ブラウザが開きます。ログイン済みなら Enter）=="
  "$PYBIN" "$PUB" --login || { echo "✗ ログイン中断"; exit 1; }
fi

shopt -s nullglob
today="$(date +%Y-%m-%d)"
if [ $ALL -eq 1 ]; then
  files=(drafts/queue/*.md)
else
  files=(drafts/queue/${today}_*.md)
  if [ ${#files[@]} -eq 0 ]; then
    echo "本日(${today})のキュー記事なし → キュー全体を対象にします。"
    files=(drafts/queue/*.md)
  fi
fi

if [ ${#files[@]} -eq 0 ]; then
  echo "公開対象がありません（drafts/queue 空）。"; exit 0
fi

# ★★2026-12-07 追加: **1回の実行で公開する本数に上限を付ける。**
#   12-06 の朝に 45本を続けて流したところ、**37本目から先の15本がすべて読者に見えていない**
#   （ops/public_status.tsv で GONE）。1〜36本目は全部 PUBLIC で、**切れ目が本数ちょうどにある。**
#   ・サムネの有無は関係なかった（24本目と26本目はサムネありで PUBLIC、38本目はサムネなしで GONE）。
#   ・同じ日の夜に 7本流したぶんは全部 PUBLIC ＝**1日の上限ではなく、1回の実行の上限**。
#   ・publisher は「投稿するを押した」ことを成功として台帳に書くので、**押せたのに公開されていない**
#     状態を自分では気づけない（repo の「実機検証なき修正済み宣言禁止」と同じ型）。
#   → **30本で打ち切る。** 残りは次の便に回る（キューに残るので消えない）。
#   上限を変えるとき: bash ops/publish_today.sh --max 10
MAXN=30
prev=""
for a in "$@"; do
  case "$prev" in --max) MAXN="$a" ;; esac
  prev="$a"
done

ok=0; ng=0
for f in "${files[@]}"; do
  if [ $((ok+ng)) -ge "$MAXN" ]; then
    echo ""
    echo "== 上限 ${MAXN}本に達したので、ここで止めます =="
    echo "   残り $(( ${#files[@]} - ok - ng ))本はキューに残っています。次の便で出ます。"
    echo "   （37本目から先が公開されない事象が 12-06 に起きたための安全弁です）"
    break
  fi
  echo ""; echo "========== 公開: $(basename "$f") =========="
  # ★2026-10-21 追加: **同じ記事が3回公開された**のを止める。
  #   八戸せんべい汁が 10-14 `n8f9a9e90ea57` / 10-15 `n26bb822c8847` / 10-21 `n71ca68cce9a8` と3本出た。
  #   原因は、公開後の queue→published の move と registry への追記が**毎回巻き戻されていた**こと。
  #   note 側の重複ゲートは「note検索でヒットなし」で通すので、**前日の記事は拾えない**＝止められない。
  #   ここは**手元のファイルだけ**で判定する＝検索にもネットにも依存しない。
  if [ -f "drafts/published/$(basename "$f")" ]; then
    echo "  skip(既公開): drafts/published に同名がある。二重公開を防ぐためキューから外す"
    git mv "$f" "drafts/published/$(basename "$f")" 2>/dev/null || mv -f "$f" "drafts/published/$(basename "$f")"
    continue
  fi
  if "$PYBIN" "$PUB" --text-only $EXTRA --article "$f"; then
    ok=$((ok+1))
    mkdir -p drafts/published
    git mv "$f" "drafts/published/$(basename "$f")" 2>/dev/null || mv "$f" "drafts/published/$(basename "$f")"
  else
    ng=$((ng+1))
    echo "  ⚠️  この記事は公開できませんでした（キューに残します）。"
  fi
  sleep 4
done

echo ""; echo "=== 結果: 公開 ${ok} 件 / 失敗 ${ng} 件 ==="
if [ $ok -ge 10 ]; then
  echo ""
  echo "⚠️  まとめて出したので、**読者に見えているか**を必ず確かめてください:"
  echo "      bash ops/check_public.sh"
  echo "   （押せたのに公開されていない、という状態は publisher 側では分かりません）"
fi
if [ $ok -gt 0 ]; then
  git add -A
  git -c user.email=noreply@anthropic.com -c user.name=Claude commit -q -m "publish: 本日分 ${ok}件をqueue→publishedへ移動 (${today})" || true
  # ★2026-09-25 修正: ここは **同じ push を4回繰り返すだけ**で、間に取得を挟んでいなかった。
  #   サムネの Action は run_requests/CMO の push ごとに main へコミットするので、
  #   その直後は必ず non-fast-forward になり、**4回とも同じ理由で失敗する**（実測: 2026-09-22）。
  #   しかも失敗しても終了コードは 0 なので、画面上は成功に見える。
  #   **取得してから押し直す**。最後まで駄目なら、その旨をはっきり出す。
  pushed=0
  for i in 1 2 3 4; do
    if git push origin main; then pushed=1; break; fi
    echo "push 失敗（${i}回目）→ main を取得し直して再試行"
    git pull --rebase --autostash origin main || true
    sleep $((2**i))
  done
  if [ "${pushed}" != "1" ]; then
    echo "::error::公開は成功しましたが **push できませんでした**。"
    echo "   台帳(published_registry.json)とキューの移動が手元にしか残っていません。"
    echo "   この画面を Claude に貼ってください。"
  fi
fi
echo "=== 完了 ==="
