#!/usr/bin/env python3
"""note 記事の md を組み立てる（日本語本編＋英語全訳を本文ブロックに入れる既定の形）。

2026-12-16: 以前は scratchpad の assemble.py を使っていたが、コンテナが替わって消えた。リポジトリに置く。

使い方: python3 ops/build_note_article.py <config.json>
config:
  out      出力パス（CMO/outputs/YYYY-MM-DD_note記事_<題材>_<副題>.md）
  h1       見出し（『題材 — 副題』）
  title    note のタイトル
  jp, en   日本語本編・英語全訳のテキストファイル（英語は【English】の行から始める）
  follow   （任意）区切り線の後に入れるフォロー案内の1行
  links    [[note_id, タイトル], ...]（あわせて読む・3本）
  tags     ハッシュタグの行（#… #…）
  date     YYYY-MM-DD
  kind     種別（例『note記事（食／…）』）
  mag      マガジン名
  notes    事実検証ノートの本文（行頭『- 』の行をそのまま書く）
"""
import json
import sys
from pathlib import Path

B = "`" * 3


def main():
    c = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    jp = Path(c["jp"]).read_text(encoding="utf-8").rstrip("\n")
    en = Path(c["en"]).read_text(encoding="utf-8").rstrip("\n")
    links = "\n".join(f"・{t}\nhttps://note.com/safe_canna441/n/{nid}" for nid, t in c["links"])
    follow = (c.get("follow", "") + "\n\n") if c.get("follow") else ""
    # 2026-12-26 修正：英語の先頭に【English】見出しが無いまま組んでいた（12-21〜12-30 の30本）。無ければ足す。
    if not en.lstrip().startswith("【English】"):
        en = "【English】\n\n" + en.lstrip()
    body = f"{jp}\n\n――――――――――\n{follow}あわせて読む\n{links}\n\n［写真1］\n\n――――――――――\n{en}"
    md = f"""# note記事：{c['h1']}

## タイトル
{B}
{c['title']}
{B}

## 本文
{B}
{body}
{B}

## ハッシュタグ
{B}
{c['tags']}
{B}

**記事情報**
- 日付: {c['date']}
- 種別: {c['kind']}
- マガジン: {c['mag']}
- 文字数: 本文 {len(body):,} 字（日本語本編 {len(jp):,} / 英語 {len(en):,}）

## 事実検証ノート
{c['notes'].rstrip()}
"""
    Path(c["out"]).write_text(md, encoding="utf-8")
    print(f"{c['out']}  本文 {len(body):,} 字")


if __name__ == "__main__":
    main()
