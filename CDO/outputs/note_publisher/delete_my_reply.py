#!/usr/bin/env python3
"""自分（safe_canna441）が付けた返信コメントを、id を指定して1件ずつ消す。

2026-12-20 作成。もやしの記事（n50cf6078d560）で、刻空さん宛ての返信が
fit_sage5978 さんのコメントの下に2回取り違えて付いた（ncc0a8ab0ac9a0・ncb8808182691c）。
オーナーの了承（2026-12-20「はい」）を得て、この2件だけを消すために作った。

安全のための決まり（どれか1つでも満たさなければ、その1件は消さない）:
  ① API で、その id が指定の親コメントの返信として存在する
  ② その返信の書き手が safe_canna441（自分）である
  ③ 本文が --expect で渡した文字列で始まる
  ④ 画面で id="note-comment-<id>" の箱が1つだけ見つかり、その箱の書き手リンクが自分
  ⑤ 箱に直接属するメニューボタンが1個だけ／メニューに「削除」が1つだけ／確認ボタンが1つだけ
消したあとは API で、その id が親コメントの返信一覧から消えたことを確かめる。

使い方:
  python3 delete_my_reply.py --note n50cf6078d560 --parent nca5f355929367 \
      --ids ncc0a8ab0ac9a0,ncb8808182691c --expect いつも読んでくださって        # 確かめるだけ
  （同じ引数に --go を足すと消す）
"""
import argparse
import json
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DUMP = ROOT / "ops/comments/_debug"
ME = "safe_canna441"


def _txt(n):
    if isinstance(n, dict):
        return (n.get("value") or "") + "".join(_txt(c) for c in n.get("children", []))
    if isinstance(n, list):
        return "".join(_txt(c) for c in n)
    return ""


def replies_of(note, parent):
    """親コメントに付いた返信の一覧 {id: (書き手, 本文)}。取れなければ None。"""
    url = f"https://note.com/api/v3/notes/{note}/note_comments?parent_key={parent}&per_page=50&page=1"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        d = json.load(urllib.request.urlopen(req, timeout=20))
    except Exception as e:
        print(f"  ✗ API が読めない: {type(e).__name__} {e}")
        return None
    out = {}
    for c in d.get("data") or []:
        out[c.get("key")] = ((c.get("user") or {}).get("urlname"), _txt(c.get("comment")))
    return out


def dump(page, name):
    try:
        DUMP.mkdir(parents=True, exist_ok=True)
        (DUMP / f"delete_{name}.html").write_text(page.content(), encoding="utf-8")
        page.screenshot(path=str(DUMP / f"delete_{name}.png"), full_page=False)
        print(f"  DUMP: ops/comments/_debug/delete_{name}.html / .png")
    except Exception:
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--note", required=True)
    ap.add_argument("--parent", required=True)
    ap.add_argument("--ids", required=True)
    ap.add_argument("--expect", required=True, help="消す返信の本文の書き出し")
    ap.add_argument("--go", action="store_true")
    a = ap.parse_args()
    ids = [x.strip() for x in a.ids.split(",") if x.strip()]

    rep = replies_of(a.note, a.parent)
    if rep is None:
        return 1
    print(f"親コメント {a.parent} の返信: {len(rep)}件")
    for k, (u, t) in rep.items():
        print(f"  {k}  {u}  {t[:40]}")
    ok_ids = []
    for i in ids:
        if i not in rep:
            print(f"  ・{i}: 返信一覧に無い（もう消えている）。何もしない")
            continue
        u, t = rep[i]
        if u != ME:
            print(f"  ✗ {i}: 書き手が自分ではない（{u}）。消さない")
            continue
        if not t.startswith(a.expect):
            print(f"  ✗ {i}: 本文が想定と違う（{t[:30]}）。消さない")
            continue
        ok_ids.append(i)
    if not ok_ids:
        print("消すものは無い")
        return 0
    print(f"消す対象: {', '.join(ok_ids)}")
    if not a.go:
        print("DRY: --go を付けると消す")
        return 0

    from playwright.sync_api import sync_playwright
    sys.path.insert(0, str(HERE))
    import publish_to_note as P

    done = 0
    url = f"https://note.com/{ME}/n/{a.note}"
    with sync_playwright() as pw:
        ctx = P.load_context(pw)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        for i in ok_ids:
            print(f"--- {i}")
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(4000)
                page.mouse.wheel(0, 20000)
                page.wait_for_timeout(2500)
                # 畳まれている返信を開く（親コメントの箱の中の「返信N件を開く」）
                parent_box = page.locator(f"[id='note-comment-{a.parent}']")
                if parent_box.count() == 1:
                    opener = parent_box.first.locator("button[aria-label^='返信'][aria-label$='開く']")
                    if opener.count():
                        opener.first.click()
                        page.wait_for_timeout(2500)
                box = page.locator(f"[id='note-comment-{i}']")
                if box.count() != 1:
                    dump(page, f"{i}_nobox")
                    print(f"  ✗ 画面で箱が {box.count()}個（1個のときだけ進む）。飛ばす")
                    continue
                b = box.first
                b.scroll_into_view_if_needed()
                # 書き手が自分か（箱に直接属するリンク）
                own_link = b.locator(
                    f"xpath=.//a[contains(@href,'/{ME}')]"
                    f"[ancestor::*[starts-with(@id,'note-comment-')][1][@id='note-comment-{i}']]")
                if own_link.count() == 0:
                    dump(page, f"{i}_notmine")
                    print("  ✗ 画面上で自分の書き込みと確かめられない。飛ばす")
                    continue
                menu = b.locator(
                    "xpath=.//button[@aria-haspopup='true']"
                    f"[ancestor::*[starts-with(@id,'note-comment-')][1][@id='note-comment-{i}']]")
                if menu.count() != 1:
                    dump(page, f"{i}_menu")
                    print(f"  ✗ メニューボタンが {menu.count()}個。飛ばす")
                    continue
                menu.first.click()
                page.wait_for_timeout(1200)
                items = page.locator("[role='menuitem'], [role='menu'] button, [role='menu'] a")
                labels = []
                for k in range(items.count()):
                    try:
                        if items.nth(k).is_visible():
                            labels.append((k, items.nth(k).inner_text().strip()))
                    except Exception:
                        pass
                print(f"  メニュー: {[l for _, l in labels]}")
                dels = [k for k, l in labels if "削除" in l]
                if len(dels) != 1:
                    dump(page, f"{i}_menuitems")
                    print("  ✗ メニューに『削除』が1つだけ、になっていない。飛ばす")
                    page.keyboard.press("Escape")
                    continue
                items.nth(dels[0]).click()
                page.wait_for_timeout(1500)
                confirm = page.locator("[role='dialog'] button, [role='alertdialog'] button").filter(has_text="削除")
                if confirm.count() != 1:
                    dump(page, f"{i}_confirm")
                    print(f"  ✗ 確認の『削除』ボタンが {confirm.count()}個。押さずに閉じる")
                    page.keyboard.press("Escape")
                    continue
                confirm.first.click()
                page.wait_for_timeout(4000)
                after = replies_of(a.note, a.parent)
                if after is not None and i not in after:
                    done += 1
                    print(f"  ✅ 消した（API の返信一覧から {i} が消えたのを確認・残り {len(after)}件）")
                else:
                    dump(page, f"{i}_after")
                    print("  ⚠️ 押したが API ではまだ残っている。人が見ること")
            except Exception as e:
                dump(page, f"{i}_error")
                print(f"  ✗ 失敗: {type(e).__name__} {e}")
        ctx.close()
    print(f"\n== 消した {done} / {len(ok_ids)} ==")
    return 0


if __name__ == "__main__":
    sys.exit(main())
