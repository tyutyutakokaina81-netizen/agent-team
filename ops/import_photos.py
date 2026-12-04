#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""フォルダに入れた写真を、まとめて見出し画像にする（オーナーの Mac で実行）。

なぜ要るのか（2026-12-04 に測って決めた）:
  書き上がっているのに公開できていない記事が **28本**あり、**全部サムネだけが無い**。
  9日分の記事が止まっている。リスト（ops/photo_requests.md）は 11-13 からあるが減らない。
  理由は2つあると見ている——①1本ずつ `use_my_photo.sh` を打つので 28回打つことになる
  ②一覧が1列で、家の中を行ったり来たりする並びだった。
  ②は `_await_photo.txt` に `#場:` を足して場所ごとにまとめた。①がこれ。

  ★1本ずつの `use_my_photo.sh` には、**閉じていない穴が2つ**あった。どちらもここで閉じる:
    (a) 取り込んでも **`_await_photo.txt` から消えない** → 次に一覧を作ると、もう撮ったものが
        また「撮ってください」に出る。オーナーには同じ依頼が繰り返し届く。
    (b) **公開済みの記事**に写真が来たとき、`ops/header_image_todo.tsv` に積まれない →
        `bash ops/fix_header_images.sh` が拾えず、note 側は無画像のまま残る。

使い方:
  python3 ops/import_photos.py ~/Desktop/写真          # 何が入るか見るだけ（既定）
  python3 ops/import_photos.py ~/Desktop/写真 --go     # 実際に入れて commit & push

写真の名前の付け方:
  **題材をファイル名にする**（例 `醤油.jpg` `落とし蓋.jpg` `ちゃぶ台.heic`）。
  iPhone の `IMG_1234.jpg` のままだと、どの記事のものか機械には分からない。
  名前が記事と1対1に決まらないものは**入れずに報告する**（取り違えると本文と違う写真が付く）。
"""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TH = os.path.join(ROOT, "CDO/outputs/note_publisher/thumbnails")
AWAIT = os.path.join(TH, "_await_photo.txt")
VERIFIED = os.path.join(TH, "_verified.txt")
PROV = os.path.join(TH, "_provenance.json")
TODO = os.path.join(ROOT, "ops/header_image_todo.tsv")
REG = os.path.join(ROOT, "CDO/outputs/note_publisher/published_registry.json")
EXT = (".jpg", ".jpeg", ".png", ".heic", ".heif", ".JPG", ".JPEG", ".PNG", ".HEIC", ".HEIF")


def waiting_stems() -> list:
    out = []
    for raw in open(AWAIT, encoding="utf-8").read().splitlines():
        s = raw.strip()
        if s and not s.startswith("#"):
            out.append(s)
    return out


def published_map() -> dict:
    """記事stem -> note_id（公開済みのものだけ）。読めなければ空。"""
    try:
        data = json.load(open(REG, encoding="utf-8"))
    except Exception:
        return {}
    items = data if isinstance(data, list) else list(
        data.get("articles", data).values() if isinstance(data.get("articles", data), dict)
        else data.get("articles", []))
    titles = {}
    for it in items:
        if not isinstance(it, dict):
            continue
        url = str(it.get("url") or "")
        nid = it.get("note_id") or (url.rsplit("/n/", 1)[-1] if "/n/" in url else "")
        if it.get("title") and nid:
            titles[str(it["title"])] = nid
    out = {}
    for p in glob.glob(os.path.join(ROOT, "CMO/outputs/*note記事*.md")):
        m = re.search(r"##\s*タイトル\s*\n+```\s*\n(.+?)\n```", open(p, encoding="utf-8").read(), re.S)
        if m and m.group(1).strip() in titles:
            out[os.path.basename(p)[:-3]] = titles[m.group(1).strip()]
    return out


def topic_of(stem: str) -> str:
    return stem.split("note記事_", 1)[1].split("_", 1)[0] if "note記事_" in stem else stem


def clean_key(name: str) -> str:
    """`醤油 2.jpg` `落とし蓋-1.jpg` のような複製名の尾を落とす（macOS が勝手に付ける）。"""
    k = os.path.splitext(name)[0].strip()
    return re.sub(r"[ 　_\-]*\(?\d+\)?$", "", k).strip()


def match(key: str, stems: list):
    """(完全一致, 部分一致) を返す。

    ★2026-12-04: 最初は「完全一致が無ければ部分一致を採る」作りにしたが、**テストで落ちた**。
      `焼き.jpg` が `焼きラーメン` に1件だけ当たり、**黙って採られた**。
      部分一致が1件しかないことは、それが正しいことを少しも意味しない
      （`焼き` と名付けた人は山賊焼きのつもりだったかもしれない）。
      ★**本文と違う写真が付くのは、サムネが無いより悪い**（読者には間違いだと分からない）。
      → **完全一致だけを自動で入れる**。部分一致は止めて見せるだけにし、
        `--loose` を付けたときだけ入れる。ふつうは一覧に出ている題材そのものを
        ファイル名にすれば完全一致になる。
    """
    exact = [s for s in stems if topic_of(s) == key]
    if exact:
        return exact, []
    loose = [s for s in stems if key and (key in topic_of(s) or key in s)]
    return [], loose


def to_jpeg(src: str, dst: str) -> str:
    """HEIC/PNG は jpeg に変換して置く。macOS の sips を使う。無ければそのまま置く。"""
    if src.lower().endswith((".jpg", ".jpeg")):
        shutil.copyfile(src, dst)
        return "copy"
    if shutil.which("sips"):
        r = subprocess.run(["sips", "-s", "format", "jpeg", src, "--out", dst],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if r.returncode == 0 and os.path.exists(dst):
            return "sips で jpeg に変換"
    shutil.copyfile(src, dst)
    return "そのままコピー（⚠️jpeg でない可能性）"


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    go = "--go" in sys.argv[1:]
    if not args:
        print(__doc__.split("使い方:")[1].strip())
        return 1
    folder = os.path.expanduser(args[0])
    if not os.path.isdir(folder):
        print(f"✗ フォルダがありません: {folder}")
        return 1

    photos = sorted(p for p in glob.glob(os.path.join(folder, "*")) if p.endswith(EXT))
    if not photos:
        print(f"✗ {folder} に写真がありません（{'/'.join(sorted(set(e.lower() for e in EXT)))}）")
        return 1

    stems = waiting_stems()
    pub = published_map()
    loose_ok = "--loose" in sys.argv[1:]
    plan, ambiguous, loose, unknown = [], [], [], []
    taken = set()
    for ph in photos:
        key = clean_key(os.path.basename(ph))
        ex, lo = match(key, stems)
        ex = [h for h in ex if h not in taken]
        lo = [h for h in lo if h not in taken]
        if len(ex) == 1:
            plan.append((ph, ex[0]))
            taken.add(ex[0])
        elif len(ex) > 1:
            ambiguous.append((ph, ex))
        elif len(lo) == 1 and loose_ok:
            plan.append((ph, lo[0]))
            taken.add(lo[0])
        elif lo:
            loose.append((ph, lo))
        else:
            unknown.append(ph)

    print(f"■ 写真 {len(photos)}枚 / 写真待ちの記事 {len(stems)}本\n")
    if plan:
        print(f"✅ 入れられる: {len(plan)}件")
        for ph, stem in plan:
            where = f"公開済み（{pub[stem]}）→ 見出し画像を後付け" if stem in pub else "未公開 → これで1本出せる"
            print(f"   {os.path.basename(ph):<28} → {topic_of(stem):<12} [{where}]")
    if ambiguous:
        print(f"\n⚠️ どの記事か決まらない: {len(ambiguous)}件（**入れません**。名前を題材そのものにしてください）")
        for ph, hits in ambiguous:
            print(f"   {os.path.basename(ph)} → {', '.join(topic_of(h) for h in hits)}")
    if loose:
        print(f"\n⚠️ 名前が題材そのものでない: {len(loose)}件（**入れません**）")
        for ph, hits in loose:
            print(f"   {os.path.basename(ph)} → 近いのは {', '.join(topic_of(h) for h in hits)}")
        print("   ※ ファイル名を題材そのものにするのがいちばん確実です。")
        print("     どうしてもこのまま入れるなら --loose を付けてください（1件のときだけ入ります）。")
    if unknown:
        print(f"\n⚠️ 写真待ちの記事に当たらない: {len(unknown)}件（**入れません**）")
        for ph in unknown:
            print(f"   {os.path.basename(ph)}")
        print("   ※ 写真待ちの題材は `python3 ops/photo_requests.py` で見られます")
    left = [s for s in stems if s not in taken]
    print(f"\n■ 入れたあとに残る写真待ち: {len(left)}本")

    if not plan:
        print("\n入れられるものがありません。")
        return 1
    if not go:
        print("\n——ここまでは見ただけです。入れるなら、同じコマンドの最後に --go を付けてください。")
        return 0

    # ---- ここから実行 ----
    os.makedirs(TH, exist_ok=True)
    prov = json.load(open(PROV, encoding="utf-8")) if os.path.exists(PROV) else {}
    ver = open(VERIFIED, encoding="utf-8").read() if os.path.exists(VERIFIED) else ""
    ver_add, todo_add, done = [], [], []
    for ph, stem in plan:
        dst = os.path.join(TH, stem + ".jpg")
        how = to_jpeg(ph, dst)
        if stem not in ver:
            ver_add.append(stem)
        prov[stem] = {"backend": "owner", "file": os.path.basename(ph),
                      "license": "owner own work", "author": "owner",
                      "note": "オーナーが撮影した実物。クレジット表示は不要"}
        md = os.path.join(ROOT, "CMO/outputs", stem + ".md")
        if os.path.exists(md):
            src = open(md, encoding="utf-8").read()
            keep = [l for l in src.split("\n") if "（見出し画像：" not in l]
            if len(keep) != len(src.split("\n")):
                open(md, "w", encoding="utf-8").write("\n".join(keep))
        if stem in pub:
            todo_add.append(f"{pub[stem]}\tCDO/outputs/note_publisher/thumbnails/{stem}.jpg")
        done.append((stem, how))

    if ver_add:
        if ver and not ver.endswith("\n"):
            open(VERIFIED, "a", encoding="utf-8").write("\n")
        open(VERIFIED, "a", encoding="utf-8").write("\n".join(ver_add) + "\n")
    json.dump(prov, open(PROV, "w", encoding="utf-8"), ensure_ascii=False, indent=1, sort_keys=True)
    if todo_add:
        cur = open(TODO, encoding="utf-8").read() if os.path.exists(TODO) else ""
        if cur and not cur.endswith("\n"):
            cur += "\n"
        open(TODO, "w", encoding="utf-8").write(cur + "\n".join(todo_add) + "\n")

    # ★入れたものは写真待ちから消す（1本ずつの use_my_photo.sh が閉じていなかった穴）
    kept, drop = [], {s for s, _ in done}
    for raw in open(AWAIT, encoding="utf-8").read().split("\n"):
        if raw.strip() in drop:
            kept.append("# 2026-12-04〜 取り込み済み（オーナー撮影）: " + raw.strip())
        else:
            kept.append(raw)
    open(AWAIT, "w", encoding="utf-8").write("\n".join(kept))

    print(f"\n✅ {len(done)}件 入れました")
    for stem, how in done:
        print(f"   {topic_of(stem):<12} {how}")
    if todo_add:
        print(f"✅ 公開済み {len(todo_add)}件を ops/header_image_todo.tsv に積みました"
              " → `bash ops/fix_header_images.sh` で note 側に後付けできます")
    print("✅ 写真待ちリストから外しました")

    if "--no-git" in sys.argv[1:]:
        print("（--no-git なので commit も push もしていません）")
        return 0

    # ★`thumbnails/` は .gitignore で丸ごと除外されている（ふつうは Actions の bot が入れる）。
    #   **`git add -A` では入らない**ので `-f` が要る。2026-12-04 に白子の実写がこれで
    #   オーナーの clone に届かず、note 既定サムネのまま公開された（R54 はこの穴を塞ぐ検査）。
    def git(*a):
        return subprocess.run(["git", "-C", ROOT] + list(a),
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
    git("add", "-f", VERIFIED, PROV, AWAIT)
    for stem, _ in done:
        git("add", "-f", os.path.join(TH, stem + ".jpg"))
    if todo_add:
        git("add", "-f", TODO)
    git("add", "-A")
    if git("diff", "--cached", "--quiet") == 0:
        print("（git に変化がありません）")
        return 0
    git("commit", "-qm", f"thumb: オーナー撮影の写真 {len(done)}件を見出し画像に")
    for i in (1, 2, 3):
        if git("push", "-q", "origin", "HEAD:main") == 0:
            print("✅ push しました")
            break
        git("pull", "--rebase", "-q", "origin", "main")
    else:
        print("⚠️ push に失敗しました。commit は手元に残っています")
    return 0


if __name__ == "__main__":
    sys.exit(main())
