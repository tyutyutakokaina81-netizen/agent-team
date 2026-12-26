#!/usr/bin/env python3
"""公開済みの有料記事の価格を、目標価格にそろえる（2026-12-13 オーナー「過去の記事の価格も変えた方がいいなら修正して」）。

分析（CAO/outputs/2026-12-13_有料収益化_本数と価格の分析.md）で、初売上までは ¥100 に決めた。
新しい有料記事だけ ¥100 にすると、古い ¥300/¥500 の記事と値段がばらばらになる。

やること（1本ずつ）:
  1. note の API で、公開中の有料記事（price>0）を全部数える
  2. 目標価格と違う記事だけ、編集画面の /publish/ を開いて価格を入れる
  3. 価格が入ったことを画面で確かめてから「更新する」を押す（確かめられなければ押さない＝何も変えない）
  4. 公開 API で price==目標 かつ can_read==False（＝有料ラインが効いたまま）を確かめる

安全:
  - --go が無ければ表示だけ（何も押さない）
  - 価格を確かめられなかった記事は「更新する」を押さない
  - 更新後に can_read が True（＝全文が無料で読める）になったら ALERT を出す（人が直す）
使い方: python3 _cowork_reprice_paid.py [--price 100] [--go]
"""
import json
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import publish_to_note as P  # noqa: E402
import publish_paid_note as PP  # noqa: E402

AUTHOR = "safe_canna441"


def _arg(name, default=None):
    if name in sys.argv:
        i = sys.argv.index(name)
        return sys.argv[i + 1] if i + 1 < len(sys.argv) else default
    return default


def v3(nid):
    req = urllib.request.Request(f"https://note.com/api/v3/notes/{nid}", headers={"User-Agent": "Mozilla/5.0"})
    d = json.load(urllib.request.urlopen(req, timeout=20))
    return d.get("data", d)


def _intentional_drafts():
    p = Path(__file__).resolve().parents[3] / "ops" / "intentional_drafts.tsv"
    try:
        return {l.split("\t")[0] for l in p.read_text(encoding="utf-8").splitlines() if l and not l.startswith("#")}
    except Exception:
        return set()


def list_paid(page):
    out = []
    for pg in range(1, 30):
        r = page.evaluate("""async(u)=>{const r=await fetch(u,{credentials:'include'});return{s:r.status,t:await r.text()}}""",
                          f"https://note.com/api/v2/creators/{AUTHOR}/contents?kind=note&page={pg}")
        if r["s"] != 200:
            break
        d = json.loads(r["t"]).get("data", {})
        notes = d.get("contents", d.get("notes", [])) if isinstance(d, dict) else []
        for n in notes:
            pr = n.get("price", 0) or 0
            # 2026-12-26：下書きに戻した重複（ops/intentional_drafts.tsv）や下書きは対象にしない
            #   （ICOCA の重複4本が『公開中』と表示されていた。更新ボタンしか押さないので実害はなかったが、数え方を正す）
            if n.get("status") not in (None, "published") or n.get("key") in _intentional_drafts():
                continue
            if int(pr) > 0:
                out.append((n.get("key"), int(pr), str(n.get("name"))[:60]))
        if d.get("isLastPage") or not notes:
            break
    return out


def click_update(page) -> bool:
    for lbl in ("更新する",):
        try:
            b = page.locator(f'button:has-text("{lbl}")').last
            if b.is_visible(timeout=4000):
                b.click()
                page.wait_for_timeout(2500)
                for c in ("更新する", "OK"):
                    try:
                        d = page.locator(f'[role="dialog"] >> button:has-text("{c}")').last
                        if d.is_visible(timeout=800):
                            d.click()
                            page.wait_for_timeout(1500)
                            break
                    except Exception:
                        continue
                return True
        except Exception:
            continue
    return False


def main():
    target = int(_arg("--price", "100"))
    go = "--go" in sys.argv
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        ctx = P.load_context(pw)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            page.goto("https://note.com/", wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(1500)
            paid = list_paid(page)
            print(f"=== 公開中の有料記事 {len(paid)}本（目標 ¥{target}）===")
            for k, pr, nm in paid:
                print(f"  {k}  ¥{pr}  {nm}")
            todo = [(k, pr, nm) for k, pr, nm in paid if pr != target]
            print(f"価格を変える: {len(todo)}本" + ("" if go else "（表示だけ。--go で実行）"))
            if not go:
                return 0
            ok = ng = 0
            for k, pr, nm in todo:
                print(f"--- {k} ¥{pr} → ¥{target}  {nm}")
                page.goto(f"https://editor.note.com/notes/{k}/publish/", wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(4000)
                if not PP._try_set_price_on_publish(page, target):
                    print(f"REPRICE_SKIP\t{k}\t価格を確かめられない＝押していない")
                    ng += 1
                    continue
                if not page.locator('button:has-text("更新する")').last.is_visible():
                    PP._confirm_paid_boundary(page)
                if not click_update(page):
                    print(f"REPRICE_SKIP\t{k}\t「更新する」が見つからない＝保存していない")
                    ng += 1
                    continue
                time.sleep(4)
                try:
                    d = v3(k)
                except Exception as e:
                    print(f"REPRICE_UNVERIFIED\t{k}\t{e}")
                    ng += 1
                    continue
                if d.get("can_read") is True:
                    print(f"REPRICE_ALERT\t{k}\t全文が無料で読める状態（can_read=True）＝人が直す")
                    ng += 1
                elif str(d.get("price")) == str(target):
                    print(f"REPRICED\t{k}\t{pr}\t{target}\t{nm}")
                    ok += 1
                else:
                    print(f"REPRICE_MISMATCH\t{k}\tAPIの価格={d.get('price')}")
                    ng += 1
            print(f"=== 結果: 変更 {ok} / 失敗 {ng} ===")
            return 0 if ng == 0 else 1
        finally:
            ctx.close()


if __name__ == "__main__":
    sys.exit(main())
