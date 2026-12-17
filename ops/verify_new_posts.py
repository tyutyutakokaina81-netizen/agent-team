#!/usr/bin/env python3
"""今朝公開した記事が、読者に見えていて見出し画像が付いているかを確かめる（ログアウト・読み取りのみ）。

2026-12-17 オーナー指示「毎朝、新しい記事をサムネ入りで確実に公開して」。
過去記事の点検はやめたかわりに、**その朝に出した記事だけ**を必ず見る。

使い方: python3 ops/verify_new_posts.py <new_ids.tsv>
  new_ids.tsv = note_id <TAB> 記事ファイル名(.md / 有料は .md)
直し方（自動）:
  - 見出し画像が無い → ops/header_image_todo.tsv に行を足す（同じ便の後半で後付けされる）
  - 公開されていない → ops/public_fix_todo.tsv に行を足す（同じ便の後半で下書きを公開する）
結果: ops/logs/verify_new_YYYY-MM-DD.tsv と標準出力の要約1行
"""
import json, sys, time, urllib.request, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
THUMBS = ROOT / "CDO/outputs/note_publisher/thumbnails"


def fetch(nid):
    req = urllib.request.Request(f"https://note.com/api/v3/notes/{nid}",
                                 headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8")).get("data") or {}


def check(nid):
    last = ("ERROR", "")
    for i in range(4):          # 見出し画像は公開直後に反映が遅れることがある
        try:
            d = fetch(nid)
            st = d.get("status") or "?"
            eye = d.get("eyecatch") or ""
            last = (st, eye)
            if st == "published" and eye:
                return last
        except Exception as e:  # 404 = 下書き・削除
            last = ("NOT_PUBLIC", str(e)[:60])
        time.sleep(20)
    return last


def main():
    src = Path(sys.argv[1])
    rows = [l.split("\t") for l in src.read_text(encoding="utf-8").splitlines() if l.strip()] if src.exists() else []
    today = datetime.date.today().isoformat()
    out = ROOT / f"ops/logs/verify_new_{today}.tsv"
    hit = ROOT / "ops/header_image_todo.tsv"
    pft = ROOT / "ops/public_fix_todo.tsv"
    have_h = hit.read_text(encoding="utf-8") if hit.exists() else ""
    have_p = pft.read_text(encoding="utf-8") if pft.exists() else ""
    ok = noimg = notpub = 0
    lines = []
    for r in rows:
        nid, name = r[0].strip(), (r[1].strip() if len(r) > 1 else "")
        st, eye = check(nid)
        if st == "published" and eye:
            res = "OK"; ok += 1
        elif st == "published":
            res = "NO_IMAGE"; noimg += 1
            jpg = THUMBS / (Path(name).stem + ".jpg")
            if jpg.exists() and nid not in have_h:
                with hit.open("a", encoding="utf-8") as f:
                    f.write(f"{nid}\t{jpg.relative_to(ROOT)}\n")
                res += "→後付けに登録"
            elif not jpg.exists():
                res += "（サムネのjpgが無い）"
        else:
            res = f"NOT_PUBLIC({st})"; notpub += 1
            if nid not in have_p:
                with pft.open("a", encoding="utf-8") as f:
                    f.write(f"{nid}\t{name}\t{today} 公開直後の確認で見えていない\n")
                res += "→公開し直しに登録"
        lines.append(f"{today}\t{nid}\t{res}\t{name}")
        print(f"  {nid}  {res}  {name[:50]}")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    print(f"=== 今朝の記事の確認: {len(rows)}本 / 見えていて画像あり {ok} / 画像なし {noimg} / 見えていない {notpub} ===")


if __name__ == "__main__":
    main()
