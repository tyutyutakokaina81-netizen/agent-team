#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""題材が既出かどうかを調べる。**記事を書く前に必ず通す。**

なぜ要るか（2026-11-14）:
10-24 の食枠に**銀杏**を選びかけたが、**ファイル名の grep では0件なのに公開済み**だった。
ファイル名が `ぎんなん`（ひらがな）で `nf705ce597b9f` として出ていた。
**grep 1回で「無い」と判断すると、同じ題材を二度書く。**
同じ引き直しで 里芋・れんこん・鮭・かまぼこ・白えび・卵焼き・納豆・こんにゃく・
白ねぎ・かぼちゃ も既出と分かった。

見るところは3つ。どれか1つでも当たれば既出の疑いとして出す:
  ① CMO/outputs のファイル名
  ② published_registry.json の**公開済みタイトル**（ファイル名と綴りが違うことがある）
  ③ 本文に何本出てくるか（主題かどうかの手がかり。多い＝よそで詳しく書いている可能性）
  ④ **公開時と同じ判定（publisher の topic_conflict）**。綴りが一致しなくても、
     トークンを共有していれば重複として出す（2026-12-05 に `宇都宮餃子` で取りこぼした）。

使い方:
  python3 ops/topic_check.py おでん 味噌汁 報恩講
  python3 ops/topic_check.py --kana おでん      # 漢字/ひらがな/カタカナを自動で足す
"""
import glob
import json
import os
import re
import sys
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.path.join(ROOT, "CDO/outputs/note_publisher/published_registry.json")


_SMALL = {ord(c): None for c in "ァィゥェォッャュョヮぁぃぅぇぉっゃゅょゎー"}


def loose(w: str) -> str:
    """★2026-12-05 追加。**小書き仮名と長音を落として突き合わせる。**

    ★小書き仮名は**大書きに直すのではなく、消す**。直すだけだと
      `スパゲティ`→`スパゲテイ` と `スパゲッティ`→`スパゲツテイ` で、まだ一致しない。

    きっかけ: `あんかけスパゲティ` を引いて「公開タイトル0件」と出たので選びかけたが、
    **既に『…愛知・あんかけスパゲッティ（お取り寄せ㊴）』として公開済み**だった。
    違いは **ッ 一文字**。publisher の topic_conflict も、この題材を
    トークン化できていない（ひらがな＋カタカナ混じりの語は落ちる）ので**止められない**。
    ＝この語に関しては、重複を止める仕組みがどこにも無かった。
    → 少なくとも**この道具は、綴りの揺れを越えて当てる**。
    """
    return unicodedata.normalize("NFKC", (w or "")).translate(_SMALL).lower()


# ★2026-12-06 追加。**漢字の表記ゆれは loose() でも kana_variants() でも埋まらない。**
#   実例: `玉子焼き` を引いて「空き」と出たが、既公開は `卵焼き：焼くと言いながら、巻いている`。
#   `玉子`/`卵` は読みも字も違うので、小書き仮名の正規化でもカナ変換でも届かない。
#   **一般解は無いので、踏んだ組をここに手で足していく**（踏まないと分からない種類の穴）。
SPELL_PAIRS = [
    ("玉子", "卵"),
    ("蓮根", "れんこん"),
    ("薩摩芋", "さつまいも"),
    ("南瓜", "かぼちゃ"),
    ("大根", "だいこん"),
    ("人参", "にんじん"),
    ("饂飩", "うどん"),
    ("蕎麦", "そば"),
    ("海老", "えび"),
    ("烏賊", "いか"),
    ("蛸", "たこ"),
    ("鰤", "ぶり"),
    ("鮪", "まぐろ"),
    ("鰻", "うなぎ"),
    ("胡瓜", "きゅうり"),
    ("茄子", "なす"),
]


def spell_variants(w):
    """手入れの表記ゆれ辞書で、別の綴りも足す。"""
    out = {w}
    for a, b in SPELL_PAIRS:
        for x in list(out):
            if a in x:
                out.add(x.replace(a, b))
            if b in x:
                out.add(x.replace(b, a))
    return out


def kana_variants(w):
    """ひらがな⇄カタカナを行き来した綴りを足す。漢字は変換できないので、呼ぶ側が渡す。"""
    out = {w}
    hira = "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in w)
    kata = "".join(chr(ord(c) + 0x60) if "ぁ" <= c <= "ゖ" else c for c in w)
    out.add(hira)
    out.add(kata)
    return sorted(out)


def _load_conflict():
    """publisher の topic_conflict を取り出して返す（取れなければ None）。"""
    pub = os.path.join(ROOT, "CDO/outputs/note_publisher/publish_to_note.py")
    try:
        src = open(pub, encoding="utf-8").read()
        from pathlib import Path as _P
        ns = {"re": re, "os": os, "json": json, "Path": _P, "unicodedata": unicodedata,
              "__file__": pub}
        for a, b in (("REGISTRY_PATH = ", "def _ensure_"), ("def _norm_title(", "def _slug"),
                     ("def load_registry(", "def save_registry("),
                     ("TOPIC_STOPWORDS = {", "def _publish_one("),):
            try:
                i = src.index(a)
            except ValueError:
                continue
            j = src.index(b, i) if b in src[i:] else len(src)
            exec(src[i:j], ns)
        return ns.get("topic_conflict")
    except Exception:
        return None


def check_title(title: str) -> int:
    """**書く前に、公開時と同じ重複判定を回す。**

    ★2026-11-23 追加の理由:
      `ゆず` で引いて「空き」と出たので、ゆずの記事を1本書き上げた。
      ところが **2026-10-16 に『柚子：果肉を食べない果物』が公開済み**で、
      芯（中身を食べない）まで同じ**ほぼ完全な重複**だった。
      この検査は `kana_variants()` でひらがな⇄カタカナしか見ないので、
      **漢字の別表記は呼ぶ側が渡さないと見つからない**（docstring にそう書いてある）。
      ★★**綴りを突き合わせる方式では、`ゆず` と `柚子` の距離は埋まらない。**
      一方 **publisher の `topic_conflict()` はタイトル同士で判定するので、これは捕まえられた**
      （実際 R26 が公開の直前に止めた）。
      → **同じ判定を、書く前に回せるようにする。**
      使い方: `python3 ops/topic_check.py --title "ゆず：中身を、食べない果物"`
    """
    pub = os.path.join(ROOT, "CDO/outputs/note_publisher/publish_to_note.py")
    try:
        src = open(pub, encoding="utf-8").read()
        from pathlib import Path as _P
        ns = {"re": re, "os": os, "json": json, "Path": _P, "unicodedata": unicodedata,
              "__file__": pub}
        # ★publisher の本体を丸ごと import すると playwright が要るので、
        #   **必要な定義だけを切り出して実行する**（ここが publisher と同じ判定である根拠）。
        for a, b in (("REGISTRY_PATH = ", "def _ensure_"), ("def _norm_title(", "def _slug"),
                     ("def load_registry(", "def save_registry("),
                     ("TOPIC_STOPWORDS = {", "def _publish_one("),):
            try:
                i = src.index(a)
            except ValueError:
                continue
            j = src.index(b, i) if b in src[i:] else len(src)
            exec(src[i:j], ns)
        if "topic_conflict" not in ns:
            raise RuntimeError("topic_conflict を取り出せなかった")
    except Exception as e:
        print(f"判定不能: publisher の topic_conflict を読めなかった（{type(e).__name__}: {e}）")
        return 2
    hit = ns["topic_conflict"](title)
    if not hit:
        print(f"○ 重複なし  「{title}」")
        print("   ※ publisher が公開時に使うのと同じ判定（topic_conflict）を通した。")
        return 0
    entry, shared = hit
    name = entry.get("title") if isinstance(entry, dict) else str(entry)
    print(f"× 重複あり  「{title}」")
    print(f"   既公開: {str(name)[:70]}")
    print(f"   共有トークン: {'/'.join(sorted(shared))}")
    print("   → 題名を変えるか、題材そのものを変える。**公開時にはねられてその日の枠が消える。**")
    return 1


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if "--title" in sys.argv:
        i = sys.argv.index("--title")
        if i + 1 >= len(sys.argv):
            print("使い方: python3 ops/topic_check.py --title \"<記事のタイトル>\"")
            return 2
        return check_title(sys.argv[i + 1])
    # ★2026-12-06: **--kana を既定にした。** `甘エビ` を引いて「空き」と出たが、
    #   既公開は `甘えび`（ひらがな）で、**--kana を付けたときだけ当たった**。
    #   付け忘れが1回でもあると二度書く。広く当てて人が読むほうが安全なので、既定を反転した。
    #   どうしても綴りどおりに引きたいときは --strict。
    use_kana = "--strict" not in sys.argv
    if not args:
        print(__doc__)
        return 1
    titles = []
    if os.path.exists(REG):
        titles = [e.get("title", "") for e in json.load(open(REG, encoding="utf-8"))
                  if isinstance(e, dict)]
    files = [os.path.basename(f) for f in glob.glob(os.path.join(ROOT, "CMO/outputs/*note記事*.md"))]
    _conflict = _load_conflict()
    bodies = glob.glob(os.path.join(ROOT, "CMO/outputs/*note記事*.md"))

    for w in args:
        words = sorted({v for x in (kana_variants(w) if use_kana else [w])
                        for v in spell_variants(x)})
        th = [t for t in titles if any(loose(x) in loose(t) for x in words)]
        fh = [f for f in files if any(loose(x) in loose(f) for x in words)]
        nb = 0
        for b in bodies:
            try:
                if any(x in open(b, encoding="utf-8").read() for x in words):
                    nb += 1
            except OSError:
                pass
        # ★2026-12-05 追加の理由:
        #   `宇都宮餃子` を語モードで引いて **○空き** と出たので選びかけたが、
        #   publisher の topic_conflict は **既公開『…栃木・宇都宮の餃子（お取り寄せ⑳）』と
        #   トークン「餃子」を共有**していて、重複と判定した。
        #   ★★語モードは**綴りの一致しか見ない**ので、「宇都宮餃子」と「宇都宮の餃子」の
        #     間に入った「の」一文字で外れる。**綴り方式の限界は `ゆず`/`柚子` だけではない。**
        #   → 語モードでも、その語を含む仮のタイトルで **公開時と同じ判定**を必ず通す。
        gate = ""
        if _conflict is not None:
            try:
                hit = _conflict(f"{w}：{w}の話")
            except Exception:
                hit = None
            if hit:
                e, shared = hit
                nm = e.get("title") if isinstance(e, dict) else str(e)
                gate = f"\n        ⚠ 公開時の判定(topic_conflict)では**重複**: {str(nm)[:56]} ／ 共有トークン {'/'.join(sorted(shared))}"
        mark = "×既出" if (th or fh or gate) else "○空き"
        print(f"{mark}  {w}  （綴り: {'/'.join(words)}／小書き仮名・長音は無視して突合）")
        print(f"        公開タイトル {len(th)}件 / ファイル名 {len(fh)}件 / 本文に出てくる記事 {nb}本{gate}")
        for t in th[:3]:
            print(f"          公開: {t[:62]}")
        for f in fh[:3]:
            if not any(f[:-3] in t for t in th):
                print(f"          file: {f[:62]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
