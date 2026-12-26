# 無料記事の毎晩の手順（19:43 の定期タスクが読む正本）

2026-12-26 にまとめた。それまでは、止めてある旧タスク（trig_017szfAe2HDNrm9xF4c6be1w）の prompt を
毎晩 get_trigger で読みに行く形だった＝止めたタスクに依存していて脆い。中身はここに移した。旧タスクは止めたまま残してあるが、もう読まない。

## 毎晩の約束
- **3本を、見出し画像つきで `drafts/queue/` に入れて終わる**（富山2本＝うち1本は食＋全国のお取り寄せ1本）。1本でも欠けたら未完了。
- **コメントには全部返信する**（定期タスクの prompt の 0b）。
- push は `main` と `claude/note-view-count-growth-mzu7eu` の両方。拒否されたら `git fetch origin main && git merge --no-edit -X theirs origin/main` してから再 push（force はしない）。

## 1. 対象日と題材
- 対象日＝記事が3本揃っていない最も近い日。
- 題材は WebSearch で「今年・今月の新しい事実」から選ぶ。出典を突き合わせ、食い違いは両論、分からないことは分からないと書く。
- `python3 ops/topic_check.py <語>` と `--title "<題名>"` で重複を確かめる（publisher の topic_conflict と同じ判定）。
- 前日と同じカテゴリを避ける。**写真が見つかりやすい題材**（物・料理・風景）を選ぶ。
- お取り寄せは**富山と比べない**。角度（箱で成立するか／出自／地元での位置づけ／他県との比較／現地と箱の差）を前日と変える。食べていないものの味は書かない。

## 2. 書く
- 素材を scratchpad に `jp.txt`・`en.txt`・`cfg.json` で置き、`python3 ops/build_note_article.py cfg.json` で組む
  （cfg：out, h1, title, jp, en, follow, links[[id,title]×3], tags, date, kind, mag, notes）。
- **本文ブロック1万字以上**（初稿は足りないことが多い。jp と en の両方に同じ節を足して組み直す。水増しはしない）。
- 英語全訳はブロック内。先頭の【English】は道具が付ける。
- タイトルの前半に物を置く。タグ5〜8個・`#毎日note` 必須・英語タグ1〜2個。マガジン行。
- あわせて読む3本は published_registry.json に実在する ID を使い、**本文の中で実際に対比する**。
- 事実検証ノート（✅／⚠️／書かなかったこと／A4／A5）。本文に ★ ⚠️ を入れない。太字は1節1か所まで。
- A4：店名・町名・地区名・住所・個人名を書かない（市まで）。

## 3. サムネ
- `CDO/outputs/note_publisher/thumbnails/_stem_queries.json` に記事ごとの `{"queries":[...],"reject":"..."}`。
  『富山』を名乗る記事は土地名入りの語を含める。
- **記事の md を push してから**取得を起こす（fetcher は CMO/outputs を見て回る）。
- `ops/run_requests/_filter.txt` に `date=<UTCの今日>` と `filter=<記事名の一部>`、`ops/run_requests/` にファイルを足して push。
- **取得を2つ同時に走らせない**（後の run が衝突で止まり、取得物を捨てる）。前の run が終わってから次。
- 画像を目で見て採否。落とす型：①顔 ②店名・電話番号・値札が読める ③他県の特定施設が主題 ④個人名 ⑤絵画・イラスト ⑥政治的掲示物 ⑦加工・合成。本文と矛盾する構図も落とす。
- 切り落とせば使えるなら `convert -crop`、クレジットに「一部をトリミング」。
- 採用：`- サムネ：…` 行・`python3 ops/thumb_credit.py --apply <md>`・`_verified.txt` に追記・`git add -f` で jpg・`drafts/queue/` へコピー。
- 却下：`python3 ops/reject_thumb.py <stem> "<理由>"` → **語を変えて**取り直す。
- **3巡で駄目なら題材を替えて書き直す**（写真待ちで欠番にしない）。

## 4. 仕上げ
- `python3 ops/check_requirements.py` で新記事の BROKEN を直す。
- `CMO/_index.md` に行を足す（書いたその場で）・`context/STATE.md` の先頭に追記 → push。
- 最後に `drafts/queue/` に翌朝の3本と、それぞれの jpg が thumbnails/ にあることを確かめる。
- 報告は1〜3行（キュー投入3本・今朝の確認結果・コメント：見つけた／返信した／未返信）。
