#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""今日Xに貼る文面を1つのファイルに書き出す（APIキーが無くても投稿できるようにする）。

なぜ要るのか（2026-12-05 に測って決めた）:
  X の投稿待ちは **250本**あり、累計の投稿は **4本**、最後の投稿は24日前。
  道具は 2026-09-01 から全部そろっている——`ops/x_poster.py`（投稿）、`ops/run_x.sh`
  （対話でキーを入れる・投稿せず接続だけ確かめる・手貼り用に出す・記録を取り消す）、
  そして `ops/cowork_run.sh` は**キーが入っていれば毎朝1本だけ自動投稿する**ところまで書いてある。
  ★**止まっているのは4つのキーの値だけ**（`~/.x_keys.env` はあるが中身が空）。3か月動いていない。

  ⚠️**ここで見つけた穴**＝キーが無い日、定期便は「キー未投入」と報告するだけで、
  **その日に貼るべき文面を渡していない**。手で貼る道（API登録が要らない道）が実質閉じていた。
  `run_x.sh --manual` は文面を出すが、**Mac のターミナルに出るだけ**で、
  オーナーが別のコマンドを打たないと見えない。**手順が増えると動かない**（X が126日ゼロだったのと同じ型）。

  → このスクリプトは**ファイルに書き出して git に乗せる**。commit されるので、
    オーナーは Mac でもスマホでも（GitHub 上でも）開いて、そのままコピーできる。
    コマンドを打つ必要がない。

使い方:
  python3 ops/x_today.py            # ops/x_today.txt に書き出す（投稿はしない）
  python3 ops/x_today.py --stdout   # 標準出力にも出す（定期便の報告に載せるため）

投稿したあと:
  bash ops/run_x.sh --posted        # 先頭スレッドを「投稿済み」として記録する
  （記録しないと翌日も同じ文面が出る。実績を水増ししないため、取り消しは --undo）
"""
from __future__ import annotations

import datetime
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "ops"))
OUT = os.path.join(ROOT, "ops", "x_today.txt")

# ★パーサは x_poster から読む。**二つ目のパーサを書かない**
#   （このリポジトリで何度もやっている「2か所が食い違う」失敗を避ける）。
import x_poster  # noqa: E402


def build() -> tuple:
    """(本文, 見出し1行) を返す。出すものが無ければ (None, 理由)。"""
    threads = x_poster.parse_threads(x_poster.QUEUE)
    pending = [t for t in threads if not t["posted"] and t["tweets"] and not t["blocked"]]
    if not pending:
        return None, "投稿できるスレッドが無い（キューが空か、全部 blocked）"
    t = pending[0]
    over = [i for i, tw in enumerate(t["tweets"], 1) if len(tw) > x_poster.MAXLEN]
    if over:
        return None, f"先頭 {t['slug']} に280字超のツイートがある（#{','.join(map(str, over))}）"

    today = datetime.date.today().isoformat()
    head = f"{t['slug']}（{len(t['tweets'])}ツイート）"
    lines = [
        f"# 今日Xに貼る文面  {today}",
        f"# {head}  ／ 未投稿 {len(pending)}本",
        "#",
        "# 下の --- の間をそのままコピーして X に貼ってください。",
        "# 2ツイート以上あるときは、1つ目を投稿 → それに返信する形で2つ目、と続けます。",
        "#",
        "# 貼り終わったら、Mac で1回だけ:  bash ops/run_x.sh --posted",
        "#   （記録しないと、翌日も同じ文面がここに出ます）",
        "",
    ]
    for i, tw in enumerate(t["tweets"], 1):
        lines.append(f"--- {i}/{len(t['tweets'])}  ({len(tw)}字) ---")
        lines.append(tw)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n", head


def main() -> int:
    body, head = build()
    if body is None:
        # 出すものが無いときも**ファイルを残す**（前日の文面が残り続けて取り違えるのを防ぐ）。
        with open(OUT, "w", encoding="utf-8") as f:
            f.write(f"# 今日Xに貼る文面  {datetime.date.today().isoformat()}\n"
                    f"# 出せるものがありません: {head}\n")
        print(f"出せるものがありません: {head}")
        return 1
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(body)
    print(f"書き出しました: ops/x_today.txt  （{head}）")
    if "--stdout" in sys.argv[1:]:
        print()
        print(body)
    return 0


if __name__ == "__main__":
    sys.exit(main())
