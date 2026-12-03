# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Purpose

AI-operated multi-officer company framework. Originally framed as a ¥300K/month automated business;
the **active North Star is now: get overseas readers to read articles about 高岡・氷見・富山 (Takaoka / Himi / Toyama)** — see `AGENTS.md` §0.

Six C?O roles (CDO / CFO / CMO / CPO / CSO / CAO) each maintain their own work log, research, and outputs.
All documents and operational output are in Japanese.

> **Read order at the start of EVERY session (mandatory):**
> 1. `context/STATE.md` — current state, absolute constraints (A1–A7), decision log. **Auto-loaded by the SessionStart hook.**
> 2. `company.md` — company-wide rules, directory structure, role definitions, governance.
> 3. The relevant role's `_index.md` — past deliverables and in-progress tasks (台帳/ledger).

---

## Repository Structure

```
/home/user/agent-team/
├── CLAUDE.md              ← This file (Claude Code guidance)
├── AGENTS.md              ← Onboarding for any repo-capable AI worker (file-based collab, no API cost)
├── company.md            ← Core company rules, role definitions, governance (MUST READ)
├── README.md             ← agent-gateway (server.mjs) documentation
│
├── .claude/
│   ├── settings.json      ← SessionStart hook + permissions (Bash, Skill allowed)
│   └── hooks/
│       └── session-start.sh   ← Loads context/STATE.md into session context at startup
│
├── .github/workflows/
│   ├── pages.yml          ← Deploy tavern.html to GitHub Pages (on push to main)
│   └── note-thumbnails.yml← Generate note thumbnails via Gemini/Pexels (cloud has net access)
│
├── server.mjs             ← Zero-dependency Node.js JSON API server (agent-gateway)
├── pipeline_server.mjs    ← iPhone-operable pipeline server (柱D 案件検索/納品, token-auth)
├── tavern.html            ← Single-page dashboard/UI (deployed to GitHub Pages)
├── inject_js/             ← Per-note browser inject scripts (n<id>.js) for cowork publishing
├── thumbnails/ thumbs/ thumbs_preview/  ← Generated/AI thumbnail assets
│
├── team_prompt.txt        ← 4-role multi-agent document creation prompt
├── team_copy.sh / team_show.sh   ← Copy / print team_prompt.txt (zsh/macOS)
│
├── CDO/  CFO/  CMO/  CPO/  CSO/  CAO/   ← Officer roles (each: _index.md, prompt.md, research/, outputs/)
│   └── CDO/outputs/                     ← note_publisher/, note_footer/, cross_post/, skills/
│       └── skills/chinakorea-magazine-monthly/SKILL.md   ← Monthly CN/KR magazine skill
│
├── EN/                    ← English / cross-post material (research/, outputs/reddit/, outputs/x_tweets/)
├── CMO/outputs/EN/        ← English versions of note articles
│
├── ops/                   ← File-based async task queue between code (Claude Code) and cowork
│   ├── README.md          ← Queue protocol + process_inbox.py CLI usage
│   ├── process_inbox.py   ← Zero-dep CLI: list / show / take / done / post
│   ├── inbox/             ← code → cowork instructions
│   ├── outbox/            ← cowork → code reports
│   ├── processed/         ← completed tasks (moved here, never deleted)
│   └── logs/              ← batch execution logs
│
├── docs/                  ← Governance & operations docs (read before contributing)
│   ├── agent-governance.md    ← Safety: least-privilege, no main-push, no secrets (MUST READ)
│   ├── role-division.md / org.md  ← code = primary/brain, cowork = sub/executor
│   ├── auto-ops.md / automation.md / full-automation-setup.md
│   ├── cowork-handoff.md / workers-connect.md / site-setup.md
│   └── article_footer_overseas.md
│
├── context/               ← Owner's primary source of truth (read before any task)
│   ├── STATE.md           ← Persistent memory (auto-loaded). NOT gitignored.
│   └── diary/ ideas/ references/   ← Owner private info (gitignored except .gitkeep)
│
└── projects/              ← Cross-functional work (multi-role collaboration)
    ├── _index.md          ← Master project registry
    └── 2026-04-08_月30万自動化/
        ├── A_ライティング/  B_SNS運用代行/  C_テンプレ販売/
        └── D_エクセル入力スクレイピング/   ← pipeline/ + templates/ (pipeline_server.mjs target)
```

---

## 会社運営ルール（必読）

**このリポジトリは会社経営のためのAIチームです。** 作業開始前に必ず以下を確認してください：

1. `context/STATE.md` — 最新状態・絶対制約(A1〜A7)・決定ログ（**SessionStartフックが自動ロード**）
2. `company.md` — 会社共通ルール・ディレクトリ構造・役職定義・新役職生成ルール
3. `context/` — オーナーの日記・アイデア・参考資料（意図や背景の把握に使う）
4. 担当役職の `_index.md` — 過去の成果物・進行中タスクの確認

---

## 永続メモリ（記憶）システム

コンテナは使い捨て。**コミット済みファイルだけが永続する。**

- `context/STATE.md` が唯一の「記憶」。`.claude/hooks/session-start.sh` がセッション開始時に
  この内容を stdout に出し、SessionStart の追加コンテキストとして自動ロードする。
- タスク完了時は **必ず** `context/STATE.md`（最新状態・次にやること・決定ログ）と
  該当役職の `_index.md` を更新し、**commit & push する**（push しないと消える）。
- フックは依存インストールをしない（このリポジトリの主作業＝note記事作成にビルド/テストは不要）。

---

## ファイル管理ルール

### 命名規則
- 日付プレフィックス必須：`YYYY-MM-DD_ファイル名.md`
- 下書き・調査中は `research/`、確定・完成版は `outputs/`
- センシティブなファイルは Git にコミットしない（下記「.gitignore」参照）

### .gitignore（機密の取り扱い）
- `CFO/`・`CSO/` の outputs/research は**丸ごと除外**（請求書・契約書・顧客PII）。`.gitkeep` のみ追跡。
- `context/diary/`・`context/ideas/`・`context/references/` は除外（オーナー個人情報）。`.gitkeep` のみ追跡。
- `*_secret* / *_confidential* / *_機密* / *_秘密*`、`.env`、柱Dの納品前成果物・セッション情報も除外。
- ⚠️ **`context/STATE.md` は除外されない**（記憶として追跡・push 必須）。

### _index.md の運用ルール

ファイルを作成・更新するたびに **必ず** 該当役職の `_index.md` 成果物ログに追記する。

```markdown
| 日付 | ファイル名 | 種別 | 概要 | ステータス |
```

- 進行中タスクは完了後に削除しない → ステータスを「完了」に変更する
- ⚠️ **記事を書いたら、その場で台帳に追記する**（あとで点検で拾う前提にしない）。
  2026-09-30 と 2026-10-03 に、書いた直後の追記が飛んで**合計5本**が抜けた。どちらも
  日次点検で人が気づいて拾ったが、**サムネ検品に気を取られると毎回飛ぶ**。
  台帳は「どの記事をどういう判断で書いたか」の唯一の記録で、抜けると次のセッションが
  同じ題材を書いたり、同じ却下理由を踏み直したりする。
  ※`ops/check_requirements.py` の **R38** が直近2週間の記事を見て、台帳に無ければ BROKEN を出す
- 他役職の成果物を参照した場合、自分の `_index.md` のメモ欄に参照元を記載する
- CFO は `_index.md` に金額を記載しない（ファイル名のみ記録する）
- **`CMO/_index.md` と `context/STATE.md` の正本管理は code（Claude Code）専任**。外部ワーカーは編集しない。

### projects/ の使い方

複数役職が関与するタスクは必ず `projects/` に切り出す。サブフォルダは役職別（CMO/ CPO/）か
テーマ別（A_〇〇/ B_〇〇/）のどちらでも可。`brief.md` に採用理由を一言記載する。
開始時に `projects/_index.md` に追記し、完了後も削除せずアーカイブとして残す。

### context/ の使い方

| サブフォルダ | 格納するもの |
|------------|------------|
| `context/STATE.md` | 永続メモリ（最新状態・絶対制約・決定ログ） |
| `context/diary/` | 日記・日常の気づき・感情メモ（gitignored） |
| `context/ideas/` | アイデア・考え事・将来構想（gitignored） |
| `context/references/` | 参考資料・書籍メモ・外部情報（gitignored） |

タスク実行前に必ず参照し、オーナーの意図・背景を把握してから作業を開始する。

---

## 役職ルール

### 役職一覧と担当領域

| 役職 | 役割 | 主な成果物 |
|------|------|----------|
| CDO | 自動化・プロンプト設計・技術検証・役職管理・スキル整備 | プロンプト集、ツール、publisher、ガイド |
| CFO | 数字の正確性・契約・経費・事務 | 請求書、契約書、財務サマリ（gitignored） |
| CMO | マーケティング・コンテンツ企画・集客・note記事執筆 | note記事、SNS投稿、LP、英語版 |
| CPO | 教育コンテンツ・プロダクト設計 | スライド、テンプレート、手順書 |
| CSO | 顧客対話・営業・パイプライン管理 | 提案書、対話ログ、FAQ（gitignored） |
| CAO | 反響分析・トレンド調査・仮説構築・A/Bテスト設計（2026-05-30 新設） | 分析レポート、インサイト、監査結果 |
| CQO | 品質保証・検品・パイプライン生存監視（2026-09-05 新設） | 検品結果、異常の一次診断、要件監視 |
| CGO | グロース・海外流入導線の設計と保守（2026-09-05 新設） | SEO基盤、内部リンク、被リンク施策 |

### 役職間の情報フロー

```
オーナー（context/）
    ├─→ CAO：反響・市場・読者を分析 → CMO/CPO/CSO へインサイト供給
    ├─→ CSO：顧客ニーズ・商談情報 → CMO（マーケ）/ CPO（プロダクト）へ反映
    ├─→ CMO：コンテンツ企画・集客 → CPO（教材・セミナー）と連携
    ├─→ CPO：プロダクト設計・教材 → CFO（価格・契約条件）と整合
    ├─→ CFO：財務・事務管理 → CSO（見積・契約書）を提供
    └─→ CDO：全役職のツール・プロンプト・スキル整備 → 全役職を自動化支援
```

### 新役職の自動生成ルール（CDO 権限）

既存役職に当てはまらず、反復が見込まれ、役割を明確に定義できるタスクが発生した場合、
**CDO は承認不要で即実行してよい**（迷う場合は既存役職で対応＝増やさない方向）。
手順：`新役職名/{_index.md, research/, outputs/}` を作成 → `company.md` の構造/保存先テーブルを更新 →
オーナーへ報告。命名は C?O 形式（重複時は別名）。CAO はこのルールで新設された実例。

---

## code（主）× cowork（副）× 外部ワーカーの役割分担

`docs/role-division.md` / `docs/org.md` / `AGENTS.md` 参照。オーナー確定方針（2026-06-06/07）：

- **Claude Code（code）= 主担当・頭脳**：企画・執筆・整理・分析・台帳/STATE 正本管理・git/PR・
  公開パイプラインの設計と判断まで全部。`main` が canonical。
- **cowork = 副・ミラー環境**：code が物理的にできない「外部ネット／ブラウザ／セッション認証／
  定期実行／並列バッチ」の**実行だけ**を代行。独自に企画・執筆・判断・新規ブランチ作成はしない。
- **外部ワーカー（ChatGPT/Gemini等）**：`AGENTS.md` の作法で参加。最小権限、main直push禁止、
  自分の `worker/<name>-*` ブランチで作業し code がレビューして main へ収束。

### ops/ — エージェント間の非同期キュー

code ↔ cowork の構造化された指示・報告は `ops/` のファイルキューで行う（git に乗る）。

```bash
python3 ops/process_inbox.py list --to code      # 自分宛の未処理を一覧
python3 ops/process_inbox.py show 2026-06-07_001  # 詳細
python3 ops/process_inbox.py take 2026-06-07_001  # 着手（open→in-progress）
python3 ops/process_inbox.py done 2026-06-07_001 --result "5本揃えてcommit済み"  # 完了→processed/へ
python3 ops/process_inbox.py post --from code --to cowork --type instruction \
  --title "..." --body "..."                       # 新規投函
```

ファイル名 `YYYY-MM-DD_NNN_<from>_<to>.yaml`。inbox=code→cowork、outbox=cowork→code、
完了は processed/ へ move（削除しない）。1ファイル=1タスク、結果サマリ必須。

---

## 報告ルール

### 事実と意見を分ける

```
【事実】先月のYouTube登録者数は1,200人増加した。
【考察】コンテンツ投稿頻度を週2回に増やした影響と考えられる。
【提案】来月も同頻度を維持し、効果を検証することを推奨する。
```

### 出力形式
1. **要点** — 結論・変更サマリを最初に示す
2. **詳細** — 根拠・実装内容・補足説明
3. **次アクション** — ユーザーが取るべき手順や選択肢

> ただし「実行して」プロトコル実行時は **B11：報告は要点のみ**（結果1行＋必要な命令1ブロック）。

---

## 行動方針

### 自律的に進めてよい操作
調査（読み取り・検索）／整理・要約・構造化／下書き・設計・提案／コード作成・編集。

### 必ず事前に確認する操作
スクリプト・コマンドの実行（ビルド/テスト/`server.mjs`/`pipeline_server.mjs` 起動・curl 検証含む）／
外部アクセス・外部送信（API・Web取得・git push・PR作成）／破壊的操作（削除・上書き・大規模改修・git reset 等）。

> **例外**：下記「実行して」プロトコルに伴う commit & push は無確認で自動実行してよい（オーナー承認済み）。
> ただし削除・上書き・git reset 等の破壊的操作は例外に含めない。

### オーナーに渡すコマンドの書き方（2026-12-01・実害が出た）

**コマンドと同じ行に `#` の説明文を書かない。** 説明はコードブロックの外に書く。

2026-12-01、`bash ops/fix_header_images.sh      # 公開済み7本に見出し画像を後付け` と書いて渡したら、
`#` ごと引数として渡り、**手順1も手順2も `unrecognized arguments` で落ちて1本も直らなかった**
（ログ＝`ops/logs/header_fix_2026-12-01_111705.log`）。
オーナーは打ったのに、何も起きていない。

道具の側も直した（`ops/fix_header_images.sh` と `ops/fix_body_markup.sh`）＝
①`#` 以降は読まない ②知らない引数は黙って渡さず、その場で止めて打ち直し方を出す。
⚠️ 直す前の `sed 's/[^A-Za-z0-9_=-]*$//'` は**末尾の日本語を全部落として別の語に化けさせていた**
（`公開済み7本に…` → `公開済み7`）。`fix_body_markup.sh` 側は落ちずに
**「対象なし」で静かに終わる**ぶん、もっと質が悪かった。

書き方の型：

```
bash ops/fix_header_images.sh
```

公開済み7本に見出し画像を後付けします。

#### 追記（2026-12-03・2回目の実害）

**コードブロックに入れるのは、打つものだけ。** 確認結果・数字・状態の表示をコードブロックに入れない。

2026-12-03、push の確認結果を

```
HEAD        e7582e4c
origin/main e7582e4c   ← 一致
```

と書いて渡したら、オーナーはそれをターミナルに貼って
`HEAD: e7582e4c: No such file or directory` / `zsh: no such file or directory: origin/main`
が出た。**打つ必要のないものを打たせた。**

12-01 の `#` の件と原因は同じで、**こちらが「これは打つもの」「これは読むもの」を書き分けていない**。
オーナーから見れば、コードブロックは全部「貼る場所」に見える。

書き方の型：
- **打つもの** → コードブロック。1ブロックに1コマンド。説明はブロックの外。
- **読むもの**（確認結果・数字・ログの抜粋・比較） → コードブロックに入れず、
  本文か表で書く。どうしてもブロックが要るときは、**直前の行に「打つ必要はありません」と書く**。
- 1回の報告に**打つブロックは1つまで**。2つ並べると、どちらを打つか分からない。

### 完了時のルール
作業完了時は変更サマリと確認ポイントを提示し、**レビュー依頼（承認）** を出す（「実行して」時を除く）。

### Claude Code 運用の鉄則（かいちのAI大学「Claude Code」動画の学び・2026-07-08反映）
出典と詳細：`CAO/research/2026-07-08_かいちClaude Code動画_学びと設定反映.md`（動画全文＝`CAO/research/kaichi_youtube/`）。

- **3つの黄金律**：①**フォルダーを分ける**（プロジェクト/粒度でコンテキスト管理＝`projects/`・役職・`apps/`）②**まずプランから**（大規模/破壊的は出力前に設計・確認。Plan mode=shift+tab×2）③**検証ループを回す**（作る→テスト→修正。＝「実機検証なき"修正済み"宣言禁止」）。
- **課金の安全（¥0原則の補強）**：有料API/従量課金の発生源を持たない（サムネのGemini撤去は正解）。ツール作成時のAPI従量課金に注意。コストは意識して監視（`/cost`）。
- **機密の安全（4系統は必ず`.gitignore`）**：`.env`/`credentials.*`/SSH秘密鍵`id_*`/AWS鍵・`.pem`・`.key`。「全部コミットして」でも漏れない構造にする（設定済）。
- **破壊的コマンド禁止**：`rm -rf`等の不可逆操作は事前確認必須（governanceと一致）。
- **CLAUDE.md＝憲法/長期記憶**、**役員はサブエージェント化**（`.claude/agents/`）＝かいちの経営役員シリーズと同思想。当社差別化＝「教える」でなく「AIで無人運営している実例(done-by-AI)」。

### 経営哲学＝意思決定の背骨（溝口勇児式・全役職/全セッション適用）
正本：`docs/management-philosophy.md`（5つの柱＝選択/成長/運と縁/解釈/勇気）。運用OSは`context/STATE.md`。

- **選択**：曖昧な目標を禁止＝**数字と期限に落ちていない計画は計画ではない（解像度）**。全部やる＝何もやらない＝**トレードオフ（勝ち筋1本に集中）**。掲げたゴール（8/1初売上／10月末月¥10,000）を常に念頭に。
- **成長**：できない理由から入らない（心のサイドブレーキを引かない）。3問フィルタを通ったら即実行。無風の日を作らない（毎朝の自動実行＋週次の数字レビューを止めない）。
- **運と縁**：試行回数だけが確率を買う（毎日×世界配布）。読者に先に与えるGIVER。嘘つきは運と縁を逃す＝A5/事実検証は倫理かつ長期投資。
- **解釈**：コントロールできる側（コード・手順・打ち手）だけ直す＝**自責**（UI変更や検索アルゴリズムを嘆かない）。不都合な数字（フォロワー/売上0）から目を逸らさない。
- **勇気**：失敗は記録して次に使う消耗品（感情処理でなく構造3問＝何が/なぜ/次どう変える）。実機検証なき完了宣言禁止・URL報告なき公開禁止（高い要求水準）。
- ※炎上型アテンション・強引な組織運営は採らない（A5とブランド保護が上位）。

---

## 絶対制約（A1〜A7・毎セッション確認・`context/STATE.md` 由来）

| # | 制約 | 補足 |
|---|---|---|
| A1 | **外部ネット全面ブロック** | note.com・Google 等すべて HTTP 403。code からの直接投稿/取得/閲覧は不可 |
| A2 | **画像生成不可（code 側）** | 画像生成AIなし。code はサムネを作らない |
| A3 | **サムネはオーナー/cloudが取得（写真風で統一）** | フリー素材/画像AI/Canva 等。形式は全部「写真風」。code は記事に `[写真X]` placeholder を置くだけ。**全記事に必ず付ける**（2026-09-23確定・上の「実行して」プロトコル参照） |
| A4 | **PII禁止** | 具体的な地区名・町名・住所はファイル・記事・メモに一切書かない（市レベルまでOK） |
| A5 | **テンプレ・適当・誇張NG** | 「Xには、Yがある」連発／同日内重複／「世界唯一」断定 すべて禁止 |
| A6 | **同パターンの英語要約2連続NG** | "If you make things..." 型反復禁止 |
| A7 | **コンテナは使い捨て** | commit & push しない限り消える。STATE.md への記録＋push 必須 |

---

## 「実行して」プロトコル v2（自動実行・オーナー承認済み）

オーナーが **「実行して」**（または「実行」「今日の分」「今日の記事書いて」など）と言ったら、
以下を **承認不要で自動実行** する。

1. **記憶を読む**：`context/STATE.md` と `CMO/_index.md` を最初に確認（STATE.md はフックが自動ロード済み）
2. **対象日の特定**：`CMO/outputs/` で 2本揃っていない最も近い日付を対象に
   - 2本未満 → 不足分を作成して 2本に揃える／2本揃っている → 次の未完成日へ
3. **デフォルト動作 = 対象日分の note 記事を 2 本作成**（CMO主導・CAOが事前選定）
   - **本数：2本厳守**（少なくも多くもない）／**2本のうち1本は食**（オーナー確定 2026-09-23）
     ⚠️ **2026-10-02 追加：「全国のお取り寄せ（B級グルメ）」は、富山の2本とは別枠で毎日1本**
     （オーナー確定 2026-10-02「**富山の紹介は紹介、お取り寄せはお取り寄せとして紹介**」）。
     富山の食枠を置き換えない＝**富山2本＋お取り寄せ1本**。サムネを見る本数は1本増える。
     **混ぜない**＝お取り寄せ記事に「富山から見ると」のような比較を入れない。その土地のものとして閉じる。
     （当初この2本を混ぜて書いてオーナーに差し戻された。富山の記事は富山の記事として別に書く）
     （オーナー「毎日、このシリーズ続けて／他にも取り寄せのおいしいものを調べて／b級料理」）。
     題材候補と角度のローテーションは `CAO/research/2026-10-02_お取り寄せB級グルメ_題材候補リスト.md`。
     **守ること**＝①**code は外部ネットを見られない（A1）ので、確かめられないことは本文に書かない**
     （発祥年・価格・製造元・店数・順位は原則すべて書かない）②**食べていないものの味は書かない**。
     食べたら味の記事を別に書く＝**2本で1組**にして続きを作る ③**角度を2日続けない**
     （箱で成立するか／出自が地味／地元での位置づけ／他県との比較／現地と箱の差／富山から見ると）
     ④「まだ食べていない」の断りを**毎回同じ位置・同じ長さで書かない**（それ自体がテンプレになる＝A5）
     ⑤**富山と比べない**（上記のとおり混ぜない）。R18 は、このシリーズだけ
     「**タグに書いた都道府県が本文に出てくるか**」で判定する（富山語の有無では見ない）
     ※旧「5本厳守」から変更。実績はずっと2本/日で、記載だけが5本のまま残っていた。
       1本ずつサムネを確認して出せる本数がこれ、という理由で2本に確定した。
   - **同一カテゴリ2日連続を回避**／一次観察（高岡住人視点）を優先
   - **本文は最低10,000字（オーナー確定 2026-10-02「noteの記事の文字数は最低10000文字に修正して」）。**
     これまでは本文600〜1,000字（英語要約込みで2,000〜2,900字）だった＝**15倍**になる。
     ⚠️ **水増しで字数を作らない（A5）。** 10,000字を内容で埋める方法は2つしかない:
       ①ひとつの題材を深く掘る＝出自・作り方・地域差・体験。**ただし code は A1 で調べられない**ので、
         確かめられないことを足して伸ばすのは禁止。
       ②**複数の題材を1本にまとめる（テーマ記事）**＝いまの「1本1題材」から形を変える。
         実例＝`2026-10-01_note記事_ふつうのものの話を200本`（**28本の既公開記事を実際に開いて
         中身から書き、本文10,254字**。想像で足していない）。
     ※`ops/check_requirements.py` の **R37** が公開キューを見て、10,000字未満なら BROKEN を出す
     ※R37 は長さしか見ない。**水増しかどうかは人が読むしかない**
   - 本文はそのまま貼れる完成稿。**英語要約を併記**（記事ごとに別パターン）
     ⚠️ **英語要約は `## 本文` の ``` ブロックの中に置く**（末尾に `――――――――――` +
     `【English】` 見出し＋本文）。publisher はこのブロック**だけ**を note に貼るので、
     `## English Summary` セクション（ブロックの外）に書くと **note 上は日本語だけ**で公開される。
     2026-09-30 に全件で数えて判明＝**9/1以降の60本が全滅・累計141本が英語なしで公開**されていた。
     8月までは本文末尾に入っていた（＝届いていた）のに、書き方が変わったのを誰も数えていなかった。
     ※`ops/check_requirements.py` の **R36** が全記事の本文ブロックを見て、英文が無ければ BROKEN を出す
     ※直す道具＝`python3 ops/inline_english.py --go`（md）／`bash ops/backfill_english.sh --go`（公開済みの note 側）
   - ⚠️★★★**本文に `★` `⚠️` を入れない（2026-11-29 オーナー指摘「記事の文章が読みづらい」）。**
     `★` `★★` `★★★` は**検証ノートで使う自分用の記号**で、**読者には意味が伝わらない。**
     ⚠️**2026-10-27〜11-14 に、これが本文ブロックへ混ざったまま 47本公開された**＝
     11月の記事は**本文の行の49%（最新は78%）が ★ で始まり、84%が太字**になっていた。
     ★★**5月〜10月26日の410本は 0% だった**＝元のスタイルではなく、code が持ち込んだ癖。
     ★★★**太字が84%なら、強調していないのと同じ**（どこを読めばいいか分からない）。
     **太字は1節に1か所まで**（★0%時代の実測＝本文の行の5%）。
     「確かめていない」という留保は**文章として書く**（記号に頼らない）＝意味は一字も減らさない。
     ※`ops/check_requirements.py` の **R52** が本文ブロックを見て、`★` があれば BROKEN を出す
     ※直す道具＝`python3 ops/clean_body_markup.py --go`（md）／
       `bash ops/fix_body_markup.sh --all`（公開済みの note 側・`ops/body_markup_todo.tsv`）
   - 記事末尾に **「事実検証ノート」**（✅確実/⚠️要確認/諸説あり）を必ず付ける
   - **`## ハッシュタグ` ブロックを必ず付ける（5〜8個）**。note ではタグがタグページ・おすすめ経由の
     主要な発見経路で、無いと**タグ0個で公開され reach が直接落ちる**。
     2026-08-22〜09-18 に書いた約25本はこれが抜けていた（publisher はブロックの有無でしか判断しない）。
     構成の目安＝**題材語／富山（＋高岡・氷見など市レベル）／カテゴリ（食・暮らし等）／季節／`#japan` `#Toyama`**。
     ⚠️ **`#毎日note` を必ず入れる（2026-10-02 追加）。** 公開207本のタグを集計したら**0本**だった。
     note でいちばん大きいタグ面のひとつで、**一日2本という事実にも合う**。タグページは note の
     主要な発見経路なので、ここに載らないのは取りこぼし。
     ※中身に合わないタグは足さない（`#今日の学び` 等は付けない）。合うものだけ。
     英語タグを必ず1〜2個入れる＝North Star が海外読者のため。
     ※`ops/check_requirements.py` の **R23** が公開キューを見て、タグ無し・5個未満なら BROKEN を出す
   - **サムネ：全記事に必ず付ける（オーナー確定 2026-09-23）。**
     キューに入れる前にサムネを決める（R32）。
     ⚠️**2026-11-28 訂正**：ここには長く「note の見出し画像は**公開したあとから付けられない**」と
     書いてあったが、**これは誤り**。`bash ops/fix_header_images.sh`（中身は
     `CDO/outputs/note_publisher/set_header_image.py`）で**公開済みの記事にもあとから付けられる**。
     実測＝`ops/header_image_todo.tsv` の **131本が DONE**（直近は 2026-11-16 に4本、11-18 に1本）。
     **付けられないのは「画像が無いとき」であって、「公開したあと」ではない。**
     ★それでも**キューに入れる前に決めるほうがよい**ことは変わらない＝
     公開時に付けば1回で済むが、あとから付けるとオーナーの Mac でもう一度ブラウザを開くことになる。
     判定基準＝**題材が合っていれば採用する**。ぴったりの構図でなくてよい
     （例：白菜の記事に畑で育っている株の写真＝採用。ずれている点は事実検証ノートに書く）。
     **落とすのは「明らかに別物」のときだけ**（そば記事に乾麺の束／豚汁で椀に具が見えない／
     本文と違う器具・生き物の別の成長段階など）。落としたら**必ず語を変えて取り直す**。
     **ただし次の3つは、題材が合っていても必ず落とす**（2026-09-23 に実例が出た）：
       ① **人物の顔が写っているもの**（とくに子ども）＝A4・肖像。獅子舞の写真がこれで落ちた。
       ② **店名・業者名・電話番号などの連絡先が読めるもの**＝衣替えで「桐タンス更生」の
          広告看板（電話番号入り）が来た。
       ③ **他県の特定施設が主題のもの**＝用水路で「琵琶湖疏水記念館」の建物が来た。
          （風景として他県が写るのは可。**施設名が主題**なのが駄目）
       ④ **個人名が読める物**＝怪談で永代提灯（奉納者名が何十個も読める）が来た。A4。
       ⑤ **絵画・イラスト**＝日焼けでゴッホの油彩が来た。A3＝写真風で統一。
       ⑥ **政治的な掲示物**＝回覧板で政党ポスター（候補者2名の顔＋住所表示）が来た。
          顔だけでなく、**政治的立場を示すものは題材が合っていても使わない**（ブランド保護）。
       ⑦ **加工・合成された画像**＝障子でドロステ効果の渦巻き合成が来た。実写ではない。
     ※①〜⑦は「題材が合っていても落とす」型。**落としたら必ず語を変えて取り直す**（無サムネにしない）。
     ※`fetch_thumbnails_wikimedia.py` の `UNUSABLE_NAME_HINTS` が、
       ファイル名の時点で分かるもの（商品パッケージ/奉納物/便所/ホテル名入り）を先に落とす。
     ※従来 code が使っていた「誤サムネより無サムネが正」は**廃止**。9月の30本中11本が
       無サムネで出ており、これは指示（サムネつきで毎日）に反していた。
     ※`_no_auto`（無サムネ確定）は**原則使わない**。使うのは公開済みで後から付けられない記事だけ。
   - **マガジン：記事情報に `- マガジン: 高岡の食／北陸の暮らし` の行を必ず書く（2026-09-23 追加）。**
     publisher がこの行を読んで、公開の瞬間に note のマガジンへ入れる。
     既存のマガジンは5つ＝**高岡の食 / English Articles / 高岡・富山を歩く / 仕事とAI / 北陸の暮らし**。
     1記事あたり1〜2つ。**`English Articles` には自動で入れない**（英語版投稿用で判断が要る）。
     ※これが無いと**どのマガジンにも入らずに公開**され、後から1本ずつブラウザで入れる作業になる。
       実際、5つ作ってあるのに **196本が1本も入っていなかった**（編成リストは 2026-06-29 に
       できていたが、オーナーが手でクリックする前提だったので86日間動かなかった）。
     ※`ops/check_requirements.py` の **R32** がキューを見て、指定が無ければ BROKEN を出す。
   - クロスポスト素材（Reddit/X/EN）を生成（`gen_all.py` 等）
4. **保存**：`CMO/outputs/YYYY-MM-DD_note記事_*.md`（＋英語版は `CMO/outputs/EN/`、素材は `EN/outputs/`）
5. **記憶を更新**：`CMO/_index.md` の成果物ログと `context/STATE.md`（最新状態・次にやること・決定ログ）
6. **無確認で自動 commit & push**
7. 完了報告（要点のみ＝結果1行＋必要な命令1ブロック）

### 公開（オーナー/cowork 側の作業・code はできない）

| 種類 | コマンド |
|---|---|
| 写真あり公開 | `python3 prepare_photos.py --then-publish --count N --date YYYY-MM-DD` |
| 写真なし公開 | `python3 publish_to_note.py --text-only` |
| 指定記事 | `python3 publish_to_note.py --article <path>` |

> ⚠️ 自動公開には安全ガードあり（未来日付ブロック・テスト記事フィルタ・重複チェック・1日最大5本(上限)・
> 並列実行防止）。2026-06-12 の重複/テスト記事インシデント以降、棚卸し完了まで自動公開は慎重運用。

---

## Prompt Variants

### team_prompt.txt — 4-role document creation team
- Roles: 企画（Planning）→ 本文（Body）→ 要約（Summary）→ チェック（Review）
- Shared rules: preserve content, explain jargon, infer intent, output single final version

```bash
./team_copy.sh    # Copy to clipboard (macOS/pbcopy)
./team_show.sh    # Print to stdout
```

### CDO スキル — chinakorea-magazine-monthly
毎月1日（または「マガジン作って」）に中国語6記事＋韓国語6記事の月刊マガジンを Word 出力。
定義：`CDO/outputs/skills/chinakorea-magazine-monthly/SKILL.md`。

---

## Node サーバー

### server.mjs（agent-gateway）
依存ゼロ（`node:http` のみ）の JSON API。`GET /health`・`GET /version`・`POST /echo`（不正JSONは400）・
その他404。ログ `METHOD /path STATUS msms`。起動 `node server.mjs`（`PORT` で変更）。詳細は `README.md`。

### pipeline_server.mjs
iPhone 操作対応パイプラインサーバー（柱D＝案件検索/納品）。`PIPELINE_PORT`（既定3001）、
`PIPELINE_TOKEN`（必須）で認証。`GET /`（操作HTML）・`/status`・`POST /search`・`POST /deliver`・
`/results`・`/log`。対象は `projects/2026-04-08_月30万自動化/D_エクセル入力スクレイピング/`。

> いずれも実行・curl 検証は「必ず事前承認」を取る。

---

## CI / GitHub Actions

| ワークフロー | トリガー | 内容 |
|---|---|---|
| `pages.yml` | push to `main` / 手動 | `tavern.html` を GitHub Pages（`_site/index.html`）にデプロイ |
| `note-thumbnails.yml` | `CMO/outputs/**` 変更時 / 手動 | クラウド（ネット可）で note サムネを Gemini(Imagen3)→Pexels の順に生成し `thumbnails/` にコミット。キーは Repo Secrets（`GEMINI_API_KEY`/`PEXELS_API_KEY`）。bot は `thumbnails/` のみ触るため push ループにならない |

---

## Active Project: 月30万自動化（¥300K/Month Automation）

**目標**: 月収¥300K（2026-04〜06）／**ランニングコスト**: ¥5,800/月
**関与役職**: CMO, CPO, CSO, CDO, CAO ／**フォルダ**: `projects/2026-04-08_月30万自動化/`

### 4つの柱

| 柱 | サービス | 単価 | 備考 |
|----|---------|------|------|
| A  | SEOライティング代行 | ¥15K/記事 | 20本/月目標 |
| B  | SNS運用代行 | ¥50K/社 | 6社目標 |
| C  | テンプレート販売 | ¥500〜¥10K | note/BOOTH（Vol.1販売中） |
| D  | エクセル入力/スクレイピング | — | `pipeline_server.mjs` で iPhone 操作 |

> なお現在の運用上の最優先は **note 記事による高岡・氷見・富山の海外発信**（`AGENTS.md` North Star）。

---

## ユーザー情報

- **名前**: 藤森徹次
- **会社**: 北陸電力送配電
- **環境**: 会社PC使用のため、ローカルにWindowsデスクトップアプリは使用不可
- **希望スタイル**: タスクに応じてエージェントを召喚し、自律的に作業を進める
- **役職**: 事務職
- **主な用途**: 日本語で指示してPythonコードを生成（ノーコード的な使い方）
- **技術レベル**: 初心者〜中級（基本的なコードは読める）
- **よく使うツール**: PowerPoint、Excel等のOfficeソフト
- **年齢**: 55歳
- **興味・関心**: 転職、新規起業、エンジェル投資
- **調査依頼**: 上記3テーマについてエージェントによる定期調査を希望
- **調査エリア**: 富山県高岡市（エリア限定）
- **転職・起業**: 具体的なアイデアなし（情報収集・探索段階）
- **エンジェル投資**: 国内スタートアップ企業が対象、試験的投資額は約50万円
- **現在の年収**: 約800万円（総額）
- **調査結果保存先**: `reports/` フォルダにMarkdown形式で保存
- **調査頻度**: 毎日・前日との差分（新情報）を提案
- **健康状態**: 歩行が苦手なため、リモートワーク・在宅勤務・在宅起業を優先的に検討

## Notes

- All shell scripts use `#!/bin/zsh` or `#!/bin/bash` with `set -e`; macOS パス前提のものあり（`pbcopy` 等）。
- All prompts and document output are in Japanese.
- Sensitive files (invoices, contracts, customer PII, owner diary/ideas) must not be committed to Git（.gitignore 管理）。
- `inject_js/n<id>.js` は各 note 記事用のブラウザ inject スクリプト（cowork 公開で使用）。
</content>
