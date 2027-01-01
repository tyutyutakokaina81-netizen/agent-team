#!/usr/bin/env python3
"""見出し画像のクレジット行を、_provenance.json から**機械的に**生成・検証する。

なぜ必要か（2026-09-11）:
Wikimedia Commons の写真には CC BY / CC BY-SA のものがあり、**表示（attribution）が義務**になる。
これまで `_provenance.json` に backend しか残していなかったため可否を判断できず、
出典を記録するようにした直後に **CC BY-SA 3.0 / 4.0 の写真を2枚**採用していたことが判明した。
「あとで気づいて書く」ではなく、記事本文に入っているかを毎回機械で確かめる。

- CC0 / Public domain … クレジット不要（書いても害はない）
- CC BY / CC BY-SA / CC BY-ND 等 … **クレジット必須**

使い方:
  python3 CDO/outputs/note_publisher/thumb_credit.py --line <記事.md>    # 必要なクレジット行を表示
  python3 CDO/outputs/note_publisher/thumb_credit.py --apply <記事.md>   # 本文末尾に無ければ挿入
  python3 CDO/outputs/note_publisher/thumb_credit.py --check <記事.md...># 不足を一覧（0件なら終了0）
"""
from __future__ import annotations  # macOS 既定の Python 3.9 で `str | None` が
# TypeError になるのを防ぐ（2026-09-18: ops/_note_url.py がこれで落ち sell_flow が止まった）
import json
import re
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PROV = ROOT / "CDO/outputs/note_publisher/thumbnails/_provenance.json"
CREDIT_MARK = "（見出し画像："
# 表示義務のないライセンス（これ以外はクレジットを要求する）
# ★2026-09-29 追加: `owner own work` ＝**オーナーが自分で撮った写真**。
#   A3 は「サムネはオーナー/cloudが取得」なので owner 提供は想定内だが、
#   実際に来たのは初めてで（_provenance に0件だった）、R16 が
#   **自分の写真にクレジットを要求する**状態になっていた。自分の写真に表示義務はない。
# ★2027-01-01 追加: `owner supplied` ＝**オーナーが指定して渡した画像**（自分で撮ったものとは限らない。
#   例＝ミラクルピローの記事に、オーナーが商品の写真を「サムネはこれ」と渡した）。
#   コモンズの画像ではないので、コモンズ式のクレジット行は入れない。使うかどうかはオーナーの判断。
NO_ATTRIB = ("cc0", "public domain", "pd-", "no restrictions", "owner own work", "owner supplied")
# CC BY 系はライセンス本文へのリンクが要求される。よく出るものだけ持つ（未知なら名前のみ表示）。
LICENSE_URLS = {
    "CC BY-SA 4.0": "https://creativecommons.org/licenses/by-sa/4.0/",
    "CC BY-SA 3.0": "https://creativecommons.org/licenses/by-sa/3.0/",
    "CC BY-SA 2.5": "https://creativecommons.org/licenses/by-sa/2.5/",
    "CC BY-SA 2.0": "https://creativecommons.org/licenses/by-sa/2.0/",
    "CC BY 4.0": "https://creativecommons.org/licenses/by/4.0/",
    "CC BY 3.0": "https://creativecommons.org/licenses/by/3.0/",
    "CC BY 2.0": "https://creativecommons.org/licenses/by/2.0/",
}


def load_prov() -> dict:
    try:
        return json.loads(PROV.read_text(encoding="utf-8"))
    except Exception:
        return {}


def needs_credit(license_name: str | None) -> bool:
    if not license_name:
        return False          # 素性不明は判定しない（誤ったクレジットを書かない）
    low = license_name.lower()
    return not any(k in low for k in NO_ATTRIB)


# ★2026-10-07: **英文の最後がパーセント符号の壁になっていた。**
#   Commons の出典URLは日本語ファイル名が符号化されていて、
#   `…File:%E5%A4%A7%E9%89%84%E7%A0%B2%E5%A4%A7%E8%B1%86%E3%81%AE%E7%A8%B2%E6%9E%B6%E6%8E%9B%E3%81%91.jpg`
#   のように出る。英語で読んでいる人には**文字化けか不具合に見える**。
#   戻しても Wikimedia 側は同じページを開くので、読める形にする。
def _readable_url(u: str) -> str:
    try:
        from urllib.parse import unquote
        d = unquote(u)
        # 戻して壊れる（制御文字が混じる）ようなら元のまま使う＝リンクを壊さない
        return d if d.isprintable() else u
    except Exception:
        return u


def credit_line(stem: str, prov: dict) -> str | None:
    """クレジットが要るなら1行を返す。要らない／情報が無いなら None。"""
    v = prov.get(stem)
    if not isinstance(v, dict) or not needs_credit(v.get("license")):
        return None
    fname = re.sub(r"^File:", "", v.get("file", "")).replace("_", " ")
    author = v.get("author") or "不明"
    page = _readable_url(v.get("descpage") or "https://commons.wikimedia.org/")
    lic = v["license"]
    # CC BY / CC BY-SA は「ライセンスへのリンク」を求めるので URL を添える（CQO指摘・提案10）。
    url = LICENSE_URLS.get(lic.strip())
    lic_txt = f"{lic}（{url}）" if url else lic
    return f"（見出し画像：{fname} ／ 撮影 {author} ／ {lic_txt} ／ 出典 {page}）"


def has_credit(text: str) -> bool:
    return CREDIT_MARK in text


def body_block(text: str):
    """`## 本文` 直下のコードブロックの (開始, 終了) 位置を返す。"""
    m = re.search(r"##\s*本文.*?\n```\n(.+?)\n```", text, re.S)
    return (m.start(1), m.end(1)) if m else None


def apply_credit(path: Path) -> str:
    prov = load_prov()
    text = path.read_text(encoding="utf-8")
    line = credit_line(path.stem, prov)
    if line is None:
        return "クレジット不要（CC0/PD、または素性の記録なし）"
    if has_credit(text):
        return "既にクレジット行あり"
    span = body_block(text)
    if not span:
        return "本文ブロックが見つからない"
    s, e = span
    body = text[s:e]
    # ★2026-10-07: これまで**本文ブロックの末尾**＝英語要約の後ろに入れていた。
    #   その結果、英語で読んでいる人は**日本語のクレジットで記事が終わる**。
    #   日本語パートの最後（英語要約の直前）に移す。英語要約が無ければ従来どおり末尾。
    sep = "――――――――――\n【English】"
    if sep in body:
        nb = body.replace(sep, line + "\n\n" + sep, 1)
        new = text[:s] + nb + text[e:]
    else:
        new = text[:e] + "\n\n" + line + text[e:]
    path.write_text(new, encoding="utf-8")
    # ★2026-11-05: **クレジットを足すと、記事情報の字数メタが必ず1字ずれる。**
    #   `body_len` はクレジット行を数えない作りだが、挿入のときに入る改行の分だけ本文が増える。
    #   実測で、直近6本が**全部きっちり +1**だった。
    #   1字のずれでも R14 が毎回鳴り、**鳴っていることが当たり前になると本物の異常を見落とす**。
    #   → **ここで同期まで済ませる**。人が別のコマンドを覚えなくてよくなる。
    try:
        import importlib.util as _ilu
        _bs = os.path.join(os.path.dirname(os.path.abspath(__file__)), "body_stats.py")
        _sp = _ilu.spec_from_file_location("_bs_for_credit", _bs)
        _m = _ilu.module_from_spec(_sp)
        _sp.loader.exec_module(_m)
        _m.sync(path)
    except Exception:
        pass   # 同期できなくてもクレジットの挿入自体は済んでいる。R14 が拾う
    return f"挿入: {line}"


def main() -> int:
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return 2
    mode, files = args[0], args[1:]
    prov = load_prov()
    missing = 0
    for f in files:
        p = Path(f)
        if mode == "--apply":
            print(f"  {p.name}: {apply_credit(p)}")
        else:
            line = credit_line(p.stem, prov)
            text = p.read_text(encoding="utf-8")
            if line is None:
                print(f"  -   {p.name}: クレジット不要")
            elif has_credit(text):
                print(f"  OK  {p.name}: クレジットあり")
            else:
                missing += 1
                print(f"  NG  {p.name}: **クレジットが必要なのに無い** → {line}")
    if mode == "--check":
        print(f"=== 結果: クレジット不足 {missing} 件 ===")
        return 1 if missing else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
