#!/usr/bin/env python3
"""見出し画像を後から付けた公開記事に、写真のクレジット行を「末尾に足す」形で載せる準備をする。

2026-12-13 オーナー「見出し画像の無い記事も直して」。80本近くに見出し画像を後付けした。
CC BY / CC BY-SA の写真は、記事のどこかに撮影者とライセンスを書く義務がある。

これまでの道具（fix_credits_on_note.sh → update_article.py）は **本文を md で丸ごと差し替える**。
今それを使うと、あとから記事に足した「有料記事の案内」（append_paid_footer.py が足したもの）が
**消える**。だから使わない。代わりに、毎日動いている append_paid_footer.py の仕組み
（末尾に数行を足して「更新する」）に、クレジット行を1本ずつ載せる。

やること:
  ops/credit_update_todo.tsv のうち、credit_update_done.tsv に無い記事について、
  md の「（見出し画像：…）」の行を取り出し、paid_footer_manifest.json に
  key="credit|<note_id>" で足す（同じ key があれば足さない＝何度回しても同じ）。
使い方: python3 ops/build_credit_manifest.py [--go]
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TODO = ROOT / "ops" / "credit_update_todo.tsv"
DONE = ROOT / "ops" / "credit_update_done.tsv"
MANIFEST = ROOT / "CDO" / "outputs" / "note_footer" / "paid_footer_manifest.json"


def main():
    go = "--go" in sys.argv
    done = {l.split("\t")[0] for l in DONE.read_text(encoding="utf-8").splitlines() if l.strip()} if DONE.exists() else set()
    items = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else []
    have = {i.get("key") or i["note_id"] for i in items}
    added = 0
    for ln in TODO.read_text(encoding="utf-8").splitlines():
        p = ln.split("\t")
        if len(p) < 2 or p[0].startswith("#") or p[0] == "note_id" or p[0] in done:
            continue
        nid, md = p[0], ROOT / p[1]
        key = f"credit|{nid}"
        if key in have or not md.exists():
            continue
        credit = next((l for l in md.read_text(encoding="utf-8").splitlines() if l.startswith("（見出し画像：")), "")
        if not credit:
            continue
        items.append({"note_id": nid, "key": key, "title": p[2] if len(p) > 2 else "", "stem": md.stem,
                      "footer": "\n" + credit})
        have.add(key)
        added += 1
    print(f"クレジット行を足す記事: {added} 本" + ("" if go else "（表示だけ。--go で書く）"))
    if go and added:
        MANIFEST.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
