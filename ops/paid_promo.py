#!/usr/bin/env python3
"""有料記事が公開されたら、題材の近い**公開中の無料記事**の末尾に、その有料記事への案内を登録する。

なぜ（2026-12-11・オーナー「有料記事が売れるのか検証したい」「マーケも必要なので構造的に・毎日稼働」）:
  有料記事は、無料記事を読んだ人の『次の一本』として見つかるのがいちばん自然な入口になる。
  案内の差し込み自体は append_paid_footer.py（毎朝の cowork_run.sh が1日10本まで実行・43本で実績あり）が
  やってくれるが、**新しい有料記事を案内の対象に加える工程が無かった**。ここを埋める。

やること:
  1. ops/public_status.tsv の PUBLIC の記事から、キーワードがタイトルに入っている無料記事を選ぶ
     （有料記事・保存版は除外。ops/note_stats.tsv に PV があれば、読まれている記事を優先）。
  2. CDO/outputs/note_footer/paid_footer_manifest.json に、{note_id, key, title, stem, footer} を足す。
     key は「無料記事ID|有料記事ID」＝同じ無料記事に別の有料記事の案内を足せる（append 側も対応済み）。
  ※ note には触らない（code は note を開けない）。実際の差し込みは翌朝の自動実行。

使い方（リポジトリのルートから）:
  python3 ops/paid_promo.py --paid-id n1234567890a --title "記事の題名" \\
      --keywords 冬,雪,黒部,立山 --pitch "この冬の閉まる場所・冬だけ開く場所の一覧" --price 300
  （既定は表示だけ。--go を付けると manifest に書く。--n で本数・既定5）
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATUS = ROOT / "ops" / "public_status.tsv"
STATS = ROOT / "ops" / "note_stats.tsv"
MANIFEST = ROOT / "CDO" / "outputs" / "note_footer" / "paid_footer_manifest.json"
AUTHOR = "safe_canna441"
PAID_HINTS = ("有料", "保存版", "¥", "円・")


def load_public() -> list[tuple[str, str]]:
    rows = []
    for ln in STATUS.read_text(encoding="utf-8").splitlines():
        if ln.startswith("#") or not ln.strip():
            continue
        p = ln.split("\t")
        if len(p) >= 4 and p[1] == "PUBLIC":
            rows.append((p[0], p[3]))
    return rows


def load_pv() -> dict[str, int]:
    pv = {}
    if not STATS.exists():
        return pv
    head = None
    for ln in STATS.read_text(encoding="utf-8").splitlines():
        if ln.startswith("#") or not ln.strip():
            continue
        p = ln.split("\t")
        if p[0] == "note_id":
            head = p
            continue
        if head and "pv" in head:
            v = p[head.index("pv")] if len(p) > head.index("pv") else ""
            if v.isdigit():
                pv[p[0]] = int(v)
    return pv


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--paid-id", required=True)
    ap.add_argument("--article", help="有料記事の md。<!-- PROMO keywords=... pitch=... --> と題名・価格を読む")
    ap.add_argument("--title")
    ap.add_argument("--keywords", help="カンマ区切り")
    ap.add_argument("--pitch", help="有料記事に何が入っているかを一行で")
    ap.add_argument("--price", type=int)
    ap.add_argument("--n", type=int, default=5)
    ap.add_argument("--go", action="store_true")
    a = ap.parse_args()
    if a.article:
        import re
        md = Path(a.article).read_text(encoding="utf-8")
        m = re.search(r"<!--\s*PROMO\s+keywords=(.+?)\s+pitch=(.+?)\s*-->", md)
        if not m:
            raise SystemExit(f"PROMO 行が無い: {a.article}（<!-- PROMO keywords=冬,雪 pitch=… --> を書く）")
        a.keywords = a.keywords or m.group(1)
        a.pitch = a.pitch or m.group(2)
        mt = re.search(r"##\s*タイトル\s*\n```\n(.+?)\n```", md)
        a.title = a.title or (mt.group(1).strip() if mt else "")
        mp = re.search(r"PAYWALL[^>]*price\s*=\s*(\d+)", md)
        a.price = a.price or (int(mp.group(1)) if mp else None)
    if not (a.title and a.keywords and a.pitch and a.price):
        raise SystemExit("題名・キーワード・一行説明・価格が揃っていない（--article か各引数で渡す）")

    kws = [k.strip() for k in a.keywords.split(",") if k.strip()]
    pv = load_pv()
    items = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else []
    have = {i.get("key") or i["note_id"] for i in items}

    cands = []
    for nid, title in load_public():
        if nid == a.paid_id or any(h in title for h in PAID_HINTS):
            continue
        hits = sum(1 for k in kws if k in title)
        if hits == 0:
            continue
        key = f"{nid}|{a.paid_id}"
        if key in have:
            continue
        cands.append((hits, pv.get(nid, 0), nid, title, key))
    cands.sort(key=lambda x: (-x[0], -x[1]))
    pick = cands[: a.n]

    url = f"https://note.com/{AUTHOR}/n/{a.paid_id}"
    footer = (f"\n---\n\n📘 {a.pitch}を、日付つきでまとめました（有料・¥{a.price}）。\n"
              f"・{a.title}\n{url}\n\n"
              f"🌍 For overseas readers: the paid part includes a full English version.")

    print(f"有料記事: {a.title}（¥{a.price}・{a.paid_id}）")
    print(f"候補 {len(cands)} 本 → 登録 {len(pick)} 本（キーワード: {', '.join(kws)}）")
    for hits, v, nid, title, _ in pick:
        print(f"  {nid}  一致{hits}  PV{v}  {title[:40]}")
    if not pick:
        print("⚠️ 一致する公開中の無料記事が無い。--keywords を広げる（地名・季節・題材の語）")
        return
    if not a.go:
        print("（表示だけ。manifest に書くには --go）")
        return
    for _, _, nid, title, key in pick:
        items.append({"note_id": nid, "key": key, "title": title, "stem": "", "footer": footer})
    MANIFEST.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"✅ manifest に {len(pick)} 本を足した（翌朝の自動実行が1日10本まで差し込む）")


if __name__ == "__main__":
    main()
