#!/bin/bash
# cowork 配信デーモン — オーナーのMacで実行（手動 or launchd/cron）。
# code が物理的にできない「note公開」を自動化し、★確認作業も自動化★する：
#   現ブランチを pull → キュー公開 → 全出力をログ保存 → 結果を outbox 報告 → commit & push。
# これにより、オーナーがコンソールを目視して貼り付けなくても、
# code が repo の ops/logs/ と ops/outbox/ を読んで結果を確認できる。
set -uo pipefail
cd "$(dirname "$0")/.."
. "$(dirname "$0")/_pybin.sh"   # ブラウザを開くものは playwright 入りの python で動かす

# ---- 1工程の時間上限（★2026-11-06 追加） ----------------------------------
# なぜ: 11-06 の便は paid-footer まで進んだあと **1時間以上どこかで止まり**、
#   後ろに並んでいる4工程（自動返信／フォロワー／公開確認／積み残し）が
#   **1つも動かなかった**。英語の未反映63本は最後の工程でしか減らないので、
#   前のどれかが固まると **毎日きっちり0本しか進まない**。
#   前日は同じ区間が20分で終わっている＝止まるのは異常で、待っても終わらない。
#   mac には timeout が無い（coreutils 未導入）ので perl の alarm で代替する。
_limit() {            # _limit <秒> <コマンド...>
  local _s="$1"; shift
  if command -v timeout >/dev/null 2>&1; then timeout -k 10 "$_s" "$@"; return $?; fi
  if command -v gtimeout >/dev/null 2>&1; then gtimeout -k 10 "$_s" "$@"; return $?; fi
  # exec したあとも alarm は生き残り、**子が SIGALRM で死ぬ＝rc=142**。
  # （$SIG{ALRM} ハンドラは exec で消えるので呼ばれない。実測して分かった）
  # 判定を1か所にするため 124 に揃える。
  perl -e 'alarm shift; exec @ARGV' "$_s" "$@"
  local _r=$?
  [ "$_r" = "142" ] && _r=124
  return $_r
}
_limit_note() {       # 打ち切ったことを**ログに必ず残す**（黙って飛ばすと原因が消える）
  local _rc="$1" _name="$2" _s="$3"
  if [ "$_rc" = "124" ] || [ "$_rc" = "137" ] || [ "$_rc" = "142" ]; then
    echo "⚠️ ${_name} を ${_s}秒で打ち切った（固まっていた）。後続の工程は続ける"
  fi
}

BR="$(git rev-parse --abbrev-ref HEAD)"
# ★2026-12-16: push に失敗したときの取り直し。従来は `git pull --rebase ... || true` だけで、
#   **衝突するとリベースが途中のまま残り、以後の push が全部失敗**していた（12-13 夜〜16）。
#   衝突したらリベースをやめて、手元の記録（ログ・台帳）を優先するマージに切り替える。
_sync() {
  git pull --rebase --autostash origin "$BR" && return 0
  git rebase --abort 2>/dev/null || true
  rm -rf .git/rebase-merge .git/rebase-apply 2>/dev/null || true
  git pull --no-rebase --no-edit -X ours origin "$BR" && return 0
  git merge --abort 2>/dev/null || true
  return 1
}
mkdir -p ops/logs
TS="$(date +%Y-%m-%d_%H%M%S)"
LOG="ops/logs/publish_${TS}.log"

# 全標準出力/エラーをログにも複製（確認作業の自動化の中核）
exec > >(tee -a "$LOG") 2>&1

echo "=== publish run ${TS} (branch=${BR}) ==="
# ★自身のハッシュを pull の前に控える。bash は実行中のスクリプトをバイト位置で読み進めるため、
#   pull でこのファイル自体が書き換わると**途中から別の内容を実行してしまう**。
#   code がこのスクリプトを更新した日に限って壊れる、という再現しにくい事故になるので、
#   自己更新を検知したら1回だけ exec で再実行する（COWORK_RUN_REEXEC でループを防ぐ）。
_selfhash() { md5sum ops/cowork_run.sh 2>/dev/null | cut -d' ' -f1 || md5 -q ops/cowork_run.sh 2>/dev/null; }
_before="$(_selfhash)"

# 自己修復: 前回の未完マージ/リベースや残骸ロックがあると git 同期が全部詰まるので先に解消
find .git -name '*.lock' -delete 2>/dev/null || true
git merge --abort  2>/dev/null || true
git rebase --abort 2>/dev/null || true
# ★2026-12-16: 12-13 夜に fix_now.sh の最後の pull --rebase が衝突し、**リベースが途中のまま**残った。
#   `git rebase --abort` が効かず（rebase-merge ディレクトリだけが残る型）、ブランチも外れたまま（BR=HEAD）で、
#   12-14〜16 の便は**公開はできても push が毎回失敗**＝公開済みの記録が消え、翌朝また同じ記事を公開していた。
#   残骸を消し、ブランチを main に戻してから同期する（手元の未 push の記録は捨てる＝Mac はミラー。
#   公開の二重化は publish_to_note / publish_paid_note の『公開記事一覧』ゲートで止める）。
rm -rf .git/rebase-merge .git/rebase-apply 2>/dev/null || true
if [ "$BR" = "HEAD" ] || [ -z "$BR" ]; then
  echo "⚠️ ブランチが外れていた（detached HEAD）→ main に戻す"
  BR=main
  git fetch origin main && git checkout -f -B main origin/main
fi
git pull --rebase --autostash origin "$BR" || git pull --no-rebase --autostash origin "$BR" || { echo "⚠️ pull失敗→origin/${BR}へ強制同期(Macはミラー)"; git fetch origin "$BR" && git reset --hard "origin/${BR}"; }

if [ "${COWORK_RUN_REEXEC:-0}" != "1" ] && [ "$(_selfhash)" != "$_before" ]; then
  echo "== このスクリプト自身が pull で更新された → 安全のため再実行します =="
  export COWORK_RUN_REEXEC=1
  exec bash ops/cowork_run.sh "$@"
fi

PUB="CDO/outputs/note_publisher/publish_to_note.py"
# ★Python3.14/PEP668対策：setup.shが作る専用venvがあれば自動でそれを使う
# PYBIN は先頭の ops/_pybin.sh が決めている（playwright が import できる python を選ぶ）。
# ★2026-10-08: ここに同じ定義が二重にあり、**venv の有無しか見ていなかった**ので、
#   venv があっても playwright が入っていなければ気づけなかった。_pybin.sh に一本化する。
: "${PYBIN:=python3}"
shopt -s nullglob
published=0
failed=0
ok_list=""
fail_list=""
thumb_fail=0
thumb_err=0
tag_err=0
tag_zero=0
login_fail=0
fail_reasons=""

NEWIDS="ops/logs/new_ids_${TS}.tsv"; : > "$NEWIDS"
for f in drafts/queue/*.md; do
  name="$(basename "$f")"
  echo "--- 公開試行: ${name} ---"
  # ★2026-10-21 追加: **同じ記事が3回公開された**のを止める。
  #   八戸せんべい汁が 10-14 `n8f9a9e90ea57` / 10-15 `n26bb822c8847` / 10-21 `n71ca68cce9a8` と3本出た。
  #   原因は、公開後の queue→published の move と registry への追記が**毎回巻き戻されていた**こと。
  #   note 側の重複ゲートは「note検索でヒットなし」で通すので、**前日の記事は拾えない**＝止められない。
  #   ここは**手元のファイルだけ**で判定する＝検索にもネットにも依存しない。
  if [ -f "drafts/published/${name}" ]; then
    echo "  skip(既公開): drafts/published に同名がある。二重公開を防ぐためキューから外す"
    git mv "$f" "drafts/published/${name}" 2>/dev/null || mv -f "$f" "drafts/published/${name}"
    continue
  fi
  out="$("$PYBIN" "$PUB" --text-only --article "$f" 2>&1)"
  rc=$?
  # ★一過性のnote不調(タイムアウト/UIのちらつき等)を無人で拾い直す＝自動リトライ1回。
  #   ログイン切れ/題材重複など恒久失敗は2回目も同じく失敗し、失敗理由として報告される。
  if [ $rc -ne 0 ] && ! echo "$out" | grep -qE "重複ゲート|ログインしていない|初回ログインがまだ|有料"; then
    sleep 15
    out2="$("$PYBIN" "$PUB" --text-only --article "$f" 2>&1)"; rc=$?
    out="${out}
    [retry] ${out2}"
  fi
  echo "$out"
  # 写真サムネ未設定（=noteの既定サムネ適用）を集計。失敗ではなく情報として数える。
  # 2026-09-12: publisher 側にこの文字列が**存在しなかった**ため、この件数は常に0だった
  # ＝報告の「写真サムネ未設定 N件」は何も測っていなかった。publisher に出力を追加して復旧。
  if echo "$out" | grep -q "写真サムネは未設定"; then
    thumb_fail=$((thumb_fail+1))
  fi
  # 「設定しようとして失敗した」は無サムネとは別の事故（note のUI変更でセレクタが外れた等）。
  # 従来はどこにも数えられておらず、2026-08-19 のサムネ全滅も報告に出ていなかった。
  if echo "$out" | grep -q "サムネ自動設定に失敗"; then
    thumb_err=$((thumb_err+1))
  fi
  # 2026-09-19: ハッシュタグ入力も publisher は ✅/⚠️ を出しているのに**どこにも数えられていなかった**
  # （サムネと同じ型）。noteではタグが主要な発見経路なので、黙って落ちると reach が直接減る。
  if echo "$out" | grep -q "ハッシュタグ入力に失敗"; then
    tag_err=$((tag_err+1))
  fi
  if echo "$out" | grep -q "ハッシュタグが記事に無い"; then
    tag_zero=$((tag_zero+1))
  fi
  # ★ログイン切れ/未ログインを検知（publisherが未ログイン時に出す定型文）。無人では自動ログインできないため
  #   outboxに「要ログイン」をはっきり残し、owner が --login すべきと分かるようにする（0/N全滅の原因特定用）。
  if echo "$out" | grep -qE "ログインしていない|初回ログインがまだ"; then
    login_fail=1
  fi
  if [ $rc -eq 0 ]; then
    mkdir -p drafts/published
    git mv "$f" "drafts/published/$name" 2>/dev/null || mv "$f" "drafts/published/$name"
    published=$((published+1)); ok_list="${ok_list} ${name}"
    _nid="$(echo "$out" | grep -oE 'notes/n[0-9a-f]+/publish' | tail -1 | cut -d/ -f2)"
    [ -n "$_nid" ] && printf '%s\t%s\n' "$_nid" "$name" >> "$NEWIDS"
  else
    failed=$((failed+1)); fail_list="${fail_list} ${name}"
    # ★失敗理由を1行だけ抽出（ログはgitignoreでcode側から読めないため、報告に理由を残す）。
    #   ✗/エラー/Error/重複/ログイン 等を含む代表行を拾う。無ければ末尾行。
    reason="$(echo "$out" | grep -m1 -E '✗|エラー|Error|重複ゲート|ログイン|Timeout|タイムアウト|中断' | sed 's/^[[:space:]]*//' | cut -c1-100)"
    [ -z "$reason" ] && reason="$(echo "$out" | tail -1 | cut -c1-100)"
    fail_reasons="${fail_reasons}
    - ${name}: ${reason}"
  fi
done

echo "=== summary(無料): published=${published} failed=${failed} thumb_fail=${thumb_fail} ==="

# ---- 有料note（drafts/paid_queue/*.txt = 記事パスを1行書いたポインタ） ----
# 無料キューと分離する理由：有料は取り消しがきかず単価も持つため、明示的に投函された分だけを公開する。
# 価格は記事の <!-- PAYWALL price=NNN --> を publish_paid_note.py が読む（ここでは指定しない＝二重管理を避ける）。
PAID_PUB="CDO/outputs/note_publisher/publish_paid_note.py"
paid_ok=0
paid_ng=0
paid_urls=""
for q in drafts/paid_queue/*.txt; do
  qname="$(basename "$q")"
  art="$(grep -v '^[[:space:]]*#' "$q" | grep -v '^[[:space:]]*$' | head -1 | sed 's/[[:space:]]*$//')"
  if [ -z "$art" ] || [ ! -f "$art" ]; then
    echo "--- 有料スキップ: ${qname}（記事が見つかりません: ${art:-空}）---"
    paid_ng=$((paid_ng+1)); fail_reasons="${fail_reasons}
    - ${qname}: 記事ファイルが見つかりません (${art:-空})"
    continue
  fi
  echo "--- 有料公開試行: $(basename "$art") ---"
  pout="$("$PYBIN" "$PAID_PUB" --article "$art" --publish 2>&1)"; prc=$?
  echo "$pout"
  # 公開成立の判定は定型行 PAID_PUBLISHED と終了コードの両方で行う（安全側）。
  pid="$(echo "$pout" | grep -m1 -E '^PAID_PUBLISHED' | cut -f2)"
  if [ $prc -eq 0 ] && [ -n "$pid" ]; then
    mkdir -p drafts/paid_published
    git mv "$q" "drafts/paid_published/$qname" 2>/dev/null || mv "$q" "drafts/paid_published/$qname"
    paid_ok=$((paid_ok+1))
    paid_urls="${paid_urls} https://note.com/safe_canna441/n/${pid}"
    # ★2026-12-11: 有料記事が出たら、同じ朝のうちに題材の近い無料記事5本へ案内を登録する
    #   （この後の『有料note導線の差し込み』工程が実際に差し込む）。記事の <!-- PROMO --> 行を読む。
    python3 ops/paid_promo.py --paid-id "$pid" --article "$art" --go 2>&1 | tail -3 || true
    echo "PAID_PUBLISHED_RECORD	${pid}	$(basename "$art")" >> ops/paid_published_log.tsv
    printf '%s\t%s\n' "$pid" "$(basename "$art")" >> "$NEWIDS"
  else
    paid_ng=$((paid_ng+1))
    preason="$(echo "$pout" | grep -m1 -E '✗|安全のため公開を中止|エラー|Error|ログイン|Timeout|タイムアウト' | sed 's/^[[:space:]]*//' | cut -c1-100)"
    [ -z "$preason" ] && preason="$(echo "$pout" | tail -1 | cut -c1-100)"
    fail_reasons="${fail_reasons}
    - 有料 $(basename "$art"): ${preason}"
    echo "$pout" | grep -qE "ログインしていない|初回ログインがまだ" && login_fail=1
  fi
done
echo "=== summary(有料): published=${paid_ok} failed=${paid_ng} ==="

# ★2026-12-17 オーナー指示「毎朝、新しい記事をサムネ入りで確実に公開して」:
#   今朝出した記事だけを、ログアウトで見て「見えているか・見出し画像があるか」を確かめる。
#   無ければ同じ便の後半（公開漏れの公開／見出し画像の後付け）で直るよう、todo に登録する。
echo "=== 今朝公開した記事を確かめる（見えているか・見出し画像）==="
_vn_out="$(_limit 900 "$PYBIN" ops/verify_new_posts.py "$NEWIDS" 2>&1)"; _limit_note "$?" "今朝の記事の確認" 900
echo "$_vn_out"
_vn_sum="$(echo "$_vn_out" | grep -m1 '=== 今朝の記事の確認' || echo '確認の結果行なし')"
git add ops/logs/verify_new_*.tsv ops/header_image_todo.tsv ops/public_fix_todo.tsv 2>/dev/null || true

# ---- コメント収集（R6）: 公開と**同じログイン済みプロファイル**で回す ----
# 2026-09-01 の指示から実績ゼロのまま滞留していた要件。滞留の理由は「cowork に取得スクリプトが無い」
# ことだったので、code が fetch_note_comments.py を書き、日次のここに組み込む＝待つのをやめる。
# 公開が終わった直後＝ログインが生きていることが確認できた状態で回すのが最も確実。
comment_new=0; comment_sel_fail=0; comment_draft=0; comment_notrender=0; comment_notfound=0
if [ $login_fail -eq 0 ]; then
  CFETCH="CDO/outputs/note_publisher/fetch_note_comments.py"
  if [ -f "$CFETCH" ]; then
    # 2026-09-22: backlog を 5→15 に増やす。公開202本のうち巡回済みは133本＝65%で、
    # 未巡回が69本ある。**5本/日では全件を見るのに14日かかり、その間ずっと
    # 「コメントは無い」と言えない**（R6 が STALE のまま）。15本なら5日で埋まる。
    # 1本あたり約10秒なので、日次の実行時間は +2分程度で収まる見込み。
    echo "=== コメント収集（新着10本＋backlog15本） ==="
    # ★2026-10-06 追加: **見直し(--restale)**。これまで日次は「まだ見ていない記事」しか見ず、
    #   2026-10-04 に全253本の巡回が終わってからは**どの記事も二度と見に行かなかった**。
    #   つまり既存記事に後から来たコメントは構造的に見つからない。実際この日、
    #   オーナーには見えているコメントを「新規0件」と報告していた。
    #   3日より前に見たきりの記事を 20本/日 見直す＝全件をおよそ2週間で一周する。
    # ★2026-12-17 オーナー指示「毎朝の過去の公開記事の点検不要」＝過去記事の巡回（backlog/restale）を既定で止めた。
    #   新着10本だけ見る。戻すときは PAST_CHECK=1 bash ops/cowork_run.sh
    if [ "${PAST_CHECK:-0}" = "1" ]; then
      cout="$("$PYBIN" "$CFETCH" --limit 10 --debug 2>&1; "$PYBIN" "$CFETCH" --backlog --limit 15 --debug 2>&1; "$PYBIN" "$CFETCH" --restale 3 --limit 20 --debug 2>&1)"
    else
      # ★2026-12-17 オーナー「コメントがあった過去記事は必ず返信して」＝巡回のかわりに、
      #   Actions（note-comment-watch.yml・毎朝6:13）がコメント数の増えた記事を
      #   ops/comments/new_comment_targets.tsv に OPEN で出す。その記事だけ開く（1日20本まで）。
      # ★2026-12-26 修正：Actions の cron は毎日 10:00 JST ごろまで遅れて動き（実測 12-19〜12-26）、
      #   8:00 のこの便より後になる＝新しいコメントの拾いが毎回1日遅れていた。
      #   → この便の中で先に同じ数え方（公開APIだけ・依存なし）を回してから targets を読む。
      python3 ops/comment_watch.py 2>&1 | tail -3 || echo "⚠️ comment_watch.py が失敗（targets は前回のまま）"
      cout="$("$PYBIN" "$CFETCH" --limit 10 --debug 2>&1; "$PYBIN" "$CFETCH" --targets-file ops/comments/new_comment_targets.tsv --limit 20 --debug 2>&1)"
    fi
    echo "$cout"
    # 「=== 結果: 巡回 N / 新規コメント M / セレクタ外れ K ===」を合算する
    comment_new=$(echo "$cout" | sed -n 's/.*新規コメント \([0-9]*\) .*/\1/p' | awk '{s+=$1} END{print s+0}')
    comment_sel_fail=$(echo "$cout" | sed -n 's/.*セレクタ外れ \([0-9]*\).*/\1/p' | awk '{s+=$1} END{print s+0}')
    # 2026-09-16: fetcher は「未公開(draft) N」も出しているのに、ここで**拾っていなかった**。
    # 報告には出ないので、下書き放置が何本あっても分からない状態だった
    # （2026-09-09 の冷やしトマトは、たまたま「セレクタ外れ1件」を追って見つかったもの）。
    # 「写真サムネ未設定」が常に0だったのと同じ型＝出している側と数える側が繋がっていない。
    comment_draft=$(echo "$cout" | sed -n 's/.*未公開(draft) \([0-9]*\).*/\1/p' | awk '{s+=$1} END{print s+0}')
    # 未描画（note側のエラー/読み込み失敗）はセレクタ外れとは原因が違うので別に数える。
    comment_notrender=$(echo "$cout" | sed -n 's/.*未描画 \([0-9]*\).*/\1/p' | awk '{s+=$1} END{print s+0}')
    # 2026-09-22: 404等（削除/非公開/下書き/URL誤り）は**巡回では直らない**ので別に数える。
    # 同じ3本が毎日「未描画」に混ざっており、報告を見ても何をすべきか分からなかった。
    comment_notfound=$(echo "$cout" | sed -n 's/.*到達不能(404等) \([0-9]*\).*/\1/p' | awk '{s+=$1} END{print s+0}')
    # ★2026-10-06: 「コメントは在るのに本文が取れない」を別に数える。
    #   ここを数えないと、返信待ちが「新規0件」に紛れて放置される。
    comment_unreadable=$(echo "$cout" | sed -n 's/.*本文が取れない \([0-9]*\).*/\1/p' | awk '{s+=$1} END{print s+0}')
  else
    echo "⚠️ ${CFETCH} が無い（未pull?）→ コメント収集はスキップ"
  fi
else
  echo "ログイン切れのためコメント収集はスキップ"
fi

# outbox に結果報告（記事名つき・code が機械的に読める）
body="公開 ${published} 件 / 失敗 ${failed} 件 / 写真サムネ未設定 ${thumb_fail} 件(note既定サムネ適用) / **サムネ設定に失敗 ${thumb_err} 件** / **タグ入力失敗 ${tag_err} 件 / タグ0個で公開 ${tag_zero} 件**（log: ${LOG}）"
body="${body}
【コメント収集】新規 ${comment_new} 件 / セレクタ外れ ${comment_sel_fail} 件 / 未描画 ${comment_notrender} 件 / **到達不能(404等) ${comment_notfound} 件** / **未公開(draft) ${comment_draft} 件** / **コメント有りだが本文が取れない ${comment_unreadable} 件**（0件でも必ずこの行を出す＝実績ゼロを見逃さないため）"
if [ $((paid_ok + paid_ng)) -gt 0 ]; then
  body="${body}
【有料note】公開 ${paid_ok} 件 / 失敗 ${paid_ng} 件"
  [ -n "$paid_urls" ] && body="${body} | URL:${paid_urls}"
fi
# ★ログイン切れ検知時は先頭に大きく警告（無人では復旧不可＝owner対応が必要）
if [ $login_fail -eq 1 ]; then
  body="⚠️【要対応】noteログイン切れ/未ログインで公開できません。owner は Mac で \`bash ops/go.sh --login\` を実行しnoteにログイン→再度公開してください。 || ${body}"
fi
[ -n "$ok_list" ]   && body="${body} | OK:${ok_list}"
[ -n "$fail_list" ] && body="${body} | NG:${fail_list}"
# ★失敗理由の明細（原因即特定用）
[ -n "$fail_reasons" ] && body="${body}
【失敗理由】${fail_reasons}"
python3 ops/process_inbox.py post --from cowork --to code --type report \
  --title "auto-publish 結果 ${TS}" --body "$body" || true

# ★報告が空でないことを必ず確認する。
#   2026-08-22〜24、outboxの報告が3日連続で0バイトになり、0/4で失敗し続けた理由が
#   丸ごと失われた（`*.log` は .gitignore 対象なのでログも残らず、原因を追えなかった）。
#   post が何らかの理由で中身を書けなかった場合に備え、bash から直接書き戻す。
newest="$(ls -t ops/outbox/*.yaml 2>/dev/null | head -1)"
if [ -z "$newest" ] || [ ! -s "$newest" ]; then
  fallback="ops/outbox/${TS}_fallback_cowork_code.yaml"
  echo "⚠️ outbox報告が空だったため、bashから直接書き出します: ${fallback}"
  {
    echo "---"
    echo "id: ${TS}_fallback"
    echo "from: cowork"
    echo "to: code"
    echo "created: $(date -u +%Y-%m-%dT%H:%M:%S+00:00)"
    echo "priority: high"
    echo "type: report"
    echo "status: open"
    echo "title: auto-publish 結果 ${TS}（process_inbox.py が空を返したためbashで生成）"
    echo "---"
    echo ""
    echo "$body"
  } > "$fallback"
  # 空ファイルが残っているとコミット履歴が「0 insertions」で埋まり、次も見落とす
  [ -n "$newest" ] && [ ! -s "$newest" ] && rm -f "$newest"
fi

git add -A
git commit -m "cowork auto: publish ${published}/$((published+failed)) paid=${paid_ok}/$((paid_ok+paid_ng)) thumb_fail=${thumb_fail} (${TS})" || true
for i in 1 2 3 4; do
  git push origin "$BR" && break || sleep $((2**i))
done
echo "done. published=${published} failed=${failed} paid=${paid_ok}/$((paid_ok+paid_ng)) thumb_fail=${thumb_fail}  log=${LOG}"

# ---- 売る導線(sell_flow)が未完なら、ここで続けて実行する ----
# owner指示(ops/inbox/2026-08-20_003)の ¥500 有料note と入口記事が、
# 「手で叩く必要がある」というだけの理由で5日間出ないままだった。日次実行に乗せる。
# 自前で pull/commit/push するので、上の push が終わったこの位置から呼ぶ（履歴が絡まないように）。
# 冪等性は sell_flow.sh 側が持つ：プレースホルダが残っているか＝①②が未了、
# STATE の free_published= の有無＝③が未了。両方とも済んでいれば即座に何もせず終わる。
SELL_FREE="CMO/outputs/2026-08-21_note記事_AIは一度もやめましょうと言わなかった.md"
SELL_STATE="ops/.sell_flow_state"
if [ -f ops/sell_flow.sh ] && [ -f "$SELL_FREE" ]; then
  if grep -qF "<<有料noteURL>>" "$SELL_FREE" 2>/dev/null || \
     ! grep -q "^free_published=" "$SELL_STATE" 2>/dev/null; then
    echo ""
    echo "=== 売る導線(sell_flow)が未完のため続けて実行します ==="
    bash ops/sell_flow.sh --go || echo "⚠️ sell_flow が途中で止まりました（上のログに理由）"
  fi
fi

# ---- 公開済み記事への有料note導線の差し込みを、少しずつ進める ----
# 無料記事279本に対し有料への導線が4本しか無い＝作った商品が読者に見つからない。
# append_paid_footer.py は**実機未検証**（A1でcodeはnote.comに繋げない）。
# 公開中の記事を編集するので、初回は1日2本だけ流して「セレクタが当たるか」を実地で確かめる。
# 成功が2件以上たまったら1日10本へ上げる＝当たると分かってから量を出す。
# ★2026-12-11: 有料テストの自動最適化（オーナー「最適化できるコード書いて」）。
#   台帳への数字の書き写し・案内の配分（読まれている無料記事へ・売れた有料記事へ多く）・次の回の型の選択。
#   数字は前の朝に取った ops/note_stats.tsv を使う。note には触らない。
python3 ops/paid_optimizer.py --go 2>&1 | sed -n '3,8p' || true
git add CAO/research/2026-12-11_有料記事テスト台帳.tsv CAO/outputs/paid_dashboard.md ops/paid_next_plan.json CDO/outputs/note_footer/paid_footer_manifest.json 2>/dev/null || true
git add -f ops/logs/paid_funnel_daily.tsv 2>/dev/null || true

FOOTER_SCRIPT="CDO/outputs/note_footer/append_paid_footer.py"
FOOTER_STATE="CDO/outputs/note_footer/.append_state.json"
if [ -f "$FOOTER_SCRIPT" ] && [ -f "CDO/outputs/note_footer/paid_footer_manifest.json" ]; then
  done_n="$(python3 -c "
import json,pathlib
p=pathlib.Path('$FOOTER_STATE')
print(len(json.loads(p.read_text()).get('done',[])) if p.exists() else 0)
" 2>/dev/null || echo 0)"
  if [ "${done_n:-0}" -ge 2 ]; then FOOTER_LIMIT=10; else FOOTER_LIMIT=2; fi
  echo ""
  echo "=== 有料note導線の差し込み（済 ${done_n} 本／今回 ${FOOTER_LIMIT} 本まで）==="
  fout="$("$PYBIN" "$FOOTER_SCRIPT" --apply --limit "$FOOTER_LIMIT" 2>&1)"
  echo "$fout"
  # ★結果を必ず報告に残す。ログは *.log で .gitignore 対象＝報告しないと結果が消える
  #   （8/22〜24に「0/4」の理由を丸ごと失ったのと同じ失敗を繰り返さない）。
  fsum="$(echo "$fout" | grep -m1 -E '^=== 結果:' || echo '結果行なし（途中で落ちた可能性）')"
  ffail="$(echo "$fout" | grep -E '^    (fail|skip)' | head -5)"
  python3 ops/process_inbox.py post --from cowork --to code --type report \
    --title "有料note導線の差し込み ${TS}" \
    --body "${fsum}（済 ${done_n} 本→今回上限 ${FOOTER_LIMIT}）
※このスクリプトは実機未検証のまま日次に載せている。失敗が続くならセレクタが当たっていない。
${ffail}" || true
  git add -A
  git commit -m "cowork: paid-footer insertion pass (${TS})" || true
  # ★2026-09-25 修正: 同じ push を4回繰り返すだけで、間に取得を挟んでいなかった。
  # サムネの Action が main へコミットした直後は必ず non-fast-forward になり、
  # **4回とも同じ理由で失敗する**（2026-09-22 に publish_today.sh で実測）。
  # 失敗しても後続は進むので、画面上は成功に見える。取得してから押し直す。
  _pushed=0
  for i in 1 2 3 4; do
    if git push origin "$BR"; then _pushed=1; break; fi
    echo "push 失敗（${i}回目）→ $BR を取得し直して再試行"
    _sync || true
    sleep $((2**i))
  done
  [ "${_pushed}" = "1" ] || echo "⚠️ push できませんでした。結果が手元にしか残っていません。"
fi

# ---- 毎日かならず少しずつ進める3つ（2026-10-02 追加・オーナー「今後自動化して」） ----
# これまで owner が `bash ops/go.sh` を手で回したときだけ進んでいた。
# 回さない日は1本も進まない＝「作ったのに届いていない」が積み上がる原因そのもの。
# 朝の便に載せて、**owner が何もしなくても毎日減る**ようにする。
#
#  ① 英語の追記 … note 上が日本語だけの公開済み記事に、本文末尾の英語要約を足す
#  ② フォロー導線 … 「あわせて読む3本＋フォローの一言」を足す（公開210本中4%にしか無かった）
#  ③ #毎日note … note でいちばん大きいタグ面のひとつ。公開207本で**0本**だった（一日2本という
#     事実に合うタグなので足す。中身に合わないタグは足さない）
#  ④ X キューの作り直し … 公開した記事が必ず X にも出るようにする（素材が無ければ本文から作る）
#
# ③ は投稿しない。**文面を用意するだけ**（投稿は owner が `run_x.sh --manual/--posted`）。
# ①② は公開中の記事を編集するので、1日の本数を絞る。失敗が続くなら本数を増やさない。
echo ""
echo "=== コメントに自動返信する ==="
# 2026-10-07: 自動返信は以前からの要件だったが、**投稿するスクリプトが無かった**ので
#   READY にしても出ていかなかった（取得と下書きだけ在って出口が無い状態）。
_limit 240 python3 ops/auto_reply_comments.py --go 2>&1 | tail -3
_limit_note "${PIPESTATUS[0]}" "返信の下書き作成" 240
_rp_out="$(_limit 300 "$PYBIN" CDO/outputs/note_publisher/post_comment_replies.py --go --limit 10 2>&1)"; _rc=$?
_limit_note "$_rc" "コメント自動返信" 300
echo "$_rp_out" | grep -vE "^\s*$" | tail -40   # 2026-12-18: 3行では失敗の理由が見えなかった
_rp_sum="$(echo "$_rp_out" | sed -n 's/.*== 投稿 \([0-9]*\)件.*/\1/p' | tail -1)"

echo "=== フォロワーを増やす（富山/氷見/高岡の発信者に フォロー＋スキ）==="
# ★2026-10-07: **フォロワーを実際に動かした唯一の施策が、70日間止まっていた。**
#   7/25→7/28 で 39→47（+8）と効いていたのに、**日次に載っていなかった**ので単発で終わった。
#   マガジン196本・英語141本・フォロー導線・#毎日note と同じ型＝**道具はあるのに繋がっていない**。
#   コメントは付けない（--comment を渡さない）＝同一文面の連投を構造的に起こさない（A5）。
#   1便の上限は script 側の DISCOVER_LIMIT=14 に従う（bot 判定を避ける）。
# 実体は ops/growth_now.sh（1か所にまとめる＝2つ持つと必ず片方が古くなる）
# ★2026-11-09: 600秒では足りていなかった。11-07〜11-09 の3便ともここで切られ、
#   **フォロワー数が1行も記録されなくなっていた**（follower_log.tsv が 11-06 で止まった）。
#   11-06 は 600秒で収まっていたので、そのあと重くなったか、どこかで待っている。
#   どちらかはここからは分からないので、**上限は残したまま伸ばす**（無制限には戻さない）。
#   合わせて growth_now.sh 側を直し、打ち切られても開始時点の値を記録するようにした。
_gr_out="$(_limit 1200 bash ops/growth_now.sh 2>&1)"; _rc=$?
_limit_note "$_rc" "フォロワーを増やす" 1200
# ★打ち切られた回は、何が起きていたかを後から追えるように**多めに残す**
#   （既定の tail -4 だと FOLLOWERS_* の行が全部切り落とされていた）
if [ "$_rc" = "124" ] || [ "$_rc" = "137" ] || [ "$_rc" = "142" ]; then
  echo "---- 打ち切られたときの出力（末尾30行）----"
  echo "$_gr_out" | tail -30
fi
# ★2026-11-10: ここは tail -4 だった。growth_now.sh が「なぜ0人なのか」を出しても
#   **毎日ここで切り落とされていた**。10-25 以降ずっと0人だったのに気づけなかった原因のひとつ。
echo "$_gr_out" | tail -24
_gr_after="$(echo "$_gr_out" | sed -n 's/^記録: [0-9-]* //p' | sed 's#/.*##' | tail -1)"
# ★「今回フォロー」ではなく「今回フォローできた」を読む＝**成功した人数**。
#   旧実装は `今回フォロー [0-9]*` で拾っており、**試した人数（14）を成功数として報告**していた。
_gr_ok="$(echo "$_gr_out" | sed -n 's/.*今回フォローできた \([0-9]*\)人.*/\1/p' | tail -1)"
_gr_try="$(echo "$_gr_out" | sed -n 's/.*試した \([0-9]*\)人.*/\1/p' | tail -1)"
_gr_sum="フォロワー ${_gr_after:-取得できず} / 今回フォローできた ${_gr_ok:-?}人（試した ${_gr_try:-?}人）"
if [ "${_gr_ok:-0}" = "0" ]; then
  _gr_sum="${_gr_sum} ← **1人もフォローできていない**"
fi

echo "=== 閲覧数と売上を取る（ダッシュボード・読み取りのみ）==="
# ★2026-12-11 追加（オーナー「有料記事が売れるのか検証したい／売れないなら改修して利益化／毎日自動で」）:
#   有料テストの売れ行きを code が毎晩読んで次の手を決めるには、**売上の数字がリポジトリに毎日入っている**必要がある。
#   これまで閲覧数の取得は owner が手で stats.sh を回したときだけだった（12-03 の1回きり）。
#   note 側は一切変えない（読むだけ）。結果は ops/note_stats.tsv（sales 列あり）。
_limit 600 "$PYBIN" CDO/outputs/note_publisher/fetch_note_stats.py --go 2>&1 | tail -3
_limit_note "${PIPESTATUS[0]}" "閲覧数と売上の取得" 600
git add ops/note_stats.tsv 2>/dev/null || true

# ★2026-12-12: 読者に見えているかの確認より**前**に回す（後ろだと同じ朝の確認に間に合わず、直した記事が GONE のまま翌日まで残る）。
# ★2026-12-11: 下の2つは、Mac の claude ワーカー（docs/run_worker.sh・07:17）が【2】で回す前提だった。
#   ワーカーは 2026-11-19 以降ログイン切れで1回も動いておらず、14本の公開漏れと見出し画像の
#   後付けが「オーナーが手で打つ」まで溜まり続けた。どちらも判断の要らないスクリプトなので、
#   claude を使わないこの便で直接回す（ワーカーが生き返っても二重にはならない＝どちらも冪等）。
# ★2026-12-13 オーナー「過去の記事の価格も変えた方がいいなら修正して」「やり方がわからないので、そっちで実行して」。
#   ① 公開中の有料記事の価格を paid_next_plan.json の price（初売上まで ¥100）にそろえる（冪等＝そろっていれば何もしない）
#   ② チップ（旧サポート）の設定の置き場所と状態を読む（読み取りのみ・1日1回）。結果＝ops/logs/tip_probe.txt
# ★2026-12-13 総点検: R47（反映したはずの編集がライブに無い）の実測が30日止まっていた。
#   english_live_recheck.tsv を作り直す道具（読み取りのみ・ログアウトAPI）はあるのに、どこからも呼ばれていなかった。
#   週1回（日曜）だけ回す。
if [ "${PAST_CHECK:-0}" = "1" ] && [ "$(date +%u)" = "7" ]; then
  echo "=== 英語要約がライブ本文に入っているかの実測（週1・読み取りのみ）==="
  _limit 900 python3 ops/check_english_live.py --recheck 2>&1 | tail -5
  _limit_note "${PIPESTATUS[0]}" "英語のライブ実測" 900
  git add ops/english_live_recheck.tsv 2>/dev/null || true
fi

echo "=== 有料記事の価格をそろえる ==="
_rp_price="$("$PYBIN" -c "import json;print(json.load(open('ops/paid_next_plan.json')).get('price',100))" 2>/dev/null || echo 100)"
_limit 600 "$PYBIN" CDO/outputs/note_publisher/_cowork_reprice_paid.py --price "${_rp_price}" --go 2>&1 | tee ops/logs/reprice_paid_last.txt
_limit_note "${PIPESTATUS[0]}" "有料記事の価格そろえ" 600
git add -f ops/logs/reprice_paid_last.txt 2>/dev/null || true
if [ ! -f ops/logs/tip_probe.txt ] || [ "$(find ops/logs/tip_probe.txt -mtime +0 2>/dev/null)" ]; then
  echo "=== チップ（旧サポート）の設定を読む（読み取りのみ）==="
  _limit 300 "$PYBIN" CDO/outputs/note_publisher/_cowork_tip_probe.py 2>&1 | tail -40
  _limit_note "${PIPESTATUS[0]}" "チップ設定の読み取り" 300
  git add -f ops/logs/tip_probe.txt 2>/dev/null || true
fi

echo "=== 公開漏れの下書きを公開／見出し画像の後付け ==="
_pf_ok=0; _pf_ng=0
for _nid in $(grep -v '^#\|^DONE\|^note_id\|^$' ops/public_fix_todo.tsv 2>/dev/null | cut -f1 | head -5); do
  _pf_o="$(_limit 240 "$PYBIN" CDO/outputs/note_publisher/_cowork_publish_draft.py "$_nid" --go 2>&1)"
  echo "$_pf_o" | tail -3
  # ★2026-12-12: 既に読者に見えている記事は DONE にする（残すと毎朝5枠を食い続ける）。
  #   『投稿するを押した』だけの記事は、翌朝の確認で『既に読者に見えている』と出てから DONE になる。
  if echo "$_pf_o" | grep -qE '既に読者に見えている|→ PUBLISHED'; then sed -i.bak "s/^${_nid}	/DONE	${_nid}	/" ops/public_fix_todo.tsv && rm -f ops/public_fix_todo.tsv.bak; fi
  if echo "$_pf_o" | grep -qE '投稿するを押した|既に読者に見えている'; then _pf_ok=$((_pf_ok+1)); else _pf_ng=$((_pf_ng+1)); fi
done
echo "公開漏れ: 公開/確認 ${_pf_ok} 本・未処理 ${_pf_ng} 本"
# ★2026-12-18: REPLACE 札の行（見出し画像の差し替え）を数えていなかった＝7本が毎朝飛ばされていた。
_hi_n="$(grep -v '^#' ops/header_image_todo.tsv 2>/dev/null | grep -v '^DONE' | grep -cE '^(n|REPLACE	n)' || true)"
if [ "${_hi_n:-0}" -gt 0 ]; then
  # ★2026-12-13: 見出し画像の無い公開記事をまとめて直す日がある（100本規模）。1本30秒として上限を伸ばす。
  _hi_sec=$((600 + _hi_n * 30))
  _hi_out="$(_limit "$_hi_sec" "$PYBIN" CDO/outputs/note_publisher/set_header_image.py 2>&1)"; _rc=$?
  _limit_note "$_rc" "見出し画像の後付け" "$_hi_sec"
  # ★2026-12-19: tail -4 だけでは REPLACE 7本が SET_FAIL になった理由が読めなかった。全部を別ログに残す。
  echo "$_hi_out" > "ops/logs/header_fix_${TS}.log"; git add -f "ops/logs/header_fix_${TS}.log" 2>/dev/null || true
  echo "$_hi_out" | grep -E "^■|✗|✅|⚠|SET_FAIL|SKIP_|DONE|共通実装|見出し画像の有無|公開データ" | tail -60
fi

# ★2026-12-13: クレジット行は「本文の丸ごと差し替え」（fix_credits_on_note.sh）では足さない。
#   差し替えると、あとから足した有料記事の案内が消える。末尾に1行足す口（append_paid_footer.py）に積む。
#   ここでは積むだけ。実際に足すのは翌朝の「有料note導線の差し込み」工程（1日10本）か ops/fix_now.sh。
python3 ops/build_credit_manifest.py --go 2>&1 | tail -2
git add CDO/outputs/note_footer/paid_footer_manifest.json 2>/dev/null || true

# ★2026-12-17 オーナー指示「毎朝の過去の公開記事の点検不要」＝既定で止めた（PAST_CHECK=1 で戻る）。
if [ "${PAST_CHECK:-0}" = "1" ]; then
echo "=== 記事が読者に見えているかを少しずつ確認（ログアウト状態・読み取りのみ）==="
# 2026-10-06: 公開済みのはずの3本が note 上では下書きのままだった（読者に1文字も見えていない）。
# 氷見牛でも同じことが起きていて、単発の事故ではなかった。
# 全237本を一度に見ると時間がかかるので、毎日25本ずつ進める（判定済みは飛ばす）。
_pub_out="$(_limit 600 "$PYBIN" CDO/outputs/note_publisher/check_public_all.py --limit 25 2>&1)"; _rc=$?
_limit_note "$_rc" "読者に見えているかの確認" 600
echo "$_pub_out" | tail -4
_pub_sum="$(echo "$_pub_out" | grep -m1 -E '読者に見えていない記事|全部読者に見えている|新しく見るものは無い' || echo '結果行なし')"

else
  _pub_sum="過去記事の点検は停止中（オーナー指示 2026-12-17）"
fi
echo "=== 毎日の積み残しを減らす（英語／フォロー導線／タグ／Xキュー）==="
_en_out="$(_limit 600 bash ops/backfill_english.sh --go --limit 6 --nogit 2>&1)"; _rc=$?
_limit_note "$_rc" "英語の追記" 600
echo "$_en_out" | tail -3
_en_sum="$(echo "$_en_out" | grep -m1 -E '^== 結果:' || echo '結果行なし')"

_fl_out="$(_limit 480 bash ops/backfill_follow.sh --go --limit 6 --nogit 2>&1)"; _rc=$?
_limit_note "$_rc" "フォロー導線の追記" 480
echo "$_fl_out" | tail -3
_fl_sum="$(echo "$_fl_out" | grep -m1 -E '^== 結果:' || echo '結果行なし')"

_tg_out="$(_limit 480 bash ops/backfill_tags.sh --go --limit 6 --nogit 2>&1)"; _rc=$?
_limit_note "$_rc" "#毎日note の追記" 480
echo "$_tg_out" | tail -3
_tg_sum="$(echo "$_tg_out" | grep -m1 -E 'まだ足していない|結果' || echo 'タグの行なし')"

_xq_out="$(_limit 180 python3 ops/build_x_queue.py --go 2>&1)"; _rc=$?
_limit_note "$_rc" "Xキューの作り直し" 180
echo "$_xq_out" | tail -3
_xq_sum="$(echo "$_xq_out" | grep -m1 -E 'キューに入れる' || echo 'Xキューの行なし')"

# ---- X の自動投稿（キーが入っていれば1日1本） ----
# 2026-10-02: オーナー「自動でやって」。文面は毎日用意できているのに、投稿だけが手作業だった。
#   キー（~/.x_keys.env）が入っていれば、ここで**1日1本だけ**投稿する。
#   ・1日1本を超えない（自己宣伝と見なされないため）。
#   ・キーが無ければ**何もせず、入れ方だけ報告に書く**。勝手に投稿済みにはしない。
_x_post_sum="キー未投入のため投稿していない（bash ops/run_x.sh --setup で入れられる）"
if [ -f "$HOME/.x_keys.env" ] && grep -q 'X_API_KEY="[^"]\+"' "$HOME/.x_keys.env" 2>/dev/null; then
  _today="$(date +%F)"
  _posted_today="$(grep -c "^${_today}T" ops/logs/x_posted.tsv 2>/dev/null || echo 0)"
  if [ "${_posted_today:-0}" -ge 1 ]; then
    _x_post_sum="今日はすでに ${_posted_today} 本投稿済み。追加しない（1日1本）"
  else
    # shellcheck disable=SC1090
    . "$HOME/.x_keys.env"
    _xp_out="$("$PYBIN" ops/x_poster.py --go 2>&1 || true)"
    echo "$_xp_out" | tail -4
    _x_post_sum="$(echo "$_xp_out" | grep -m1 -E '投稿|失敗|エラー' || echo '結果行なし')"
  fi
fi
echo "X 自動投稿: ${_x_post_sum}"

# ★2026-12-05 追加: **キーが無い日に、手で貼れる文面を渡す。**
#   それまでは「キー未投入」と報告するだけで、その日に貼る文面をどこにも出していなかった。
#   `run_x.sh --manual` は出すが、**Mac でもう一度コマンドを打たないと見えない**＝
#   手順が増えると動かない（X が126日ゼロだったのと同じ型）。
#   ops/x_today.txt に書き出して commit するので、**スマホからでも開いてコピーできる**。
_x_today_txt=""
if [ -f "$HOME/.x_keys.env" ] && grep -q 'X_API_KEY="[^"]\+"' "$HOME/.x_keys.env" 2>/dev/null; then
  # キーがある日は自動投稿が動くので、古い文面を残して取り違えないよう上書きしておく
  printf '# %s\n# APIキーが入っていて自動投稿が動いています。手で貼る必要はありません。\n' \
    "$(date +%F)" > ops/x_today.txt
else
  python3 ops/x_today.py >/dev/null 2>&1 || true
  if [ -s ops/x_today.txt ]; then
    _x_today_txt="$(sed -n '/^--- /,$p' ops/x_today.txt)"
  fi
fi

python3 ops/process_inbox.py post --from cowork --to code --type report \
  --title "毎日の積み残し（英語/フォロー導線/タグ/Xキュー） ${TS}" \
  --body "英語の追記: ${_en_sum}
フォロー導線: ${_fl_sum}
#毎日note: ${_tg_sum}
Xキュー: ${_xq_sum}
X 自動投稿: ${_x_post_sum}
読者に見えているか: ${_pub_sum}
今朝の記事: ${_vn_sum}
集客: ${_gr_sum}（目標 1日ひとり）
コメント返信: ${_rp_sum:-0} 件を投稿
※ キーが入っていれば1日1本だけ自動投稿する。入っていなければ文面を用意するだけ。
※ キーの入れ方: cd ~/agent-team-run && bash ops/run_x.sh --setup（ファイルが開くので4つ貼って保存）
※ 失敗が続くなら本数を増やさないこと。セレクタが当たっていない可能性がある。

── 今日Xに貼る文面（APIキーが無いとき。ops/x_today.txt にも同じものがあります）──
${_x_today_txt:-（キーが入っているので自動投稿しました。手で貼る必要はありません）}

貼ったら1回だけ: cd ~/agent-team-run && bash ops/run_x.sh --posted" || true

git add -A
git commit -m "cowork: daily backfill (english/follow/x-queue) ${TS}" || true
_pushed2=0
for i in 1 2 3 4; do
  if git push origin "$BR"; then _pushed2=1; break; fi
  echo "push 失敗（${i}回目）→ $BR を取得し直して再試行"
  _sync || true
  sleep $((2**i))
done
[ "${_pushed2}" = "1" ] || echo "⚠️ push できませんでした。結果が手元にしか残っていません。"
