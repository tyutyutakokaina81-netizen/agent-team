#!/usr/bin/env python3
"""set_header_image.py — 公開済み note 記事に見出し画像を後から付ける／今のUIを実測する。

背景（2026-09-18）:
  publish_to_note.py のサムネ用セレクタ候補7つが**全部 Timeout** し、5本が見出し画像なしで公開された。
  原因は note 側のエディタUI変更。code は A1 で note を開けないので、**owner の Mac で実測する**しかない。

このツールがやること:
  --probe  … 何も変更せず、編集画面に実在するボタン/aria-label/input[type=file] を全部出して HTML を保存する
             （＝セレクタを直すための証拠集め。まずこれを回す）
  （既定） … 見出し画像を実際に設定して更新する。ボタン名に頼らない方法から順に試す:
             ①DOM にある input[type=file] へ直接 set_files（ボタン名が変わっても効く）
             ②「画像」「追加」等を含むボタンを片っ端から押してから ①を再試行
             ③expect_file_chooser（旧来の方法）
             どれも駄目なら証拠を保存して次の記事へ（黙って失敗しない）。

使い方（リポジトリのルートから）:
  python3 CDO/outputs/note_publisher/set_header_image.py --probe
  python3 CDO/outputs/note_publisher/set_header_image.py
  python3 CDO/outputs/note_publisher/set_header_image.py --only n242960f609cf
  python3 CDO/outputs/note_publisher/set_header_image.py --no-update   # 画像だけ入れて更新は手でやる

前提: publish_to_note.py --login 済み（~/.note_publisher_profile）。
"""
from __future__ import annotations

import argparse
import datetime
import sys
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sys.exit("Playwright未インストール。CDO/outputs/note_publisher/setup.sh を先に実行してください。")

SCRIPT_DIR = Path(__file__).resolve().parent
REPO = SCRIPT_DIR.parents[2]
PROFILE_DIR = Path.home() / ".note_publisher_profile"
TODO = REPO / "ops" / "header_image_todo.tsv"
DBG = REPO / "ops" / "logs" / "_thumb_debug"
EDIT_URL = "https://editor.note.com/notes/{nid}/edit/"
# ★2026-09-19 時点で**見出し画像の入口の場所が確定していない**。
#   ・/edit/  … aria-label 15個、画像系は「画像を追加」1個（＝本文挿入のツールバー）、input[type=file] 0個
#   ・/publish/… ボタンは キャンセル/更新する/ハッシュタグ/記事タイプ/記事の追加/クーポン/詳細設定/
#                マガジン/メンバーシップ/追加 のみ、input[type=file] 0個
#   どちらにも無い。**「/publish/ にあるはず」は私の推測で、実測で外れた。**
#   --probe でスクリーンショットを保存し、画面を見てから直す。それまで設定は失敗する（公開は止めない）。
PUBLISH_URL = "https://editor.note.com/notes/{nid}/publish/"

# 公開系の安全弁（_note_safety）。cwd がどこでも読めるよう自分の隣を見る
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _note_safety as _safety  # noqa: E402


# 見出し画像が入ったかの判定（上部にある大きめの画像）。ボタン名に依存しない。
_HAS_IMAGE_JS = """() => {
  const imgs = [...document.querySelectorAll('img')];
  return imgs.some(im => {
    const r = im.getBoundingClientRect();
    const src = im.currentSrc || im.src || '';
    return r.width >= 280 && r.height >= 90 && r.top < 800 &&
           /st-note|note\\.com|blob:|data:image/.test(src);
  });
}"""


def load_todo(only: str = "") -> list[tuple[str, Path, bool]]:
    """未処理の行を返す。`only` を渡したらその1本だけ。戻りは (note_id, 画像, 差し替えるか)。

    ★2026-11-18 追加: **行ごとの `REPLACE` 札**。
    `--replace` は CLI の全体フラグなので、1本だけ差し替えたいときに
    **リスト全部が差し替え対象になってしまう**（上書き事故）。
    行の先頭に `REPLACE<TAB>` と書いてあるものだけ差し替える。
    実例＝n94125f32d208（車は第二の部屋）。ライブの画像が
    **ライセンス未記録の Wikimedia 画像**（出典が `"wikimedia"` の文字列だけ）で、
    表示義務を果たせないので、ライセンスの分かる画像に置き換える。

    ★2026-09-29: **--only の ID を打ち間違えても「対象なし（リストが空か全部DONE）」
    と出ていた**。未処理が51本あるのに「やることが無い」に見える＝嘘の報告。
    実際、owner が末尾を1文字落とした ID（na889c386249）で叩いて、何も起きなかった。
    指定が当たらなかったときは**そう言う**ように、全体の件数も一緒に返す。
    """
    if not TODO.exists():
        sys.exit(f"対象リストが無い: {TODO}")
    rows, all_pending = [], []
    for line in TODO.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or s.startswith("DONE"):
            continue
        parts = s.split("\t")
        want_replace = False
        if parts and parts[0].strip() == "REPLACE":
            want_replace = True
            parts = parts[1:]
        if len(parts) < 2:
            continue
        nid, rel = parts[0].strip(), parts[1].strip()
        all_pending.append(nid)
        if only and nid != only:
            continue
        rows.append((nid, REPO / rel, want_replace))
    if only and not rows:
        print(f"✗ 指定した ID `{only}` は未処理リストに無い。**未処理は {len(all_pending)} 本ある**"
              "（＝やることが無いわけではない）。")
        if all_pending:
            _near = [n for n in all_pending if n.startswith(only[:10]) or only.startswith(n[:10])]
            if _near:
                print(f"  似ている ID: {', '.join(_near[:3])}  ← 打ち間違いでは？")
            print(f"  未処理の先頭: {', '.join(all_pending[:3])}")
    return rows


def mark_done(nid: str):
    if not TODO.exists():
        return
    txt = TODO.read_text(encoding="utf-8")
    # ★2026-11-18: `REPLACE<TAB>` 札の付いた行も DONE にできるようにする
    #   （札を残したままだと、次の便でもう一度差し替えにいく）
    txt = txt.replace(f"\nREPLACE\t{nid}\t", f"\nDONE\t{nid}\t")
    TODO.write_text(txt.replace(f"\n{nid}\t", f"\nDONE\t{nid}\t"), encoding="utf-8")


def launch(p, headless: bool):
    if not PROFILE_DIR.exists() or not any(PROFILE_DIR.iterdir()):
        sys.exit("初回ログインがまだ。`python3 CDO/outputs/note_publisher/publish_to_note.py --login` を先に。")
    for kw in ({"channel": "chrome"}, {}):
        try:
            return p.chromium.launch_persistent_context(
                str(PROFILE_DIR), headless=headless,
                viewport={"width": 1280, "height": 900},
                args=["--disable-blink-features=AutomationControlled"], **kw)
        except Exception:
            continue
    raise RuntimeError("ブラウザ起動失敗")


def dump_ui(page, nid: str, tag: str = ""):
    """今のUIに実在する要素を全部出して保存する。これがセレクタ修理の材料になる。"""
    print("   --- 画面上のボタン/ラベル（aria-label と文言） ---")
    try:
        els = page.eval_on_selector_all(
            "button, [role='button'], label, a[role='button']",
            """els => els.slice(0, 80).map(e => ({
                 tag: e.tagName.toLowerCase(),
                 aria: e.getAttribute('aria-label') || '',
                 cls: (e.getAttribute('class') || '').slice(0, 70),
                 txt: (e.innerText || '').trim().slice(0, 30)
               }))""")
        for e in els:
            if e["aria"] or e["txt"]:
                print(f"   [{e['tag']}] aria={e['aria']!r} txt={e['txt']!r} cls={e['cls']!r}")
    except Exception as e:
        print(f"   （ボタン一覧の取得に失敗: {e}）")
    try:
        fi = page.eval_on_selector_all(
            "input[type=file]",
            """els => els.map(e => ({accept: e.getAttribute('accept')||'',
                                     cls: (e.getAttribute('class')||'').slice(0,60),
                                     hidden: e.offsetParent === null}))""")
        print(f"   --- input[type=file] の数: {len(fi)} {fi} ---")
    except Exception as e:
        print(f"   （file input の取得に失敗: {e}）")
    # 2026-09-19: ボタン一覧だけでは見出し画像の入口が見つからなかった（/edit/ も /publish/ も
    # input[type=file] が 0個、画像系ボタンも無し）。**文字ではなく画面を見る**必要がある。
    # PNG を保存すれば code が実際に目で確認できる（Read で画像を開ける）。
    try:
        DBG.mkdir(parents=True, exist_ok=True)
        sfx = f"_{tag}" if tag else ""
        out = DBG / f"edit_{nid}{sfx}.html"
        out.write_text(page.content(), encoding="utf-8")
        print(f"   --- HTMLを保存: {out} ---")
        shot = DBG / f"shot_{nid}{sfx}.png"
        page.screenshot(path=str(shot), full_page=False)
        print(f"   --- スクリーンショットを保存: {shot} ---")
    except Exception as e:
        print(f"   （HTML/画像の保存に失敗: {e}）")
    # 画像に関係しそうな要素を**種類を問わず**洗い出す（button に限定していたのが盲点だった）
    try:
        imgish = page.eval_on_selector_all(
            "*",
            """els => els.map(e => {
                 const a = [...e.attributes].map(x => x.name + '=' + x.value).join(' ');
                 return /image|eyecatch|thumbnail|cover|header|picture|photo|upload/i.test(a)
                        ? (e.tagName.toLowerCase() + ' | ' + a.slice(0, 150)) : null;
               }).filter(Boolean).slice(0, 40)""")
        print(f"   --- 画像に関係しそうな要素 {len(imgish)}件 ---")
        for x in imgish:
            print("   *", x)
    except Exception as e:
        print(f"   （画像関連要素の列挙に失敗: {e}）")


def set_files_on_any_input(page, img: Path) -> str:
    """DOM にある input[type=file] へ直接投入する。**hidden でも Playwright は受け付ける**ので
    ボタンの aria-label が変わっても効く。成功したら方法名、駄目なら空文字。"""
    inputs = page.locator('input[type="file"]')
    n = inputs.count()
    for i in range(n):
        try:
            inputs.nth(i).set_input_files(str(img), timeout=5000)
            page.wait_for_timeout(3500)
            if page.evaluate(_HAS_IMAGE_JS):
                return f"input[type=file] #{i} へ直接投入"
        except Exception as e:
            print(f"      ・file input #{i} 不可: {type(e).__name__}: {str(e)[:90]}")
    return ""


def click_image_buttons(page) -> int:
    """「画像」「追加」等を含むボタンを押して、遅延生成される file input を出させる。"""
    pressed = 0
    try:
        cands = page.eval_on_selector_all(
            "button, [role='button'], label",
            """els => els.map((e, i) => ({i,
                 s: ((e.getAttribute('aria-label')||'') + ' ' + (e.innerText||'')).trim()}))
               .filter(o => /画像|追加|アップロード|eyecatch|イメージ/i.test(o.s))""")
    except Exception:
        cands = []
    all_btns = page.locator("button, [role='button'], label")
    for c in cands[:8]:
        try:
            all_btns.nth(c["i"]).click(timeout=2500)
            pressed += 1
            page.wait_for_timeout(900)
        except Exception:
            continue
    return pressed


def confirm_crop(page):
    """トリミング/位置調整ダイアログの確定。ダイアログ内に限定して『下書き保存』の誤爆を防ぐ。"""
    dlg = '[role="dialog"], [aria-modal="true"], .ReactModal__Content'
    for label in ("保存", "適用", "決定", "完了", "この画像を挿入"):
        try:
            btn = page.locator(f'{dlg} >> button:has-text("{label}")').last
            if btn.is_visible(timeout=600):
                btn.click()
                page.wait_for_timeout(1200)
                return label
        except Exception:
            continue
    return ""


def update_published(page, nid: str) -> str:
    """公開済み記事の変更を保存する。下書きには触らない（_note_safety の fail-closed）。"""
    return _safety.save_published(page, nid, PUBLISH_URL)


def main():
    ap = argparse.ArgumentParser(description="公開済み note 記事に見出し画像を付ける／UIを実測する")
    ap.add_argument("--probe", action="store_true", help="変更せずUIの実測だけ（まずこれ）")
    ap.add_argument("--only", default="", help="note_id を1つだけ処理")
    ap.add_argument("--no-update", action="store_true", help="画像を入れるだけで更新ボタンは押さない")
    # ★2026-09-29 追加: **既にある見出し画像を差し替える**ための明示的な入口。
    #   既定は「画像があれば触らない」（上書き事故を避ける）のままにする。
    #   実際に必要になった例＝富山ブラックの記事。7月の画像（スープが澄んでいて
    #   富山ブラックではないと判定して却下したもの）が付いたままで、
    #   オーナー撮影の実写に差し替えたかったが、入口が無かった。
    #   これは公開中の記事の見た目を変える操作なので、**フラグを付けたときだけ**動かす。
    ap.add_argument("--replace", action="store_true",
                    help="既に見出し画像があっても差し替える（公開中の記事の見た目が変わる）")
    ap.add_argument("--headless", action="store_true", help="画面を出さずに実行")
    args = ap.parse_args()

    targets = load_todo(args.only)
    # 下書きに戻した／削除した記事を弾く（2026-09-24 の誤再公開の再発防止）
    _blocked = [(n, _safety.blocked_reason(n)) for n, *_ in targets if _safety.blocked_reason(n)]
    if _blocked:
        for _n, _why in _blocked:
            print(f"   ⏭ {_n} は触らない: {_why}")
        targets = [t for t in targets if not _safety.blocked_reason(t[0])]
    if not targets:
        # ここに来る理由は2つ＝(1) 本当に空/全部DONE (2) --only が当たらなかった。
        # (2) は load_todo 側で理由を出しているので、ここでは言い切らない。
        if not args.only:
            print("対象なし（ops/header_image_todo.tsv が空か、全部 DONE）。")
        return
    print(f"対象 {len(targets)} 件 / モード={'PROBE(変更しない)' if args.probe else '設定して更新'}")

    results = []
    with sync_playwright() as p:
        ctx = launch(p, args.headless)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        for nid, img, row_replace in targets:
            print(f"\n=== {nid} ===")
            if not img.exists():
                print(f"   ✗ 画像が無い: {img}")
                results.append((nid, "NO_IMAGE"))
                continue
            try:
                page.goto(EDIT_URL.format(nid=nid), wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(4000)
            except Exception as e:
                print(f"   ✗ 編集画面を開けない: {e}")
                results.append((nid, "OPEN_FAIL"))
                continue
            if "login" in page.url:
                print("   ✗ ログイン切れ。publish_to_note.py --login をやり直してください。")
                results.append((nid, "NEEDS_LOGIN"))
                break

            had = page.evaluate(_HAS_IMAGE_JS)
            # ★2026-12-16: 画面の判定（大きな画像が上の方にあるか）だけだと、**98本すべてを『あり』と見て
            #   1本も付けなかった**（12-16 の便・更新 0/98）。記事の公開データの eyecatch で確かめる。
            #   公開データが取れたときはそちらを正とする。
            try:
                import json as _j, urllib.request as _u
                with _u.urlopen(_u.Request(f"https://note.com/api/v3/notes/{nid}",
                                           headers={"User-Agent": "Mozilla/5.0"}), timeout=15) as _r:
                    _ey = (_j.load(_r).get("data") or {}).get("eyecatch")
                if bool(_ey) != bool(had):
                    print(f"   （画面の判定={'あり' if had else 'なし'} ／ 公開データ={'あり' if _ey else 'なし'} → 公開データを使う）")
                had = bool(_ey)
            except Exception as _e:
                print(f"   （公開データで確かめられない: {type(_e).__name__}。画面の判定を使う）")
            print(f"   見出し画像の有無（実行前）: {'あり' if had else 'なし'}")

            if args.probe:
                dump_ui(page, nid, "publish")
                # /edit/ 側も見る。見出し画像がどちらの画面にあるのか、まだ確定していない。
                try:
                    page.goto(EDIT_URL.format(nid=nid), wait_until="domcontentloaded", timeout=30000)
                    page.wait_for_timeout(4000)
                    print("   ===== 同じ記事の /edit/ 画面 =====")
                    dump_ui(page, nid, "edit")
                except Exception as _e:
                    print(f"   （/edit/ を開けない: {_e}）")
                results.append((nid, "PROBED_HAS_IMAGE" if had else "PROBED_NO_IMAGE"))
                continue

            if had and not (args.replace or row_replace):
                print("   → 既に画像があるので触らない（上書き事故を避ける）")
                print("      差し替えたいなら --replace を付けるか、")
                print("      ops/header_image_todo.tsv のその行の先頭に `REPLACE<TAB>` を書く")
                results.append((nid, "SKIP_HAS_IMAGE"))
                continue
            if had:
                print("   ⚠ 既にある見出し画像を **差し替えます**"
                      + ("（行の REPLACE 札）" if row_replace else "（--replace 指定）"))

            # 2026-09-19 確定: 見出し画像ボタンは**タイトル textarea の直前の黒丸アイコン**で、
            # aria-label は中の svg に付いている。実装は publisher と共有する（1か所にまとめる）。
            try:
                from publish_to_note import _set_header_image as _impl
                how = _impl(page, img, nid)
            except Exception as _e:
                print(f"   共通実装の呼び出しに失敗: {type(_e).__name__}: {str(_e)[:90]}")
                how = ""

            if not how:
                print("   ✗ 見出し画像を設定できなかった → 証拠を保存する")
                dump_ui(page, nid, "fail")
                results.append((nid, "SET_FAIL"))
                continue

            crop = confirm_crop(page)
            print(f"   ✅ 画像を設定（{how}）{'／トリミング確定=' + crop if crop else ''}")
            if args.no_update:
                results.append((nid, f"SET_ONLY:{how}"))
                print("   （--no-update のため更新ボタンは押していない。画面で確認して手で更新してください）")
                if sys.stdin.isatty():
                    input("   Enterで次へ ...")
                continue
            st = update_published(page, nid)
            print(f"   {st}")
            if st.startswith("UPDATED"):
                # ★2026-12-16: 『更新した』を画面だけで信じない。公開データに eyecatch が出たかで確かめる。
                _ok = None
                try:
                    import json as _j, urllib.request as _u, time as _tm
                    for _w in (4, 8, 15):
                        _tm.sleep(_w)
                        with _u.urlopen(_u.Request(f"https://note.com/api/v3/notes/{nid}",
                                                   headers={"User-Agent": "Mozilla/5.0"}), timeout=15) as _r:
                            if (_j.load(_r).get("data") or {}).get("eyecatch"):
                                _ok = True
                                break
                    _ok = bool(_ok)
                except Exception:
                    _ok = None
                if _ok is False:
                    st = "UPDATED_BUT_NO_EYECATCH"
                    print("   ✗ 更新は押したが、公開データに見出し画像が出ていない（DONE にしない）")
                else:
                    mark_done(nid)
            results.append((nid, st))
        ctx.close()

    print("\n================ 結果 ================")
    for nid, st in results:
        print(f"  {nid}\t{st}")
    ok = sum(1 for _, s in results if s.startswith("UPDATED"))
    print(f"更新できた: {ok} / {len(results)}  （{datetime.datetime.now():%Y-%m-%d %H:%M}）")
    if any(s in ("SET_FAIL", "OPEN_FAIL") for _, s in results):
        print(f"失敗分の証拠HTML: {DBG}  ← このフォルダごと commit すれば code が直せます")


if __name__ == "__main__":
    main()
