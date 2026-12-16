#!/usr/bin/env python3
"""公開中の記事で、同じタイトルが2本以上あるものを探し、余分なものを「下書きに戻す」（削除はしない）。

2026-12-16: Mac のリポジトリが壊れて『公開した』記録が push されず、12-14〜16 の便が
キューに残った記事を毎朝もう一度公開していた（有料3本目が5本など）。

残すもの: published_registry.json に載っている ID（＝記録のある1本）。
          登録が無いタイトルは、いちばん新しい1本を残す。
下げるもの: それ以外の同じタイトルの記事 → _cowork_unpublish_by_id.py --go で下書きへ。
            下げたものは ops/intentional_drafts.tsv に理由つきで足す（点検が『公開漏れ』と誤報しないように）。

使い方: python3 _cowork_find_duplicates.py [--go] [--pages 6]
  --go なし＝一覧を出すだけ（何も押さない）。
"""
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
import publish_to_note as P  # noqa: E402

GO = "--go" in sys.argv
PAGES = int(sys.argv[sys.argv.index("--pages") + 1]) if "--pages" in sys.argv else 6
REG = HERE / "published_registry.json"
INTENT = ROOT / "ops" / "intentional_drafts.tsv"


def main():
    reg = json.loads(REG.read_text(encoding="utf-8"))
    known = {m.group(1) for r in reg for m in [re.search(r"/n/(n[0-9a-f]{12})", r.get("url", "") or "")] if m}
    from playwright.sync_api import sync_playwright
    groups = {}
    with sync_playwright() as pw:
        ctx = P.load_context(pw)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            page.goto("https://note.com/", wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(1500)
            for pg in range(1, PAGES + 1):
                r = page.evaluate(
                    "async(u)=>{const r=await fetch(u,{credentials:'include'});return{s:r.status,t:await r.text()}}",
                    f"https://note.com/api/v2/creators/{P.AUTHOR_ID}/contents?kind=note&page={pg}")
                if r["s"] != 200:
                    break
                d = json.loads(r["t"]).get("data", {})
                notes = d.get("contents", d.get("notes", [])) if isinstance(d, dict) else []
                for n in notes:
                    groups.setdefault(P._norm_title(str(n.get("name") or "")), []).append(
                        (n.get("key"), str(n.get("publishAt") or n.get("publish_at") or ""), str(n.get("name"))[:60]))
                if d.get("isLastPage") or not notes:
                    break
        finally:
            ctx.close()

    dups = {t: v for t, v in groups.items() if t and len(v) > 1}
    print(f"=== 同じタイトルの公開記事: {len(dups)} 組 ===")
    plan = []
    for t, v in dups.items():
        # 今回の事故の分だけ扱う＝12-13 以降に公開された記事を含む組。昔からある重複には触らない。
        if not any(p_[:10] >= "2026-12-13" for _, p_, _ in v):
            print(f"  （古い重複なので触らない）{v[0][2]}")
            continue
        _known_here = [k for k, _, _ in v if k in known]
        if len(_known_here) > 1:
            print(f"  （記録に2本以上あるので触らない＝人が見る）{v[0][2]}: {' '.join(_known_here)}")
            continue
        keep = (_known_here[0] if _known_here else None) or sorted(v, key=lambda x: x[1])[-1][0]
        drop = [k for k, _, _ in v if k != keep]
        print(f"  {v[0][2]}\n    残す: {keep}\n    下書きへ: {' '.join(drop)}")
        plan += [(k, v[0][2], keep) for k in drop]
    print(f"下書きへ戻す: {len(plan)} 本" + ("" if GO else "（表示だけ。--go で実行）"))
    if not GO or not plan:
        return 0
    ok = 0
    for nid, title, keep in plan:
        out = subprocess.run([sys.executable, str(HERE / "_cowork_unpublish_by_id.py"), nid, "--go"],
                             capture_output=True, text=True, timeout=300)
        tail = (out.stdout + out.stderr).strip().splitlines()[-1:] or [""]
        print(f"  {nid}: {tail[0][:120]}")
        if "DONE: 下書きに戻す" in out.stdout:
            ok += 1
            with INTENT.open("a", encoding="utf-8") as fh:
                fh.write(f"{nid}\t重複公開の余り（2026-12-14〜16 の Mac の push 失敗で毎朝再公開された）。残したのは {keep}\t{title}\n")
            print(f"DUPLICATE_UNPUBLISHED\t{nid}\t{keep}")
    print(f"=== 結果: 下書きへ戻した {ok} / {len(plan)} ===")
    return 0 if ok == len(plan) else 1


if __name__ == "__main__":
    sys.exit(main())
