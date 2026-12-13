#!/usr/bin/env python3
"""note の『チップ（旧サポート）』の設定がどこにあり、いまオンかオフかを調べる（読み取りのみ・何も押さない）。

2026-12-13 オーナー「やり方がわからないので、そっちで実行して」。
code（クラウド）は note を見られない（A1）ので、まず Mac の毎朝の便で画面を読んで記録する。
置き場所が分かったら、次の便でオンにする処理を足す。

書き出し: ops/logs/tip_probe.txt（画面の該当部分の文字・API の該当キー）
"""
import json
import re
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
import publish_to_note as P  # noqa: E402

OUT = ROOT / "ops" / "logs" / "tip_probe.txt"
PAGES = [
    "https://note.com/settings/account",
    "https://note.com/settings/creator",
    "https://note.com/settings/tip",
    "https://note.com/settings/support",
    "https://note.com/settings/profile",
    "https://note.com/sitesettings/creator",
    "https://note.com/sitesettings/support",
    "https://note.com/sitesettings/tip",
]
KEY = re.compile(r"チップ|サポート|応援")


def main():
    lines = []
    # 1) 公開記事の API（ログアウト）に、チップ／サポートに関するキーがあるか
    try:
        req = urllib.request.Request("https://note.com/api/v3/notes/na889c3862499",
                                     headers={"User-Agent": "Mozilla/5.0"})
        d = json.load(urllib.request.urlopen(req, timeout=20)).get("data", {})
        def walk(o, path=""):
            if isinstance(o, dict):
                for k, v in o.items():
                    p = f"{path}.{k}"
                    if re.search(r"tip|support|cheer", k, re.I):
                        lines.append(f"API {p} = {json.dumps(v, ensure_ascii=False)[:200]}")
                    walk(v, p)
        walk(d)
    except Exception as e:
        lines.append(f"API 取得失敗: {e}")
    # 2) 設定画面（ログイン状態）
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        ctx = P.load_context(pw)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            for u in PAGES:
                try:
                    r = page.goto(u, wait_until="domcontentloaded", timeout=25000)
                    page.wait_for_timeout(3000)
                    st = r.status if r else "?"
                    txt = page.evaluate("()=>document.body.innerText")
                    hits = [l.strip() for l in txt.splitlines() if KEY.search(l)]
                    toggles = page.evaluate(
                        "()=>[...document.querySelectorAll('input[type=checkbox],[role=switch]')].map(e=>{"
                        "const l=(e.closest('label,li,div')||e).innerText||'';"
                        "return (e.checked===undefined?e.getAttribute('aria-checked'):e.checked)+' | '+l.replace(/\\s+/g,' ').slice(0,80)})")
                    lines.append(f"== {u} status={st} final={page.url}")
                    lines += [f"  text: {h[:120]}" for h in hits[:30]]
                    lines += [f"  toggle: {t}" for t in toggles if KEY.search(t)][:20]
                except Exception as e:
                    lines.append(f"== {u} 失敗: {e}")
            # 3) 自分の記事を開いたとき、チップのボタンが出ているか
            try:
                page.goto(f"https://note.com/{'safe_canna441'}/n/na889c3862499", wait_until="domcontentloaded", timeout=25000)
                page.wait_for_timeout(3000)
                btns = page.evaluate("()=>[...document.querySelectorAll('button,a')].map(b=>(b.innerText||'').trim()).filter(t=>/チップ|サポート|応援/.test(t))")
                lines.append(f"== 記事ページのボタン: {btns[:10]}")
            except Exception as e:
                lines.append(f"== 記事ページ 失敗: {e}")
        finally:
            ctx.close()
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"書き出し: {OUT}")


if __name__ == "__main__":
    main()
