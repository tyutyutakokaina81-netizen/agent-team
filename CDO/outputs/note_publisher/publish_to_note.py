#!/usr/bin/env python3
"""
note 自動公開ヘルパー（オーナーのMacで実行する）

CMO/outputs/ の最新note記事(.md)を読み込み、note.com に Playwright で投稿する。
柱D と同じ「初回ログインのみ手動、以後セッション再利用」モデル。

使い方:
  # 初回セットアップ（一度だけ）
  ./setup.sh

  # 初回ログイン（一度だけ。Chromiumが立ち上がるので手動でnoteにログイン）
  python publish_to_note.py --login

  # 公開（基本形：CMO/outputs/の最新記事を、写真ディレクトリを指定して投稿）
  python publish_to_note.py --photos ~/Pictures/note/2026-05-28/

  # 特定記事を指定して公開
  python publish_to_note.py --article CMO/outputs/2026-05-28_note記事_xxx.md --photos ~/Pictures/note/2026-05-28/

  # ドラフト保存だけ（公開ボタンは押さず、最終確認のため）
  python publish_to_note.py --photos ... --draft

写真ディレクトリの命名規則:
  photo_01.jpg, photo_02.jpg, ...  → [写真①], [写真②], ... に順番に対応
  photo_01.jpg がサムネ(見出し画像)になる
"""
from __future__ import annotations  # macOS 既定の Python 3.9 で `str | None` が
# TypeError になるのを防ぐ（2026-09-18: ops/_note_url.py がこれで落ち sell_flow が止まった）

import argparse
import re
import sys
import json
from pathlib import Path
from datetime import datetime

# ★2026-09-25: ここは import 時点で sys.exit していた。そのため **Playwright の無い環境から
#   この中の純粋な関数（題材の重複判定など）を呼べず、検査側が同じ判定を別実装で持つことになり、
#   実際に食い違った**（ops/check_requirements.py の R26 が「重複なし」と言った記事を、
#   公開側のゲートが重複として弾いた）。判定の実装が2つあれば、いつか必ずずれる。
#   ブラウザを使う時点で止めれば十分なので、import は通す。
try:
    from playwright.sync_api import sync_playwright
except ImportError:                       # noqa: BLE001
    sync_playwright = None

def _require_playwright():
    """ブラウザ操作の直前に呼ぶ。未インストールならここで止める。"""
    if sync_playwright is None:
        sys.exit("Playwrightが未インストールです。setup.sh を実行してください。")

REPO_ROOT = Path(__file__).resolve().parents[3]
ARTICLES_DIR = REPO_ROOT / "CMO" / "outputs"
PROFILE_DIR = Path.home() / ".note_publisher_profile"   # 永続プロファイル（OAuth状態も含めて全部保存）
NOTE_LOGIN_URL = "https://note.com/login"
NOTE_NEW_URL = "https://note.com/notes/new"
# note はエディタを editor.note.com へ移行中（2026-07 UI変更で /notes/new が一覧へリダイレクトする事象を確認）。
# 上から順に試し、タイトル欄が出た入口を採用する。
NOTE_NEW_URL_CANDIDATES = [
    "https://editor.note.com/new",
    "https://note.com/notes/new",
    "https://note.com/new",
]
# タイトル欄のセレクタ（旧UI input/textarea ＋ 新エディタの contenteditable も拾う）
TITLE_SELECTOR = (
    'textarea[placeholder="記事タイトル"], '  # 2026-07 新エディタ実測の本命
    'input[placeholder*="タイトル"], textarea[placeholder*="タイトル"], '
    '[contenteditable="true"][data-placeholder*="タイトル"], '
    'h1[contenteditable="true"], div[role="textbox"][aria-label*="タイトル"]'
)

AUTHOR_ID = "safe_canna441"
# 既公開記事のローカル台帳（公開成功のたびに本スクリプトが自動追記する）。
# note上の全記事はカバーしない（seedは台帳由来の一部のみ）ため、これは第1層の高速チェック。
# 第2層＝公開直前の note 検索（online_dedup_check）が最終ゲート。
REGISTRY_PATH = Path(__file__).resolve().parent / "published_registry.json"


# ---------- 重複ゲート（2026-06-12 重複公開インシデント対策・2026-07-04 実装） ----------

def _norm_title(s: str) -> str:
    """タイトル比較用の正規化（空白・記号を除去して casefold）"""
    s = re.sub(r"\s+", "", s)
    s = re.sub(r"[「」『』【】\[\]（）()｛｝{}、。，．,.!！?？:：;；・･\-ー—–〜~…※★☆|｜/／\\]", "", s)
    return s.casefold()


def _titles_match(a: str, b: str) -> bool:
    """正規化後の完全一致、または両者12文字以上での包含を重複とみなす"""
    na, nb = _norm_title(a), _norm_title(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    if len(na) >= 12 and len(nb) >= 12 and (na in nb or nb in na):
        return True
    return False


def _topic_key(title: str = "", md_path: "Path | None" = None) -> str:
    """題材キーワードを取り出す（2026-07-05 追加・タイトルが違う同一題材の重複を捕捉するため）。
    優先度: ①mdファイル名の `_note記事_<題材>_` セグメント ②md本文の `## 題材キーワード` ブロック。
    どちらも無ければ空文字（＝題材照合しない＝誤検知を出さない安全側）。
    タイトル先頭語からの推測は誤検知が多いので使わない。"""
    if md_path is not None:
        m = re.search(r"_note記事_([^_]+)_", Path(md_path).name)
        if m:
            return _norm_title(m.group(1))
        try:
            text = Path(md_path).read_text(encoding="utf-8")
            km = re.search(r"##\s*題材キーワード.*?\n```\n(.+?)\n```", text, re.S)
            if km:
                return _norm_title(km.group(1).splitlines()[0])
        except Exception:
            pass
    return ""


def load_registry() -> list:
    if REGISTRY_PATH.exists():
        try:
            return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
        except Exception:
            return []
    return []


def registry_check(title: str):
    """ローカル台帳との重複チェック。ヒットしたエントリ or None"""
    for e in load_registry():
        if _titles_match(title, e.get("title", "")):
            return e
    return None


def registry_topic_check(topic_key: str):
    """題材キーワードの重複チェック（タイトルが異なっても同一題材を捕捉）。
    台帳エントリの `topic` フィールドと完全一致（正規化後）した最初のエントリを返す。
    topic_key が空、または台帳側に topic が無い場合は照合しない（誤検知回避）。"""
    if not topic_key:
        return None
    for e in load_registry():
        et = _norm_title(e.get("topic", "") or "")
        if et and et == topic_key:
            return e
    return None


def registry_add(title: str, url: str, topic: str = ""):
    """公開成功後に台帳へ自動追記（自己保全。次回以降の第1層ゲートになる）"""
    reg = load_registry()
    entry = {
        "title": title,
        "url": url,
        "recorded_at": datetime.now().isoformat(timespec="seconds"),
    }
    if topic:
        entry["topic"] = topic
    reg.append(entry)
    REGISTRY_PATH.write_text(
        json.dumps(reg, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"📒 published_registry.json に追記しました（{len(reg)}件）")


# ---------- 題材(トピック)重複ゲート（2026-07-07 追加・タイトル違いの同一題材を捕捉） ----------
# 背景: タイトル照合だけでは「氷見牛は地元でも…」と「氷見牛は里山で…」のような
#   タイトル違いの同一題材を素通りさせた（実インシデント）。題材トークンでも判定する。
TOPIC_STOPWORDS = {
    "富山", "高岡", "氷見", "富山県", "高岡市", "氷見市", "富山市", "富山湾", "北陸",
    "保存版", "ガイド", "決定版", "完全版", "まとめ", "前編", "後編", "北前船",
    # ★2026-11-14 追加: **ありふれた動詞は題材ではない。**
    #   実害＝「粕汁：酒を搾ったあとに残ったものを、食べる」が
    #   「冬じゃない。富山湾の岩ガキは、夏に食べる牡蠣だ。」と**「食べる」だけで衝突**し、
    #   R26 が BROKEN を出した。題材はまったく違う。
    #   ★**数えてから入れた**＝「食べる」は公開276本中**10本**のタイトルに出る。
    #     （比較: 「漬ける」1本／「飲む」1本／「作る」2本＝あれらは一回性だったので、
    #      たくあんのときは**自分のタイトルのほうを直した**。今回は数が違う。）
    #   ⚠️ここに入れるのは**題材になりえない語だけ**。迷ったら入れない。
    "食べる", "作る", "飲む",
}


# 2026-09-07 表記ゆれ辞書（CQO指摘・高1／2026-09-06「黒作り vs 黒造り」の教訓の機構化）。
# トークンは文字列一致で比べるため、**同じ題材の別表記は重複として検出できなかった**。
# 実例: 未公開ドラフト「富山のころ柿」と新稿「干し柿」は同一題材だが、文字が重ならず素通りする。
# 左を右に正規化してから比較する。新しい表記ゆれに気づいたらここに足す（1行=1組）。
TOPIC_SYNONYMS = {
    # ★2026-12-08: `いちご煮` はひらがな＋漢字混じりで _topic_tokens が拾わない（だし割りと同じ型）。
    "いちご煮": "いちご煮",
    "苺煮": "いちご煮",
    # ★2026-12-07: `だし割り` はひらがな＋漢字混じりで _topic_tokens が拾わない
    #   （あんかけスパゲティと同じ型）。表記ゆれ2つをここに入れてトークン化させる。
    "だし割り": "だし割り",
    "出汁割り": "だし割り",
    # ★2026-12-05 追加: **小書き仮名ひとつで、ゲートをすり抜ける。**
    #   `あんかけスパゲティ` を12-02の題材に選びかけたが、
    #   **2026-11-14 に『…愛知・あんかけスパゲッティ（お取り寄せ㊴）』として公開済み**だった。
    #   違いは `ッ` 一文字。しかも _topic_tokens は
    #   **ひらがな＋カタカナ混じりの語を落とす**ので（漢字なし／純カタカナでもない）、
    #   既公開側も新規側も**どちらもトークンにならず、ゲートは何も比べていなかった**。
    #   ＝この題材に関しては、重複を止める仕組みがどこにも無かった。
    #   見つけたのは published_registry への `あんかけ` の grep で、ゲートではない。
    #   ★ここに両方の綴りを登録すると、TOPIC_SYNONYMS は**タイトル全体への部分一致**でも
    #     引かれるので、以後どちらの綴りでもトークンになる。
    "あんかけスパゲッティ": "あんかけスパゲティ",
    "あんかけスパゲティ": "あんかけスパゲティ",
    # ★2026-11-14 追加: **題材語が2文字以下か、ひらがなだけだと、ゲートに一度も載らない。**
    #   _topic_tokens は「3字以上」かつ「漢字を含む or 3字以上カタカナ」しか拾わないので、
    #   `粕汁`(2字) `出汁`(2字) `結露`(2字) `ちくわ`(ひらがな) `おやき`(ひらがな)
    #   `湯たんぽ`(ひらがな) は**すべて素通りしていた**。
    #   実測＝「粕汁：…」のトークンは {酒を搾ったあとに残った, 食べる} だけで、**粕汁が無い**。
    #   ★★**つまり、これらの題材は「次に誰かが同じものを書いても重複と判定されない」。**
    #     銀杏（ぎんなん）で踏みかけたのと同じ型で、R15 は「何かトークンがある」としか
    #     見ないので **OK を返してしまう**（R15 の合格は、題材語が載っている保証ではない）。
    #   ⚠️**1文字の題材語（霜・畳など）はここに入れられない**＝部分一致で引くため、
    #     「霜」を入れると「霜降り」「初霜」まで巻き込む（「電気」で同じ失敗をしている）。
    #     1文字題材は、この仕組みでは守れないと分かったうえで残す。
    # ★2026-11-15 追加（新記事を書くたび、ここに題材語を足す＝R15 は守ってくれない）
    "もやし": "もやし", "萌やし": "もやし",
    "物置": "物置", "物置小屋": "物置",
    "じゃこ天": "じゃこ天", "雑魚天": "じゃこ天",
    "春菊": "春菊", "しゅんぎく": "春菊", "菊菜": "春菊",
    "踏切": "踏切", "遮断機": "踏切",
    "きりたんぽ": "きりたんぽ", "切りたんぽ": "きりたんぽ",
    "高野豆腐": "高野豆腐", "凍り豆腐": "高野豆腐", "しみ豆腐": "高野豆腐",
    "電柱": "電柱", "電線": "電柱",
    "瓦そば": "瓦そば", "茶そば": "瓦そば",
    "大学芋": "大学芋", "大学いも": "大学芋",
    "カーブミラー": "カーブミラー", "道路反射鏡": "カーブミラー",
    "餃子": "餃子", "ぎょうざ": "餃子", "ギョウザ": "餃子", "ギョーザ": "餃子",
    "焼き餃子": "餃子",
    "冬支度": "冬支度", "雪囲い": "雪囲い",
    "白鳥": "白鳥", "はくちょう": "白鳥", "ハクチョウ": "白鳥",
    "厚揚げ": "厚揚げ", "生揚げ": "厚揚げ",
    "ソースカツ丼": "ソースカツ丼",
    "粕汁": "粕汁", "かす汁": "粕汁",
    "ちくわ": "竹輪", "チクワ": "竹輪", "竹輪": "竹輪",
    "出汁": "出汁", "だし汁": "出汁",
    "結露": "結露",
    "おやき": "おやき",
    "湯たんぽ": "湯たんぽ", "ゆたんぽ": "湯たんぽ",
    "ころ柿": "干し柿", "枯露柿": "干し柿", "つるし柿": "干し柿",
    "黒作り": "黒造り", "くろづくり": "黒造り",
    "ますのすし": "鱒寿司", "マスノスシ": "鱒寿司", "鱒ずし": "鱒寿司",
    "ホタルイカ": "蛍烏賊", "ほたるいか": "蛍烏賊",
    "シロエビ": "白えび", "白エビ": "白えび", "しろえび": "白えび",
    "ノドグロ": "のどぐろ", "喉黒": "のどぐろ",
    "ブラックラーメン": "富山ブラック",
    "初冠雪": "冠雪",
    # 2026-09-07 追加(CQO指摘・中1)。純ひらがなの主題語は _topic_tokens の
    # 「漢字を含む or 3字以上カタカナ」条件で落ちるため、辞書に載せないと重複判定に一切現れない。
    # 実測: 「ぎんなん：街路樹に実る、拾って食べるもの」のトークンは {街路樹に実る, 拾って食べる} だけだった。
    "ぎんなん": "銀杏", "ギンナン": "銀杏", "いちょう": "銀杏", "イチョウ": "銀杏", "公孫樹": "銀杏",
    "消雪パイプ": "消雪", "融雪": "消雪", "流雪溝": "消雪", "消雪": "消雪",
    # 2026-09-11 追加。R15（主題語が重複ゲートに載っているか）が新規記事で即座に検知した。
    # 「なめこ：ぬるぬるしているほうが、いい」はトークンが**空集合**になり、重複判定に一切現れなかった。
    "なめこ": "なめこ", "ナメコ": "なめこ", "滑子": "なめこ",
    "防災行政無線": "防災無線", "防災無線": "防災無線", "屋外拡声器": "防災無線", "夕方のチャイム": "防災無線",
    # 2026-09-12 追加。R15（主題語が重複ゲートに載るか）を通すため、新記事の主題語は必ずここに入れる。
    "さつまいも": "焼き芋", "サツマイモ": "焼き芋", "薩摩芋": "焼き芋", "焼き芋": "焼き芋", "焼きいも": "焼き芋",
    "紅葉": "紅葉", "もみじ": "紅葉", "こうよう": "紅葉", "ナナカマド": "紅葉",
    # 2026-09-13 追加（新記事の主題語は必ず登録＝R15を通す）
    "秋刀魚": "秋刀魚", "さんま": "秋刀魚", "サンマ": "秋刀魚",
    "水力発電": "水力発電", "水力発電所": "水力発電",
    # 2026-09-13(CQO指摘・中9): 当初「電気」を登録したが、_topic_tokens は辞書キーを
    # **タイトル全体への部分文字列**で引くため、将来の「太陽光発電」「静電気」「電気自動車」
    # 「風力発電」まで水力発電と衝突し、**公開が止まる**（topic_conflict は公開を中断する）。
    # 「既存記事に誤マッチしない」の確認は後ろ向きだけで、前方向の誤爆を見ていなかった。
    # 主題語ではなくタイトル固有句を登録して、R15を通しつつ誤爆を避ける。
    "冬に降った雪でできている": "水力発電",
    # 2026-09-14 追加。2字語（仏壇/神棚）は _topic_tokens の len<3 で落ちるため辞書登録が必須。
    # 前方向の誤爆確認（CQO指摘・中9の再発防止）: 「おはぎ」「ぼたもち」「仏壇」「神棚」「位牌」は
    # いずれも部分文字列として無関係な題材に現れない（「彼岸」は既存の彼岸花と衝突するので登録しない）。
    "おはぎ": "おはぎ", "ぼたもち": "おはぎ", "ボタモチ": "おはぎ", "牡丹餅": "おはぎ", "御萩": "おはぎ",
    "仏壇": "仏壇", "位牌": "仏壇", "神棚": "神棚",
    # 2026-09-15 追加。里芋は2字で len<3 に落ちるため登録が必要。
    # 前方向の誤爆確認: 「里芋」「さといも」「用水路」「流雪溝」はいずれも無関係な題材の
    # 部分文字列にならない（「用水」単体は「用水池」等に当たりうるので登録しない）。
    "里芋": "里芋", "さといも": "里芋", "サトイモ": "里芋", "親芋": "里芋", "子芋": "里芋",
    "用水路": "用水路", "農業用水": "用水路", "流雪溝": "流雪溝",
    # 2026-09-16 追加。**「蕎麦」は登録しない**＝既出「福井まで辛い蕎麦を食べに行く話」と衝突して
    # 公開が止まる（CQO中9で学んだ前方向の誤爆）。タイトル固有の「新蕎麦」だけ登録する。
    # 「とんぼ」も登録しない＝将来の「とんぼ玉」（富山はガラスの街）と衝突するため。
    "新蕎麦": "新蕎麦", "しんそば": "新蕎麦",
    "赤とんぼ": "赤とんぼ", "アキアカネ": "赤とんぼ", "赤トンボ": "赤とんぼ",
    # 2026-09-17 追加。あけびは純ひらがな3字で _topic_tokens の条件（漢字含む or 3字以上カタカナ）に
    # 落ちるため登録が必要。前方向の誤爆確認: 「あけび」「アケビ」「木通」「運動会」はいずれも
    # 無関係な題材の部分文字列にならない（「運動」単体は「運動不足」等に当たるので登録しない）。
    # 「木通」も外した＝機械確認で「木通しの良い部屋」に誤マッチした。実在しにくい語ではあるが、
    # 誤マッチのコストは**公開が止まる**ことなので、あけび/アケビだけで足りる以上登録しない。
    "あけび": "あけび", "アケビ": "あけび",
    "運動会": "運動会", "体育大会": "運動会", "体育祭": "運動会",
    # 2026-09-18 追加。松茸は2字で len<3 に落ちるため登録が必要。
    # 前方向の誤爆確認済み: 「松茸」「マツタケ」「稲刈り」はいずれも無関係な題材の部分文字列にならない。
    # 「稲」単体は登録しない（「稲妻」「稲荷」に当たる）。「刈り」も登録しない（「草刈り」「髪を刈る」に当たる）。
    "松茸": "松茸", "マツタケ": "松茸",
    "稲刈り": "稲刈り", "コンバイン": "稲刈り",
    # 2026-09-19 追加。**正規形を「いくら」にしてはいけない**＝この辞書は最後に
    # `{正規形: 正規形}` を自動で足すため、正規形に置いた時点で「いくら」がキーになり、
    # 「いくらでも食べられる」「いくらかかるのか」に誤マッチして**公開が止まる**（機械確認で再現）。
    # 正規形を「筋子」にすれば、記事タイトルの「生の筋子」から拾えて誤爆もしない。
    "すじこ": "筋子", "イクラ": "筋子",
    # 金木犀は3字＋漢字なので登録しなくても自然にトークン化される（登録は不要）。
    "キンモクセイ": "金木犀", "きんもくせい": "金木犀",
}
# 正規形そのものも部分一致で拾えるようにする（「黒作り」だけ辞書にあって「黒造り」が無いと、
# 片側しか正規化されず結局すれ違う）。値を自分自身へ写す組を足しておく。
TOPIC_SYNONYMS.update({v: v for v in list(TOPIC_SYNONYMS.values())})


def _canon_topic(tok: str) -> str:
    """題材トークンを表記ゆれ辞書で正規化する。"""
    return TOPIC_SYNONYMS.get(tok, tok)


def _topic_tokens(title: str) -> set:
    """タイトルから識別性のある題材トークン(漢字含む語 or 3字以上カタカナ語)を抽出。
    句読点・空白・記号で分割→末尾助詞を除去→ストップワード/短語を除外→表記ゆれを正規化。"""
    segs = re.split(r"[、。，．,\.\s・「」『』【】\[\]（）()＝=＋+\-—–~〜…!！?？:：;；|｜/／]+", title or "")
    toks = set()
    for seg in segs:
        seg = re.sub(r"(?:は|が|の|を|に|へ|と|で|も|や|から|まで|など|という|だ|です)+$", "", seg)
        if len(seg) < 3 or seg in TOPIC_STOPWORDS:
            continue
        if re.search(r"[一-鿿]", seg) or re.fullmatch(r"[ァ-ヶー]{3,}", seg):
            toks.add(seg)
    # 部分文字列としての表記ゆれも拾う（「富山のころ柿」→トークン「富山のころ柿」ではなく
    # 分割後に「ころ柿」が出ないケースがあるため、タイトル全体からも辞書引きする）
    for variant, canon in TOPIC_SYNONYMS.items():
        if variant in title:
            toks.add(canon)
    return {_canon_topic(t) for t in toks}


# 都道府県名。**連載（お取り寄せ）のタイトルでは場所のラベルであって題材ではない**ので、
# topic_conflict では連載どうしの比較から外す（2026-12-05・上の註を参照）。
_PREFECTURES = {
    "北海道", "青森", "岩手", "宮城", "秋田", "山形", "福島", "茨城", "栃木", "群馬",
    "埼玉", "千葉", "東京", "神奈川", "新潟", "富山", "石川", "福井", "山梨", "長野",
    "岐阜", "静岡", "愛知", "三重", "滋賀", "京都", "大阪", "兵庫", "奈良", "和歌山",
    "鳥取", "島根", "岡山", "広島", "山口", "徳島", "香川", "愛媛", "高知", "福岡",
    "佐賀", "長崎", "熊本", "大分", "宮崎", "鹿児島", "沖縄",
}


def topic_conflict(title: str):
    """既公開記事と題材が重なるものを探す。(entry, 共有トークン集合) or None。
    判定=①識別トークンの完全一致 ②識別トークン(3字以上)が相手タイトルに包含
    （「バタバタ茶」が「バタバタ茶をもう一度」に含まれる等、句に埋もれた同一題材も捕捉）。"""
    new_toks = _topic_tokens(title)
    if not new_toks:
        return None
    new_norm = _norm_title(title)
    for e in load_registry():
        pt = e.get("title", "")
        pub_toks = _topic_tokens(pt)
        pub_norm = _norm_title(pt)
        shared = set(pub_toks & new_toks)  # ①完全一致
        # ★2026-12-03 修正: **長さを正規化前で測っていた。**
        #   `_norm_title` は長音符 `ー` を落とすので、「コーラ」（3字）は「コラ」（2字）になる。
        #   2字の断片を他タイトルに部分一致させると、関係のない語の内側に当たる。
        #   実際に「トルコライス」（ト・ル・**コ・ラ**・イ・ス）が既公開の「クラフトコーラ」と
        #   重複判定され、**公開ゲートではねられるところだった**（R26 が BROKEN を出して気づいた）。
        #   包含判定は**正規化したあとの長さ**で測る。①の完全一致は従来どおり効く。
        for t in pub_toks:                 # ②既公開トークンが新タイトルに包含
            _tn = _norm_title(t)
            if len(_tn) >= 3 and _tn in new_norm:
                shared.add(t)
        for t in new_toks:                 # ②新トークンが既公開タイトルに包含
            _tn = _norm_title(t)
            if len(_tn) >= 3 and _tn in pub_norm:
                shared.add(t)
        # ★2026-12-05 修正: **連載タイトルの県名は「場所のラベル」で、題材ではない。**
        #   実害＝「豚肉が、やきとりという名前で売られている。— 北海道・室蘭やきとり（お取り寄せ㊺）」が
        #   既公開の「花見で、羊を焼く。— 北海道のジンギスカン（お取り寄せ⑨）」と **「北海道」** で
        #   重複判定され、**公開ゲートではねられるところだった**（別の料理なのに）。
        #   ★★**止まるかどうかが県名の文字数で決まっていた**＝包含判定は3字以上が条件なので、
        #     `北海道`(3字)・`和歌山`・`神奈川`・`鹿児島` は掛かり、`大分`(2字)・`兵庫`・`佐賀` は掛からない。
        #     実際、大分は中津からあげ⑫・日田やきそば㊾・だんご汁㊹ と3本出ているのに、
        #     北海道はスープカレー・ジンギスカンのあと**出せなくなっていた**。恣意的な線。
        #   → **両方が「お取り寄せ」の記事なら、県名の一致は重複と見なさない**（料理名で見る）。
        #     連載の外（富山の記事どうし等）には触れないので、従来の守りは変わらない。
        if shared and "お取り寄せ" in title and "お取り寄せ" in pt:
            shared = {s for s in shared if _canon_topic(s) not in _PREFECTURES}
        if shared:
            return e, shared
    return None


def creator_dedup_check(page, title: str, pages: int = 4):
    """★2026-12-16 追加: **自分のアカウントの公開記事一覧（API）で同じタイトルを探す。**
    12-14〜16、Mac のリポジトリが壊れて『公開した』記録が push されず、毎朝キューに残った記事を
    もう一度公開していた（有料3本目が5本・無料も重複）。note検索の重複ゲートは
    **前日の記事をまだ検索に載せていない**ので、翌日の重複を止められなかった。
    公開記事一覧はすぐに反映されるので、こちらを先に見る。
    返り値: 重複URLのリスト（空=なし）／ None=一覧が取れず判定不能。"""
    import json as _json
    nt = _norm_title(title)
    hits = []
    try:
        for pg in range(1, pages + 1):
            r = page.evaluate(
                "async(u)=>{const r=await fetch(u,{credentials:'include'});return{s:r.status,t:await r.text()}}",
                f"https://note.com/api/v2/creators/{AUTHOR_ID}/contents?kind=note&page={pg}")
            if r.get("s") != 200:
                return None if pg == 1 else sorted(set(hits))
            d = _json.loads(r["t"]).get("data", {})
            notes = d.get("contents", d.get("notes", [])) if isinstance(d, dict) else []
            for n in notes:
                if nt and _norm_title(str(n.get("name") or "")) == nt:
                    hits.append(f"https://note.com/{AUTHOR_ID}/n/{n.get('key')}")
            if d.get("isLastPage") or not notes:
                break
        return sorted(set(hits))
    except Exception as e:
        print(f"⚠️  公開記事一覧での重複確認に失敗: {e}")
        return None


def online_dedup_check(page, title: str):
    """note検索で自アカウント(safe_canna441)の同名記事を探す（最終ゲート・公開直前に実行）。
    返り値: 重複URLのリスト（空=重複なし）／ None=検索結果が確認できず判定不能。
    判定不能時の扱いは呼び出し側で fail-closed（公開中断）とする。"""
    from urllib.parse import quote
    try:
        page.goto(
            f"https://note.com/search?context=note&q={quote(title)}",
            wait_until="domcontentloaded", timeout=30000,
        )
        page.wait_for_timeout(3500)
        # 検索ページ自体が開けたかの確認（結果0件は正常＝重複なし）
        if "/search" not in page.url:
            return None
        links = page.locator(f'a[href*="/{AUTHOR_ID}/n/"]')
        n = links.count()
        nt = _norm_title(title)
        hits = []
        for i in range(min(n, 30)):
            a = links.nth(i)
            href = a.get_attribute("href") or ""
            try:
                card_text = a.inner_text(timeout=1500)
            except Exception:
                card_text = ""
            # カード文言（タイトル+抜粋）の中に記事タイトルが含まれていれば重複とみなす
            if card_text and nt and nt in _norm_title(card_text):
                m = re.search(r"/n/[a-z0-9]+", href)
                if m:
                    hits.append(f"https://note.com/{AUTHOR_ID}{m.group(0)}")
        return sorted(set(hits))
    except Exception as e:
        print(f"⚠️  note検索での重複確認に失敗: {e}")
        return None


# ---------- セッション管理（persistent profile方式 ＋ 本物Chrome優先） ----------

def _launch_with_chrome_then_chromium(playwright):
    """本物Chrome(channel='chrome')を優先、失敗時はChromiumにフォールバック。
    Google OAuth が Playwright/Chromium の自動化を検知するのを回避するため。"""
    try:
        ctx = playwright.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR),
            channel="chrome",   # 本物のGoogle Chromeを使う(macOS既存インストール想定)
            headless=False,
            args=["--disable-blink-features=AutomationControlled"],  # webdriver検知も最小限抑制
        )
        print("🌐 本物のGoogle Chrome を使用しています")
        return ctx
    except Exception as e:
        print(f"⚠️  Chrome起動失敗 → Chromiumにフォールバック: {e}")
        return playwright.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR),
            headless=False,
            args=["--disable-blink-features=AutomationControlled"],
        )


def login():
    """初回のみ。本物Chromeを永続プロファイル付きで起動→手動ログイン。
    プロファイルにOAuth(Google経由)状態も含めて保存される。"""
    print("ブラウザを起動します。表示されたウィンドウで note にログインしてください。")
    print("ログイン完了後（noteのダッシュボードが見えたら）、このターミナルで Enter を押してください。")
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    _require_playwright()
    with sync_playwright() as p:
        ctx = _launch_with_chrome_then_chromium(p)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(NOTE_LOGIN_URL)
        input("ログインが完了したら Enter ...")
        ctx.close()
        print(f"✅ プロファイルを保存しました: {PROFILE_DIR}")


def load_context(playwright):
    """保存済み永続プロファイルでブラウザを起動（本物Chrome優先）"""
    if not PROFILE_DIR.exists() or not any(PROFILE_DIR.iterdir()):
        sys.exit("初回ログインがまだです。 `python3 publish_to_note.py --login` を実行してください。")
    return _launch_with_chrome_then_chromium(playwright)


# ---------- 記事mdから タイトル/本文/写真placeholder を抽出 ----------

def _count_photo_placeholders(md_path: Path) -> int:
    """本文ブロック内の [写真X] placeholder の個数を返す"""
    text = md_path.read_text(encoding="utf-8")
    body_m = re.search(r"##\s*本文.*?\n```\n(.+?)\n```", text, re.S)
    if not body_m:
        return 0
    return len(re.findall(r"\[(?:ここに)?写真[①②③④⑤⑥⑦⑧⑨⑩\d]", body_m.group(1)))


def find_latest_article(require_photos: bool = False):
    """CMO/outputs/ 配下のnote記事mdを返す。
    require_photos=True なら、写真placeholder「多い順 → 新しい順」で選ぶ。
    （同テーマで3点版/5点版が並存している場合、最新の充実版を自動採用）"""
    candidates = list(ARTICLES_DIR.glob("*_note記事_*.md"))
    if not candidates:
        sys.exit(f"記事が見つかりません: {ARTICLES_DIR}/*_note記事_*.md")
    if require_photos:
        with_photos = [
            (_count_photo_placeholders(c), c.stat().st_mtime, c)
            for c in candidates
        ]
        with_photos = [t for t in with_photos if t[0] > 0]
        if with_photos:
            with_photos.sort(key=lambda x: (-x[0], -x[1]))   # 写真多い順→新しい順
            return with_photos[0][2]
    # 単純に最新（mtime降順）
    return sorted(candidates, key=lambda p: p.stat().st_mtime, reverse=True)[0]


def find_article_by_date(target_date_str: str | None = None, allow_future: bool = False):
    """ファイル名の日付(YYYY-MM-DD)が target_date と一致するものを返す。
    無ければ「本日以前で最も新しい記事」を返す（未来日付ガード）。
    --by-date で明示指定 or allow_future=True のときだけ未来日付を許可する。
    2026-06-12 の未来日付公開インシデント以降、デフォルトでは未来日付を絶対に出さない。"""
    from datetime import date
    today = date.today().isoformat()
    if target_date_str is None:
        target_date_str = today
    dated = []
    for p in ARTICLES_DIR.glob("*_note記事_*.md"):
        m = re.match(r"(\d{4}-\d{2}-\d{2})_", p.name)
        if m:
            dated.append((m.group(1), p))
    if not dated:
        sys.exit(f"記事が見つかりません: {ARTICLES_DIR}/*_note記事_*.md")
    dated.sort()
    # exact match（指定日そのもの）
    for d, p in dated:
        if d == target_date_str:
            return p
    # 未来日付ガード：明示許可時のみ「次の未来」を返す
    if allow_future:
        for d, p in dated:
            if d > target_date_str:
                return p
    # デフォルト：未来は絶対に出さない。本日以前で最も新しいものを返す
    past = [(d, p) for d, p in dated if d <= today]
    if past:
        return past[-1][1]
    sys.exit("✗ 本日以前の日付の記事がありません（未来日付のみ）。誤公開防止のため中断します。"
             "\n  特定記事を出すなら --article <path> で明示指定してください。")


def _assert_not_paid_article(text: str, md_path: Path):
    """fail-closed 安全ガード（2026-07-08・owner「今後エラーなしにして」）:
    このスクリプトは無料公開専用。有料記事を渡すと本文全体を無料公開してしまう
    （＝有料商品の全文無料流出事故）。有料マーカーを検知したら即中断し、正経路
    publish_paid_note.py へ誘導する。無料記事はこれらのマーカーを持たないため誤検知しない。"""
    paid_markers = [
        (r"##\s*有料部分", "『## 有料部分』ブロック"),
        (r"◆◆.*?有料.*?◆◆", "『◆◆…有料…◆◆』ライン設定マーカー"),
        (r"<!--\s*PAYWALL", "PAYWALL コメント"),
        (r"★?【ここから.*?有料.*?】", "『【ここから…有料…】』マーカー"),
    ]
    for pat, label in paid_markers:
        if re.search(pat, text):
            sys.exit(
                f"✗ 有料記事を無料公開スクリプトに渡しています（検知: {label}）。\n"
                f"  この {md_path.name} は有料商品です。無料公開すると全文が無料流出します。\n"
                f"  正しい公開経路 → python3 CDO/outputs/note_publisher/publish_paid_note.py "
                f"--article \"{md_path}\" --price <金額> --publish"
            )


def parse_article(md_path: Path):
    """記事mdから タイトル・本文・写真placeholder順序・ハッシュタグ を取り出す"""
    text = md_path.read_text(encoding="utf-8")

    # ★fail-closed: 有料記事なら無料公開を拒否（正経路 publish_paid_note.py へ誘導）
    _assert_not_paid_article(text, md_path)

    # タイトル抽出（2026-07-26 code-review改善: 標準形式「## タイトル」を先に試す）。
    # ★2026-07-25 self-fix で「メイン」→「メイン[：:]」に限定済（本文「メインフロア」誤マッチ対策）。
    #   さらに順序を反転＝現行の全記事は「## タイトル」形式。これを第一に照合すれば、本文に「メイン：」が
    #   出てくる記事でも誤って本文側を拾わない。旧「メイン：」ラベル形式はフォールバックで拾う。
    title_m = re.search(r"##\s*タイトル.*?\n```\n(.+?)\n```", text, re.S)
    if not title_m:
        # フォールバック：旧形式「メイン：」直下
        title_m = re.search(r"メイン[：:].*?\n```\n(.+?)\n```", text, re.S)
    if not title_m:
        sys.exit("タイトルブロックがmdから抽出できませんでした。")
    title = title_m.group(1).strip().splitlines()[0].strip()

    # 本文：「## 本文」直下の ``` コードブロック
    body_m = re.search(r"##\s*本文.*?\n```\n(.+?)\n```", text, re.S)
    if not body_m:
        sys.exit("本文ブロック（## 本文 直下の ```）がmdから抽出できませんでした。")
    body = body_m.group(1).strip()

    # 写真placeholderの個数（[写真①]〜⑩、または[ここに写真...]）
    placeholders = re.findall(r"\[(?:ここに)?写真[①②③④⑤⑥⑦⑧⑨⑩\d]+[^\]]*\]", body)

    # ハッシュタグ：「## ハッシュタグ」直下の ``` コードブロック → "#xxx" を抽出
    tags = []
    tag_m = re.search(r"##\s*ハッシュタグ.*?\n```\n(.+?)\n```", text, re.S)
    if tag_m:
        tags = [t.lstrip("#").strip() for t in re.findall(r"#\S+", tag_m.group(1))]

    # マガジン：記事情報の「- マガジン: A／B」行。**公開時に自動で入れる**ための指定。
    # ★2026-09-23 追加。マガジンは note の回遊導線だが、5つ作ってあるのに **196本が1本も
    #   入っていなかった**（編成リストは6月にできていたが手でクリックする前提だった）。
    #   公開のあとで196本を手作業で入れるのではなく、**公開の瞬間に入れる**のが本筋。
    mags = []
    mag_m = re.search(r"^-\s*マガジン:\s*(.+)$", text, re.M)
    if mag_m:
        mags = [m.strip() for m in re.split(r"[／/、,]", mag_m.group(1)) if m.strip()]

    return title, body, placeholders, tags, mags


def _verified_thumb_stems() -> set:
    """owner確認済みサムネのallowlist(thumbnails/_verified.txt)。ここに記事stemが載っている場合のみ自動サムネを使う。
    背景(2026-07-15): 自動取得(note-thumbnails Action)がWikimedia/Pexelsから地名と無関係な写真を拾う事故が判明
    （氷見ギャラリー→NYグッゲンハイム、雪の大谷→蔵王の桜 等）＝A5違反かつブランド毀損。
    そのため既定を「未検証=見出し画像なしで公開」に変更（誤サムネより無サムネが正）。owner実写を確認したstemだけ_verified.txtに追記する。"""
    f = Path(__file__).resolve().parent / "thumbnails" / "_verified.txt"
    if not f.exists():
        return set()
    return {ln.strip() for ln in f.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")}


def find_thumbnail_for(md_path: Path) -> Path | None:
    """thumbnails/{記事stem}.{jpg|png|webp} があり、かつ _verified.txt に載っている(=owner確認済)場合のみ返す。
    未検証サムネは A5安全のため使わない(None=見出し画像なしで公開)。"""
    if md_path.stem not in _verified_thumb_stems():
        return None
    thumbs = Path(__file__).resolve().parent / "thumbnails"
    for ext in ("jpg", "jpeg", "png", "webp", "JPG", "PNG"):
        p = thumbs / f"{md_path.stem}.{ext}"
        if p.exists():
            return p
    return None


def split_body_by_photo_placeholders(body: str):
    """本文を写真placeholderで分割し、[テキスト断片, 写真index, テキスト断片, ...] のリストを返す"""
    parts = re.split(r"(\[(?:ここに)?写真[①②③④⑤⑥⑦⑧⑨⑩\d]+[^\]]*\])", body)
    out = []
    i_photo = 0
    for p in parts:
        if not p:
            continue
        if re.match(r"\[(?:ここに)?写真", p):
            i_photo += 1
            out.append(("photo", i_photo))
        else:
            out.append(("text", p))
    return out


def collect_photos(photo_dir: Path):
    """photo_dir から photo_01.* photo_02.* ... を順番に集める"""
    if not photo_dir or not photo_dir.exists():
        return []
    photos = []
    for i in range(1, 21):
        for ext in ("jpg", "jpeg", "png", "JPG", "JPEG", "PNG", "heic", "HEIC"):
            p = photo_dir / f"photo_{i:02d}.{ext}"
            if p.exists():
                photos.append(p)
                break
    return photos


# ---------- 投稿フロー（note UI操作） ----------

def publish(md_path: Path, photo_dir: Path | None, draft: bool, text_only: bool = False,
            skip_online_dedup: bool = False, allow_topic_dup: bool = False):
    title, body, placeholders, tags, mags = parse_article(md_path)
    photos = collect_photos(photo_dir) if photo_dir else []
    topic_key = _topic_key(title, md_path)

    # ---- 重複ゲート第1層a：ローカル台帳・タイトル照合（ブラウザを開く前に即判定） ----
    reg_hit = registry_check(title)
    if reg_hit:
        if draft:
            print(f"⚠️  台帳に既公開の記録があります: {reg_hit.get('url')}（ドラフトなので続行）")
        else:
            sys.exit(f"✗ 重複ゲート(台帳): このタイトルは既に公開済みです → {reg_hit.get('url')}\n"
                     f"  記事: {title}\n  公開を中断しました（published_registry.json 参照）。")

    # ---- 重複ゲート第1層b：題材キーワード照合（ファイル名の題材セグメント・2026-07-05） ----
    # 台帳エントリの topic フィールドと照合（精密・今後の公開はこちらが主）。
    topic_hit = registry_topic_check(topic_key)
    if topic_hit and not (reg_hit and reg_hit.get("url") == topic_hit.get("url")):
        if draft:
            print(f"⚠️  台帳に同一題材『{topic_key}』の既公開があります: "
                  f"{topic_hit.get('title')} → {topic_hit.get('url')}（ドラフトなので続行）")
        elif allow_topic_dup:
            print(f"⚠️  同一題材『{topic_key}』の既公開があります "
                  f"({topic_hit.get('url')}) が --allow-topic-dup 指定のため続行します。")
        else:
            sys.exit(f"✗ 重複ゲート(題材キー): 同一題材『{topic_key}』が既に公開済みです → "
                     f"{topic_hit.get('title')} ({topic_hit.get('url')})\n"
                     f"  記事: {title}\n  切り口が本当に異なり公開してよい場合のみ --allow-topic-dup を付けて再実行。")

    # ---- 重複ゲート第0層：題材トークン照合（タイトルベース・2026-07-07） ----
    # topic フィールドを持たない既存台帳エントリ(seed含む)もカバーする補完層。
    # 「氷見牛は地元でも…」と「氷見牛は里山で…」のようなタイトル違い同一題材を捕捉。
    if not allow_topic_dup:
        tc = topic_conflict(title)
        if tc and not (topic_hit and topic_hit.get("url") == tc[0].get("url")):
            e, shared = tc
            msg = (f"✗ 重複ゲート(題材トークン): 既公開と同じ題材『{'・'.join(sorted(shared))}』→ {e.get('url')}\n"
                   f"  既公開: {e.get('title')}\n  今回  : {title}")
            if draft:
                print("⚠️ " + msg + "\n  （ドラフトなので続行。別題材なら --allow-topic-dup）")
            else:
                sys.exit(msg + "\n  角度が異なり別記事として出す場合のみ --allow-topic-dup を付けて再実行。")

    # thumbnails/{stem}.jpg があれば自動でサムネ＆--photos未指定時の見出し画像に使う
    auto_thumb = find_thumbnail_for(md_path)

    print(f"📝 記事: {md_path.name}")
    print(f"🏷️  タイトル: {title}")
    print(f"📸 写真placeholder: {len(placeholders)} 個")
    print(f"🖼️  実写ファイル: {len(photos)} 枚 ({photo_dir})")
    print(f"🖼️  自動サムネ候補: {auto_thumb.name if auto_thumb else 'なし'}")
    print(f"🔖 ハッシュタグ: {len(tags)} 個 ({', '.join(tags[:5])}{'…' if len(tags) > 5 else ''})")
    if not tags:
        # 2026-09-19: 2026-08-22 以降の記事に `## ハッシュタグ` が無く、**約25本がタグ0個で公開**されていた。
        # note ではタグがタグページ・おすすめ経由の主要な発見経路なので、黙って落ちると reach が直接減る。
        # 報告に数えられるよう**静的な文字列**で明示する（f-string の中の数字は grep 側から検証できない＝R20）。
        print("ℹ️  ハッシュタグが記事に無い → タグ0個で公開されます（note の発見経路が細くなる）")
    if text_only:
        print("📝 text-onlyモード: 写真placeholderを除去してテキストのみ投稿します")

    if text_only:
        # placeholder行を消す（前後の空行も整える）
        body = re.sub(r"\n?\[(?:ここに)?写真[①②③④⑤⑥⑦⑧⑨⑩\d][^\]]*\]\n?", "\n\n", body)
        body = re.sub(r"\n{3,}", "\n\n", body).strip()
        placeholders = []  # 以後の写真処理を全部スキップ
        photos = []
    else:
        if placeholders and not photos:
            sys.exit("✗ 写真placeholderはあるが --photos に写真がありません。--text-onlyで写真無し公開も可。")
        if photos and len(photos) < len(placeholders):
            sys.exit(f"✗ 写真不足: {len(placeholders)}枚必要 / {len(photos)}枚しかない。中断します。")

    _require_playwright()
    with sync_playwright() as p:
        ctx = load_context(p)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()

        # ---- 重複ゲート第2層：note検索（公開時のみ・fail-closed） ----
        if not draft:
            if skip_online_dedup:
                print("⚠️  --skip-online-dedup 指定: note検索での重複確認をスキップします（非推奨）")
            else:
                try:
                    page.goto("https://note.com/", wait_until="domcontentloaded", timeout=30000)
                    page.wait_for_timeout(1200)
                except Exception:
                    pass
                _cdup = creator_dedup_check(page, title)
                if _cdup:
                    ctx.close()
                    sys.exit(f"✗ 重複ゲート(公開記事一覧): 同タイトルの公開記事が既にあります → {', '.join(_cdup)}\n"
                             f"  記事: {title}\n  公開を中断しました。")
                if _cdup is not None:
                    print("✅ 重複ゲート通過（自分の公開記事一覧に同タイトルなし）")
                dup = online_dedup_check(page, title)
                if dup is None:
                    ctx.close()
                    sys.exit("✗ 重複ゲート: note検索で重複確認ができませんでした（fail-closed で公開中断）。\n"
                             "  note検索UIの変更/回線不調の可能性。目視で重複なしを確認できた場合のみ\n"
                             "  --skip-online-dedup を付けて再実行してください。")
                if dup:
                    ctx.close()
                    sys.exit(f"✗ 重複ゲート(note検索): 同タイトルの公開記事が既にあります → {', '.join(dup)}\n"
                             f"  記事: {title}\n  公開を中断しました。")
                print("✅ 重複ゲート通過（note検索でヒットなし）")

        # ダイアログ内のボタンだけを対象にする（2026-07-03実測：新エディタ本体に常設の
        # 「閉じる」ボタンがあり、page全体からhas-textで拾うと誤クリック→一覧へ離脱＝全滅の真因だった）
        DIALOG_SCOPE = '[role="dialog"], [aria-modal="true"], .ReactModal__Content, .m-modal, .o-modal'

        def close_dialogs():
            # 被っているダイアログ（下書き復元・通知許可・お知らせ等）を閉じる
            for _ in range(3):
                try:
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(250)
                except Exception:
                    pass
            for label in ("閉じる", "あとで", "スキップ", "今はしない", "×"):
                try:
                    b = page.locator(f'{DIALOG_SCOPE} >> button:has-text("{label}")').first
                    if b.is_visible(timeout=300):
                        b.click()
                        page.wait_for_timeout(300)
                except Exception:
                    pass

        # エディタ入口を順に試す（2026-07 UI変更対応）。タイトル欄が出た入口を採用。
        title_input = None
        for entry in NOTE_NEW_URL_CANDIDATES:
            try:
                # 新エディタはSPAで networkidle が発火しない（2026-07実測）→ domcontentloaded で進み、
                # /new → /notes/<id>/edit への自動リダイレクト＋ProseMirrorマウントは wait_for_selector 側で待つ。
                page.goto(entry, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(1500)
            except Exception:
                continue
            if "accounts.google.com" in page.url or "login" in page.url:
                sys.exit("✗ note にログインしていない状態です。 `python3 publish_to_note.py --login` を再実行してください。")
            cand = page.locator(TITLE_SELECTOR).first
            try:
                # まずタイトル欄を素直に待つ（正常時はダイアログ処理を呼ばない＝誤クリック事故ゼロ）。
                # リダイレクト(/new→/notes/<id>/edit)＋ProseMirrorマウントに時間がかかるため長めに待つ（実測対応）
                cand.wait_for(state="visible", timeout=20000)
                title_input = cand
                print(f"🚪 エディタ入口: {entry} → {page.url}")
                break
            except Exception:
                pass
            # タイトル欄が出ない時だけ、ダイアログが被っている可能性を潰して再確認
            close_dialogs()
            try:
                cand.wait_for(state="visible", timeout=5000)
                title_input = cand
                print(f"🚪 エディタ入口: {entry} → {page.url}（ダイアログ除去後）")
                break
            except Exception:
                continue

        # どの入口でも出なければ、旧入口でもう一度だけ長めに待つ（回線遅延ケース）
        if title_input is None:
            page.goto(NOTE_NEW_URL, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1500)
            close_dialogs()
            title_input = page.locator(TITLE_SELECTOR).first
        try:
            title_input.wait_for(state="visible", timeout=30000)
        except Exception:
            print("⚠️  タイトル入力欄が見つかりませんでした。")
            print(f"    現在のURL: {page.url}")
            print("    考えられる原因：noteのログイン切れ／画面にダイアログが残っている／note側のUI変更。")
            print(f"    （この記事のタイトル: {title}）")
            # 対話実行(オーナー)なら開いたまま止めて手動継続できるように。
            # 非対話実行(cowork自動)ならハングさせず失敗(rc=2)で返す。
            if sys.stdin.isatty():
                print("    ブラウザは開いたままにします。画面を確認し、必要なら手動で投稿してください。")
                input("確認したら Enter で閉じる ...")
            ctx.close()
            sys.exit(2)
        title_input.click()
        title_input.fill(title)
        print("✅ タイトル入力完了")

        # 本文エディタにフォーカス
        editor = page.locator('div[contenteditable="true"]').first
        editor.click()

        # 本文を写真placeholderで分割しながら、テキスト→写真→テキスト... で挿入
        # 改行を確実に保持するため、段落ごとに insert_text → Enter
        segments = split_body_by_photo_placeholders(body)
        for kind, val in segments:
            if kind == "text":
                # \n\n で段落に分け、各段落ごとに insert_text → Enter
                paragraphs = val.split("\n")
                for i, para in enumerate(paragraphs):
                    if para:
                        page.keyboard.insert_text(para)
                    if i < len(paragraphs) - 1:
                        page.keyboard.press("Enter")
                        page.wait_for_timeout(30)
            elif kind == "photo":
                idx = val - 1
                if idx < len(photos):
                    # noteの画像挿入：ツールバーの画像ボタン or ドラッグ
                    # MVP: ファイル選択ダイアログを開けるボタンを探してクリック→画像をupload
                    try:
                        # 画像挿入ボタンを探す（aria-label に "画像" を含むことが多い）
                        with page.expect_file_chooser() as fc_info:
                            page.locator(
                                'button[aria-label*="画像"], [data-testid*="image"]'
                            ).first.click()
                        file_chooser = fc_info.value
                        file_chooser.set_files(str(photos[idx]))
                        page.wait_for_timeout(1500)  # アップロード待機
                        print(f"  ✅ 写真{val} アップロード: {photos[idx].name}")
                    except Exception as e:
                        print(f"  ⚠️  写真{val} 自動挿入に失敗: {e}")
                        print(f"      ファイル {photos[idx]} を手動で挿入してください")
                else:
                    print(f"  ⚠️  写真{val} のファイルが無いためスキップ")
            page.wait_for_timeout(200)

        print("✅ 本文＆写真の挿入処理が完了")

        # サムネ（見出し画像）：優先順位 = --photos の写真① > _verified.txt掲載のthumbnails/{stem}.jpg
        # ★2026-07-29 修正: text_only でも auto_thumb は付ける。理由＝auto_thumb は find_thumbnail_for()
        #   が _verified.txt 掲載stem(=owner/code確認済み)のみ返す＝誤サムネ事故は構造的に起きない。
        #   旧仕様「text_only=見出し画像なし」は _verified allowlist 導入前の過剰な安全策で、
        #   検証済みサムネのある記事まで無サムネ公開になり「本文だけ＝サムネ無し」の指摘を招いていた。
        #   本文の[写真]placeholderは text_only で除去しつつ、確認済み見出し画像だけは活かす。
        thumb_to_use = photos[0] if photos else auto_thumb
        if not thumb_to_use:
            # 2026-09-12: **この行が無かった**。ops/cowork_run.sh は「写真サムネは未設定」を grep して
            # 件数を数えているのに、publisher はその文字列をどこにも出していなかった＝
            # **報告の「写真サムネ未設定 N件」は構造的に常に 0** で、何も測っていなかった。
            # 無サムネで出したこと自体は正しい動作なので、失敗ではなく情報として必ず出す。
            print("ℹ️  写真サムネは未設定（_verified.txt 未掲載 or _no_auto）→ note既定サムネで公開する")
        # 見出し画像は**このエディタ画面**で設定する（2026-09-19 にスクリーンショットで確定）。
        # ボタンはタイトル textarea の直前にある黒丸のアイコンで、**aria-label は中の svg に付いている**。
        # 失敗しても公開は止めない（無画像でも記事は出す）が、必ず証拠を残す。
        if thumb_to_use:
            try:
                _how = _set_header_image(page, thumb_to_use, md_path.stem)
                if _how:
                    print(f"✅ サムネ(見出し画像)に {thumb_to_use.name} を設定（{_how}）")
                else:
                    print("⚠️  サムネ自動設定に失敗: 見出し画像ボタンが掴めない（手動で見出し画像を設定）")
                    _dump_header_image_ui(page, md_path.stem)
            except Exception as _te:
                print(f"⚠️  サムネ自動設定に失敗: {_te}（手動で見出し画像を設定）")
                _dump_header_image_ui(page, md_path.stem)
        # 以下は 2026-09-19 までの経緯（同じ誤読を繰り返さないために残す）:
        # 2026-09-19: 失敗時に publisher 自身が保存した /edit/ のHTMLで確定した＝
        #   ・aria-label は15個しかなく、画像系は「画像を追加」1個だけ＝**本文挿入のツールバー**
        #     （太字・リンクと同列）。押すと**本文に画像が入る**ので掴んではいけない。
        #   ・input[type=file] は **0個**。
        #   つまりエディタ画面に見出し画像の入口は無い。6000ms待って失敗していたのは、
        #   **最初から存在しないものを探していた**から。7本が無画像で公開された原因はこれ。

        # ---- 公開 or 下書き ----
        # 2026-07-03実測(新エディタ editor.note.com)：
        #   ・「公開に進む」で /publish/ 画面へ遷移
        #   ・その画面にハッシュタグ欄(placeholder=ハッシュタグを追加する)と最終ボタン「投稿する」がある
        #   ・旧UIの「公開する」ボタンは存在しない（＝旧コードは投稿ボタンを押せず公開未完だった）
        if draft:
            # 下書きはエディタ画面で自動保存済み。設定画面へは進まない。
            # （ハッシュタグ欄は /publish/ 画面のみに存在するため、下書きでは設定しない）
            print("\n📋 ドラフトモード：公開ボタンは押しません。画面で内容確認してください。")
            print(f"    （ハッシュタグ {len(tags)} 個は公開時に /publish/ 画面で設定されます）")
            if sys.stdin.isatty():
                input("Enterで閉じる ...")
        else:
            print("\n🚀 公開フロー：下書き保存→『公開に進む』→ ハッシュタグ →『投稿する』")
            # 0) 下書き保存で編集状態を確定させる。
            # 2026-07-03実測: 見出し画像を設定するとfill/insert_textでDOMは埋まっていても
            # note側の公開バリデーションが「タイトル、本文を入力してください」と誤判定し
            # /publish/ へ遷移しない。下書き保存を一度挟むと状態が確定して遷移できる。
            try:
                ds = page.locator('button:has-text("下書き保存")').first
                if ds.is_visible(timeout=2000):
                    ds.click()
                    page.wait_for_timeout(2500)
                    print("✅ 下書き保存で編集状態を確定")
            except Exception as e:
                print(f"⚠️  下書き保存クリック省略: {e}")
            # 1) 公開設定画面へ
            try:
                page.locator('button:has-text("公開に進む")').first.click()
                try:
                    page.wait_for_url("**/publish/**", timeout=15000)
                except Exception:
                    page.wait_for_timeout(3000)
            except Exception as e:
                print(f"⚠️  『公開に進む』クリック失敗: {e}")
            page.wait_for_timeout(1500)
            # 1b) フォールバック：まれに『公開に進む』が /publish/ へ遷移しないことがある
            #     （2026-07-07 cowork self-fix：待機/入口URLの機械的補正。/publish/ URL へ直接遷移。
            #      公開ロジック・重複ゲート・価格処理は不変）。
            if "/publish" not in page.url:
                m_pub = re.search(r"/notes/(n[a-z0-9]+)/", page.url)
                if m_pub:
                    try:
                        page.goto(f"https://editor.note.com/notes/{m_pub.group(1)}/publish/",
                                  wait_until="domcontentloaded", timeout=20000)
                        page.wait_for_timeout(2500)
                        print(f"↩️  /publish/ へ直接遷移（フォールバック）: {page.url}")
                    except Exception as e:
                        print(f"⚠️  /publish/ 直接遷移も失敗: {e}")
            # 2) ハッシュタグ入力（/publish/ 画面）
            if tags:
                try:
                    tag_input = page.locator(
                        'input[placeholder*="ハッシュタグ"], input[placeholder*="タグ"]'
                    ).first
                    tag_input.wait_for(state="visible", timeout=8000)
                    for t in tags[:10]:
                        tag_input.click()
                        page.keyboard.type(t)
                        page.keyboard.press("Enter")
                        page.wait_for_timeout(200)
                    print(f"✅ ハッシュタグ {len(tags[:10])} 個を入力")
                except Exception as e:
                    print(f"⚠️  ハッシュタグ入力に失敗: {e}（手動で追加してください）")
            # 2.5) マガジンに追加（/publish/ 画面の「記事の追加」）
            # ★2026-09-23 追加。set_magazine.py と同じ読み方＝**行を特定してから名前とボタンを
            #   対にする**（名前だけ拾って別の場所のボタンを押す取り違えを避ける）。
            if mags:
                try:
                    tab = page.locator("#item-magazine-add").first
                    if tab.is_visible(timeout=4000):
                        tab.click()
                        page.wait_for_timeout(1200)
                except Exception:
                    pass
                _added = []
                for _m in mags:
                    try:
                        # ★2026-09-24: 親を4段たどる方式は上部のタブボタンを拾っていた
                        #   （実機の文言が5件とも「マガジン」）。文書順で対にする方式へ。
                        _r = page.evaluate("""(want) => {
                        const all = [...document.querySelectorAll('div[class*="sc-d0ee9310-6"], button')];
                        for (let i = 0; i < all.length; i++) {
                          if (all[i].tagName === 'BUTTON') continue;
                          if ((all[i].innerText || '').trim() !== want) continue;
                          for (let j = i + 1; j < all.length; j++) {
                            if (all[j].tagName !== 'BUTTON') break;
                            const t = (all[j].innerText || '').trim();
                            if (t === '追加') { all[j].click(); return 'CLICKED'; }
                            if (t === '追加済み' || t === '追加済' || t === '削除') return 'ALREADY';
                          }
                          return 'NOBUTTON';
                        }
                        return 'NOTFOUND';
        }""", _m)
                        if _r == "CLICKED":
                            page.wait_for_timeout(800)
                            _added.append(_m)
                        elif str(_r).startswith("NOTADD:"):
                            print(f"⚠️  マガジン『{_m}』のボタン文言が『追加』でない: {_r[7:]}"
                                  "（この行のボタンを取り違えている可能性。set_magazine.py --probe で実測する）")
                        else:
                            print(f"⚠️  マガジン『{_m}』に入れられなかった: {_r}")
                    except Exception as _e:
                        print(f"⚠️  マガジン『{_m}』でエラー: {str(_e)[:60]}")
                if _added:
                    print(f"📚 マガジンに追加: {' / '.join(_added)}")
                else:
                    print("⚠️  マガジンに1つも入れられなかった（公開は続行する）")
            else:
                print("ℹ️  マガジン指定なし → どのマガジンにも入らずに公開されます")
            # 3) 投稿する（＝公開）。公開は1回のみ。
            page.wait_for_timeout(1000)
            try:
                pub = page.locator('button:has-text("投稿する")').first
                pub.wait_for(state="visible", timeout=10000)
                pub.click()
                page.wait_for_timeout(2500)
                # 確認ダイアログが出る場合のみ、ダイアログ内の確定ボタンを押す
                for lbl in ("投稿する", "公開する", "OK"):
                    try:
                        c = page.locator(f'[role="dialog"] >> button:has-text("{lbl}")').last
                        if c.is_visible(timeout=800):
                            c.click()
                            page.wait_for_timeout(1500)
                            break
                    except Exception:
                        continue
                page.wait_for_timeout(3000)
                print(f"✅ 公開リクエスト送信。最終URL: {page.url}")
                # 公開成功を台帳へ自動追記（次回以降の第1層ゲート）
                # 公開後の page.url は editor.note.com/notes/<key>/publish/ になる場合があるため、
                # /n/<key> だけでなく /notes/<key> からもキーを取り出し、正規の公開URLに整形する。
                m = re.search(r"/(?:n|notes)/(n[a-z0-9]+)", page.url)
                registry_add(title, f"https://note.com/{AUTHOR_ID}/n/{m.group(1)}" if m else page.url,
                             topic=topic_key)
            except Exception as e:
                print(f"⚠️  公開ボタン(投稿する)自動クリック失敗: {e}")
                print(f"    現在URL: {page.url}")
                if sys.stdin.isatty():
                    input("画面で「投稿する」を押したら Enter ...")

        ctx.close()


# ---------- CLI ----------


# 大きめの画像が画面に何枚あるか。見出し画像が入ったかの判定に使う（ボタン名に依存しない）。
_BIG_IMG_JS = """() => [...document.querySelectorAll('img')].filter(im => {
  const r = im.getBoundingClientRect();
  return r.width >= 160 && r.height >= 80;
}).length"""


def _set_header_image(page, img, dbg_stem: str) -> str:
    """見出し画像を設定する。**エディタ(/edit/)画面で呼ぶこと。**

    2026-09-19 に**画面のスクリーンショットを撮って**ようやく確定した。
    見出し画像のボタンは **記事タイトルの textarea の直前**にある黒丸のアイコンボタンで、
    実体はこうなっている:

        <div data-dragging="false" data-disabled="false" class="sc-…">
          <div class="sc-…">
            <button type="button" data-id="ButtonIcon" …>
              <span><span><svg aria-label="画像を追加" role="img">…</svg></span></span>
            </button>
        <textarea placeholder="記事タイトル">…</textarea>

    ★**aria-label は button ではなく svg に付いている**。だから従来の
      `button[aria-label*="画像"]` は永久に一致しない。これが 7本を無画像で公開した原因。
    ★私はこの svg を一度ダンプで見ていたのに、**「本文挿入のツールバーだろう」と誤読した**。
      本文挿入は別（段落左の + ／ /icons/create.svg）。推測で片づけず、画面を見るべきだった。
    ★`input[type=file]` はクリック前には DOM に無い（0個）。押すとパネルが開き、
      「画像をアップロード」で OS のファイル選択が出る＝expect_file_chooser で受ける。

    戻り値: 成功した方法の説明。失敗なら空文字（呼び側が証拠を保存する）。
    """
    before = page.evaluate(_BIG_IMG_JS)

    def _ok() -> bool:
        page.wait_for_timeout(2500)
        try:
            if page.locator('[role="dialog"], [aria-modal="true"], .ReactModal__Content'
                            ).first.is_visible(timeout=800):
                return True          # トリミングダイアログが出た＝取り込めている
        except Exception:
            pass
        return page.evaluate(_BIG_IMG_JS) > before

    # ① 見出し画像ボタンを押す。**svg の aria-label で親 button を掴む**のが本命。
    opened = ""
    for sel in ('button:has(svg[aria-label="画像を追加"])',
                'button:has(svg[aria-label*="画像"])',
                'div[data-dragging] button[data-id="ButtonIcon"]',
                '[aria-label="画像を追加"]'):
        try:
            page.locator(sel).first.click(timeout=4000)
            page.wait_for_timeout(1200)
            opened = sel
            break
        except Exception:
            continue
    if not opened:
        return ""

    # ② パネルの「画像をアップロード」→ OSのファイル選択（DOMにinputが無い実装）
    how = ""
    try:
        with page.expect_file_chooser(timeout=8000) as fc:
            page.locator('button:has-text("画像をアップロード"), button:has-text("アップロード"), '
                         'button:has-text("画像を選択")').first.click(timeout=6000)
        fc.value.set_files(str(img))
        if _ok():
            how = f"{opened} → 画像をアップロード（file_chooser）"
    except Exception:
        pass
    # ③ クリック後に input[type=file] が生えている実装なら、そこへ直接入れる
    if not how:
        inputs = page.locator('input[type="file"]')
        for i in range(inputs.count()):
            try:
                inputs.nth(i).set_input_files(str(img), timeout=5000)
                if _ok():
                    how = f"{opened} → input[type=file] #{i} へ直接投入"
                    break
            except Exception:
                continue
    if not how:
        return ""

    # トリミング/位置調整ダイアログの確定。**必ずダイアログ内にスコープ**して
    # 「下書き保存」の誤クリックを防ぐ（2026-07-03 に一度やっている）。
    crop = '[role="dialog"], [aria-modal="true"], .ReactModal__Content'
    for label in ("保存", "適用", "決定", "完了", "この画像を挿入"):
        try:
            btn = page.locator(f'{crop} >> button:has-text("{label}")').last
            if btn.is_visible(timeout=600):
                btn.click()
                page.wait_for_timeout(1000)
                break
        except Exception:
            continue
    return how


def _dump_header_image_ui(page, dbg_stem: str):
    """見出し画像が掴めなかったときに、その画面の実物を保存する（A1でDOMを見られないため）。"""
    try:
        els = page.eval_on_selector_all(
            "button, [role='button'], label, [aria-label]",
            """els => els.slice(0, 80).map(e => ({
                 tag: e.tagName.toLowerCase(),
                 aria: e.getAttribute('aria-label') || '',
                 cls: (e.getAttribute('class') || '').slice(0, 60),
                 txt: (e.innerText || '').trim().slice(0, 24),
                 svg: (e.querySelector('svg[aria-label]') || {}).getAttribute
                      ? e.querySelector('svg[aria-label]').getAttribute('aria-label') : ''
               }))""")
        # ★2026-09-19: ここで `if aria or txt` と絞っていたのが**見落としの真因**。
        # 見出し画像ボタンは**アイコンだけ**で aria も txt も空なので、一覧に出ていなかった。
        # 空のものこそ怪しいので、必ず全部出す（svg の aria-label も拾う）。
        print("   --- 画面上のボタン/ラベル一覧（aria/txt が空のものも出す）---")
        for b in els:
            print(f"   [{b['tag']}] aria={b['aria']!r} txt={b['txt']!r} "
                  f"svg={b.get('svg','')!r} cls={b['cls']!r}")
        fi = page.eval_on_selector_all(
            "input[type=file]",
            "els => els.map(e => (e.getAttribute('class')||'') + '|' + (e.getAttribute('accept')||''))")
        print(f"   --- input[type=file] の数: {len(fi)} {fi} ---")
        dbg = Path(__file__).resolve().parents[3] / "ops" / "logs" / "_thumb_debug"
        dbg.mkdir(parents=True, exist_ok=True)
        out = dbg / f"{dbg_stem[:60]}.html"
        out.write_text(page.content(), encoding="utf-8")
        print(f"   --- 画面のHTMLを保存: {out} ---")
    except Exception as e:
        print(f"   （探索も失敗: {e}）")


def main():
    ap = argparse.ArgumentParser(description="note 自動公開ヘルパー")
    ap.add_argument("--login", action="store_true", help="初回セッション保存（手動ログイン）")
    ap.add_argument("--article", type=str, help="記事mdのパス（省略時は最新を自動選択）")
    ap.add_argument("--photos", type=str, help="写真ディレクトリ（photo_01.jpg, photo_02.jpg, ...）")
    ap.add_argument("--draft", action="store_true", help="公開ボタンを押さずに止める（最終確認用）")
    ap.add_argument("--text-only", action="store_true", help="写真placeholderを除去してテキストのみで公開（写真ファイル不要）")
    ap.add_argument("--by-date", default=None, metavar="YYYY-MM-DD",
                    help="ファイル名日付指定で選択。省略時は本日。--photos と排他")
    ap.add_argument("--latest-mtime", action="store_true",
                    help="ファイル名日付ではなくmtime最新を選択（旧デフォルト）")
    ap.add_argument("--allow-future", action="store_true",
                    help="未来日付の記事も公開対象に含める（既定では誤公開防止のため未来は除外）")
    ap.add_argument("--skip-online-dedup", action="store_true",
                    help="note検索での重複確認をスキップ（非推奨・目視確認済みの時のみ）")
    ap.add_argument("--allow-topic-dup", action="store_true",
                    help="題材重複ゲートを解除（切り口が本当に異なると目視確認できた時のみ）")
    args = ap.parse_args()

    if args.login:
        login()
        return

    # 記事選択ロジック：
    #  --article 指定 → そのファイル
    #  --photos 指定 → 写真placeholderある記事優先（旧仕様、写真投稿向け）
    #  --latest-mtime → mtime最新
    #  デフォルト → ファイル名日付=本日 or 次の未来日付（CAO日次運用）
    if args.article:
        md_path = Path(args.article)
    elif args.photos:
        md_path = find_latest_article(require_photos=True)
    elif args.latest_mtime:
        md_path = find_latest_article(require_photos=False)
    else:
        md_path = find_article_by_date(args.by_date, allow_future=args.allow_future)
    if not md_path.exists():
        sys.exit(f"記事が見つかりません: {md_path}")

    photo_dir = Path(args.photos).expanduser() if args.photos else None
    publish(md_path, photo_dir, draft=args.draft, text_only=args.text_only,
            skip_online_dedup=args.skip_online_dedup, allow_topic_dup=args.allow_topic_dup)


if __name__ == "__main__":
    main()
