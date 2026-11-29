#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""**本文から ★ と ⚠️ を外し、太字を元の量まで減らす。** 既定は読むだけ。

なぜ要るのか（2026-11-29・オーナー指摘「記事の文章が読みづらい／修正して欲しい」）:
  数えたら、**11月の記事は本文の行の 49%（最新のものは 78%）が `★` で始まり、
  84% が太字**になっていた。
  ★★**5月〜10月26日までの 410本は、これが 0% だった。**
  つまり**これは元のスタイルではなく、2026-10-27 から code が持ち込んだ癖**で、
  **47本に入り込んでいる**（公開済み42／未公開5）。

  ⚠️**`★` `★★` `★★★` は、もともと「自分用の強調の段階」**として
  検証ノートに書いていた記号で、**読者には意味が伝わらない。**
  それが本文ブロックに混ざったまま note に出ていた＝**海外読者も含めて、全員が見ている。**
  ★★★**強調が 84% なら、強調していないのと同じ**（どこを読めばいいか分からなくなる）。

直し方（**本文ブロックだけ**。検証ノートの ★ は自分の記録なので残す）:
  1. 行頭の `★` `★★` `★★★` を消す（英語側の `★ ` も同じ）
  2. `⚠️` の記号だけ消す。**文は残す**＝「確かめていない」という留保は
     この記事群の背骨（A5）なので、**意味は一字も減らさない。**
  3. ★を付けていた行の `**太字**` を外す。**それ以外の行の太字は触らない。**
     ＝10-09 の記事（★0%時代）は太字 5% だった。そこへ戻す。

使い方:
  python3 ops/clean_body_markup.py                 # 対象と、直す前後を見るだけ
  python3 ops/clean_body_markup.py --go            # 実際に書き換える
  python3 ops/clean_body_markup.py --only するめ    # 記事名の一部で絞る
"""
from __future__ import annotations

import glob
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BODY_RE = re.compile(r"(##\s*本文\s*\n+```\s*\n)(.*?)(\n```)", re.S)
STAR_HEAD = re.compile(r"^(\s*)★{1,3}\s*")


def clean_body(body: str) -> tuple[str, dict]:
    out, n_star, n_warn, n_bold = [], 0, 0, 0
    for line in body.split("\n"):
        had_star = bool(STAR_HEAD.match(line)) and "★" in line.lstrip()[:3]
        if had_star:
            line = STAR_HEAD.sub(r"\1", line, count=1)
            n_star += 1
        # 行の途中に残った ★ も落とす（「★★本文で…」のような書き方をしていた）
        if "★" in line:
            line = line.replace("★", "")
            n_star += 1
        if "⚠️" in line:
            # 記号だけ消して、文はそのまま残す
            line = line.replace("⚠️", "")
            line = re.sub(r"^(\s*)\s+", r"\1", line)
            n_warn += 1
        if had_star and "**" in line:
            before = line
            line = line.replace("**", "")
            if line != before:
                n_bold += 1
        # 記号を外した跡に残る二重スペースを畳む（「〜入れている。 親子丼も」のような跡）
        line = re.sub(r"(?<=\S)[ \u3000]{2,}(?=\S)", " ", line)
        line = re.sub(r"(?<=[。、」）])[ ]+(?=\S)", "", line)
        out.append(line.rstrip())
    return "\n".join(out), {"★": n_star, "⚠️": n_warn, "太字を外した行": n_bold}


def main() -> int:
    go = "--go" in sys.argv
    only = None
    if "--only" in sys.argv:
        i = sys.argv.index("--only")
        if i + 1 < len(sys.argv):
            only = sys.argv[i + 1]

    files = sorted(glob.glob(os.path.join(ROOT, "CMO/outputs/*note記事*.md")))
    targets = []
    for f in files:
        if only and only not in os.path.basename(f):
            continue
        src = open(f, encoding="utf-8").read()
        m = BODY_RE.search(src)
        if not m or "★" not in m.group(2):
            continue
        targets.append((f, src, m))

    if not targets:
        print("対象なし（本文に ★ の入った記事は見つかりませんでした）")
        return 0

    print(f"対象 {len(targets)}本" + ("" if go else "（読むだけ。実行するなら --go）"))
    total = {"★": 0, "⚠️": 0, "太字を外した行": 0}
    for f, src, m in targets:
        new_body, st = clean_body(m.group(2))
        for k in total:
            total[k] += st[k]
        name = os.path.basename(f)[:-3]
        print(f"\n── {name}")
        print("   " + " / ".join(f"{k} {v}" for k, v in st.items()))
        if not go:
            # 直したあとの冒頭を見せる（想像ではなく、実際に出る文を見て判断するため）
            head = [x for x in new_body.split("\n") if x.strip()][:4]
            for h in head:
                print("   | " + h[:76])
        else:
            open(f, "w", encoding="utf-8").write(
                src[:m.start(2)] + new_body + src[m.end(2):])

    print("\n" + "-" * 60)
    print("合計: " + " / ".join(f"{k} {v}" for k, v in total.items()))
    if go:
        print("書き換えました。")
        print("⚠️ **公開済みの記事は note 側も直す必要があります**＝")
        print("   python3 CDO/outputs/note_publisher/update_article.py <NID> <md> --go")
    else:
        print("何も変更していません。実行するなら --go を付けてください。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
