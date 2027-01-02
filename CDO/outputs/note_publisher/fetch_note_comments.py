#!/usr/bin/env python3
"""note の公開記事からコメントを収集し ops/comments/pending.tsv に追記する（Stage1）。

★これは cowork / owner の Mac で動かす。code は note を閲覧できない(A1)。
★認証は publish_to_note.py と**同じ永続プロファイル** (~/.note_publisher_profile) を使う。
  ＝毎日の自動公開が動いている時点でログインは生きているので、新たな認証設定は要らない。

## なぜ code 側でこれを書くか
コメント返信要件(R6)は 2026-09-01 から**実績ゼロ**のまま滞留していた。滞留の理由は
「cowork が取得スクリプトを持っていない」ことであり、それは code が書けば解消する。
待つのではなく、code が制御できる側（スクリプトと日次への組み込み）を直す。

## 使い方
  python3 CDO/outputs/note_publisher/fetch_note_comments.py --limit 20          # 新しい記事から20本を巡回
  python3 CDO/outputs/note_publisher/fetch_note_comments.py --backlog           # backlog_targets.tsv の未スイープを対象
  python3 CDO/outputs/note_publisher/fetch_note_comments.py --url <記事URL>     # 1本だけ
  python3 CDO/outputs/note_publisher/fetch_note_comments.py --limit 3 --debug   # 取れない時にHTMLを保存

## 出力
  ops/comments/pending.tsv   : comment_id  article  author  lang  text  fetched_at
  ops/comments/_sweep.tsv    : url  swept_at  comments_found   （巡回済みの記録＝二重巡回を避ける）
  ops/comments/_debug/*.html : --debug 時のみ。**セレクタが1件も当たらなかったページ**を保存する。

## セレクタが当たらなかった場合
code は note の DOM を見られないため、セレクタは複数候補を順に試す方式にしてある。
すべて外れたら「0件」ではなく **NO-SELECTOR** としてログに出し、--debug で保存したHTMLを
リポジトリに置いて報告してほしい。次のセッションで code が実データからセレクタを直す。
（「0件でした」と「取れませんでした」を混同しないための作り。過去に『成功表示≠成果物あり』で
  何度も失敗しているため、ここは必ず区別する。）
"""
import argparse
import csv
import datetime
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
COMMENT_DIR = ROOT / "ops" / "comments"
PENDING = COMMENT_DIR / "pending.tsv"
SWEEP = COMMENT_DIR / "_sweep.tsv"
DEBUG_DIR = COMMENT_DIR / "_debug"
REGISTRY = ROOT / "CDO/outputs/note_publisher/published_registry.json"
PROFILE_DIR = Path.home() / ".note_publisher_profile"

# note の DOM は変わりうるので候補を順に試す。1つでも当たればそれを使う。
COMMENT_BLOCK_SELECTORS = [
    "[data-name='comment']",
    "div[class*='o-noteComment']",
    "div[class*='comment-list'] li",
    "section[class*='comment'] li",
    "article [class*='Comment'][class*='item']",
    "[class*='commentItem']",
]
AUTHOR_SELECTORS = ["[class*='userName']", "[class*='UserName']", "a[href^='/'][class*='name']", "a[href^='/']"]
BODY_SELECTORS = ["[class*='commentBody']", "[class*='CommentBody']", "[class*='body']", "p"]


def log(msg):
    print(msg, flush=True)


def detect_lang(text: str) -> str:
    """日本語文字を含めば ja、含まなければ en 扱い（それ以外は other）。"""
    if re.search(r"[぀-ヿ一-鿿]", text):
        return "ja"
    if re.search(r"[A-Za-z]", text):
        return "en"
    return "other"


def load_seen_comment_ids() -> set:
    ids = set()
    for f in (PENDING, COMMENT_DIR / "replies.tsv"):
        if not f.exists():
            continue
        with f.open(encoding="utf-8") as fh:
            for row in csv.reader(fh, delimiter="\t"):
                if row and not row[0].startswith("#") and row[0] != "comment_id":
                    ids.add(row[0])
    return ids


def load_swept_urls() -> set:
    return set(load_swept_at().keys())


def load_swept_at() -> dict:
    """url -> 最後に巡回した日時(文字列)。同じ url が何度も並ぶので**最後の行**を採る。"""
    if not SWEEP.exists():
        return {}
    out = {}
    with SWEEP.open(encoding="utf-8") as fh:
        for row in csv.reader(fh, delimiter="\t"):
            if len(row) >= 2 and row[0].startswith("https://"):
                out[row[0]] = row[1]
    return out


def _days_since(ts: str) -> float:
    """巡回日時から何日経ったか。読めなければ大きい値＝『ずっと見ていない』扱いにする
    （読めないことを『最近見た』に倒すと、見落としが静かに続く）。"""
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M"):
        try:
            return (datetime.datetime.now() - datetime.datetime.strptime(ts[:19], fmt)).total_seconds() / 86400
        except Exception:
            continue
    return 9999.0


def targets_from_registry(limit: int, include_swept: bool, restale_days: float = 0.0):
    """巡回する記事を選ぶ。

    ★2026-10-06 に直したところ:
      これまでは **一度巡回した記事を二度と見に行かなかった**（`url in swept` で捨てていた）。
      2026-10-04 に全253本の巡回が終わったので、**それ以降に来たコメントは構造的に見えない**。
      実際この日、オーナーには見えているコメントを「新規0件」と報告していた。
      `--rescan` は最初から在ったが、日次では一度も使われていなかった＝
      **道具はあったのに繋がっていない**（マガジン196本・英語141本・フォロー導線と同じ型）。
      `restale_days` を渡すと、**その日数より前に見たきりの記事を見直す**。
      並べ方は「一度も見ていない」→「最後に見たのが古い順」。
    """
    try:
        entries = json.loads(REGISTRY.read_text(encoding="utf-8"))
    except Exception as e:
        sys.exit(f"✗ published_registry.json を読めない: {e}")
    swept_at = {} if include_swept else load_swept_at()
    fresh, stale = [], []
    for e in entries:
        url = (e.get("url") or "").strip()
        if not url.startswith("https://note.com/"):
            continue
        if url not in swept_at:
            fresh.append((url, e.get("title", "")))
            continue
        if restale_days > 0:
            age = _days_since(swept_at[url])
            if age >= restale_days:
                stale.append((age, url, e.get("title", "")))
    fresh.reverse()                      # 新しい記事から（registry は古い順に積まれている）
    stale.sort(key=lambda x: -x[0])      # 最後に見たのが古い順
    out = fresh + [(u, t) for _a, u, t in stale]
    return out[:limit] if limit > 0 else out


_STATE_JS = """() => {
  try {
    const s = window.__NUXT__ && window.__NUXT__.state;
    const nd = s && s.noteDetail && s.noteDetail.data;
    if (!nd) return null;
    return {status: nd.status || null,
            commentCount: (typeof nd.commentCount === 'number') ? nd.commentCount : null};
  } catch (e) { return null; }
}"""


# ★2026-10-06: **この経路が丸ごと死んでいた。**
#   note は Nuxt から **Next.js** に移っていて、`window.__NUXT__` は**1件も無い**
#   （保存HTMLで確認: __NUXT__=0 / self.__next_f=1）。つまり上の _STATE_JS は常に null を返し、
#   「確実に読める」はずの経路が使われないまま、推測で書いた DOM セレクタだけに頼っていた。
#   その結果が **セレクタ外れ12件**（2026-10-07 の朝の便）。
#   Next.js の埋め込みデータには `\"commentCount\":N` と `\"status\":\"published\"` が入っている。
#   ただし**おすすめ記事の分も一緒に入っている**ので、数だけ拾うと他人の記事の数を読む。
#   直前に現れる `\"key\":\"nXXXXXXXXXXXX\"` で**その記事自身のものだけ**を取る。
#   保存済みHTML 9件で検証済み（公開2件は自記事のcommentCountを正しく0と読み、下書きは0件）。
_OWN_KEY_RE = r'\\"key\\":\\"(n[0-9a-f]{12})\\"'


def read_state_from_payload(html: str, note_key: str):
    """Next.js の埋め込みデータから、**その記事自身の** (status, commentCount) を取る。

    取れなければ (None, None)。**推測しない**＝分からないときは分からないと言う。
    """
    if not html:
        return None, None
    # ★2026-10-22 修正: **ここで本文の言葉を先に見ていたのが誤り。**
    #   「公開前の下書き」は画面の案内にも出るが、**記事本文にも出うる**。
    #   実害＝`na0c047034e1c`（公開の仕組みそのものを書いた記事）が
    #   **公開済みなのに「下書き」と判定され**、朝便の報告に「未公開」として並んだ。
    #   HTML には `\"status\":\"published\"` が入っていたので、**埋め込みを先に見れば防げた**。
    #   → 埋め込みから**その記事自身の** status を取れたらそれを信じる。
    #     取れなかったときだけ、画面の言葉で拾う（下書きは埋め込み自体が無い＝保存HTML 5件で確認）。
    def _draft_by_words():
        return "公開前の下書き" in html or "これは下書き" in html

    if not note_key:
        return ("draft", 0) if _draft_by_words() else (None, None)
    status = count = None
    for m in re.finditer(r'\\"commentCount\\":(\d+)', html):
        back = html[max(0, m.start() - 4000):m.start()]
        keys = re.findall(_OWN_KEY_RE, back)
        if keys and keys[-1] == note_key:
            count = int(m.group(1))
            st = re.search(r'\\"status\\":\\"([a-z]+)\\"', back[-4000:])
            if st:
                status = st.group(1)
            break
    if status is None and count is None and _draft_by_words():
        # 埋め込みから自記事の情報が取れなかった＝下書きで埋め込みが無い形。
        return "draft", 0
    return status, count


# ★2026-10-10: **API は 200 を返すのに、中身が空だった。**
#   保存済みの応答 7本すべてが `{"data": [], "total_count": 0, ...}`。
#   形は note の正規の封筒なので**エンドポイントは当たっている**。それなのに 0 件で、
#   記事ページのほうは `commentCount: 2` と言っている。つまり**引数が違う**可能性が高い。
#   ページの埋め込みデータには `\"noteId\":184241722,\"noteKey\":\"n3042c8477cab\"` と、
#   **数値の id が併記されている**。note の古い API は数値 id を取るので、そちらを試す。
#   ※ code は note に繋げない(A1)ので**どちらが正しいかはここでは確かめられない**。
#     だから「候補を足して、応答を全部保存して、次の便で判る」形にする。
_NOTE_ID_RE = r'\\"noteId\\":(\d+),\\"noteKey\\":\\"(n[0-9a-f]{12})\\"'


def read_note_id_from_payload(html: str, note_key: str):
    """その記事自身の**数値 noteId** を取る。取れなければ None。
    保存HTML 74本で検証済み＝コメントがある 8本すべてで取れた（残りは下書き等で埋め込み自体が無い）。
    """
    if not html or not note_key:
        return None
    for nid, k in re.findall(_NOTE_ID_RE, html):
        if k == note_key:
            return nid
    return None


def read_note_id(page, note_key: str = ""):
    try:
        return read_note_id_from_payload(page.content(), note_key)
    except Exception:
        return None


def read_note_state(page, note_key: str = ""):
    """埋め込み状態から (status, commentCount) を取る。取れなければ (None, None)。

    まず旧 Nuxt、次に現行の Next.js ペイロードを見る（note 側がまた変わっても片方は残る）。
    """
    try:
        st = page.evaluate(_STATE_JS)
    except Exception:
        st = None
    if st and (st.get("status") or st.get("commentCount") is not None):
        return st.get("status"), st.get("commentCount")
    try:
        html = page.content()
    except Exception:
        return None, None
    return read_state_from_payload(html, note_key)


# ★2026-10-08: **コメント本文はページに入っていない。**
#   保存した実ページで数えると `commentCount` は 2/1/1 と実在するのに、
#   本文の文字列はどこにも無い＝コメントは**別の通信であとから読み込まれている**。
#   DOM のセレクタを当て続けるより、**note 自身が使っている API をそのまま呼ぶ**ほうが確実で、
#   note の画面が変わっても壊れにくい。ログイン済みのブラウザから呼ぶので認証も通る。
#   どの形か確かめられない（A1）ので、**候補を順に試し、応答をそのまま保存する**。
#   保存さえされれば、次の実行で正しい形に直せる。
_API_PATHS = [
    # ★2026-10-21 実測（cowork）: **本文が返るのはこれだけ**。`/comments` 系は 200 だが常に空。
    #   応答の `comment` は文字列ではなく rich-text の木（type/children/value）。
    "https://note.com/api/v3/notes/{key}/note_comments",
    "https://note.com/api/v3/notes/{key}/comments",
    "https://note.com/api/v1/note/{key}/comments",
    "https://note.com/api/v3/notes/{key}/comments?page=1",
    "https://note.com/api/v2/notes/{key}/comments",
    # ★2026-10-10 追加: **数値 noteId を使う形**。上の4つは 200 を返すが中身が常に空だった
    #   （保存応答7本すべて total_count=0。記事ページは commentCount=2 と言っている）。
    #   ページの埋め込みに数値 id が併記されているので、そちらでも引けるようにする。
    "https://note.com/api/v1/note/{id}/comments",
    "https://note.com/api/v3/notes/{id}/comments",
    "https://note.com/api/v2/notes/{id}/comments",
]


def _rich_text(node) -> str:
    """note_comments の rich-text 木から本文を平文にする。"""
    if isinstance(node, dict):
        if node.get("type") == "text":
            return node.get("value") or ""
        return "".join(_rich_text(c) for c in node.get("children") or [])
    return ""


def _walk_comments(obj, out, replied=None):
    """応答の形が分からないので、**本文らしき文字列を持つ辞書**を再帰で拾う。
    キー名は決め打ちしない（note 側が変えても拾えるように）。

    ★2026-11-06: `replied` に list を渡すと、**返信済みで拾わなかったコメント**をそこに溜める。
      これを数えないと、呼び出し側は「拾えた件数0」しか見えないので、
      「返信済みで拾う必要が無かった」と「本文が読めなかった」の区別がつかない。
      実際この取り違えで **1便18件の誤報が毎日出ていた**（2026-10-06 からずっと）。"""
    if isinstance(obj, dict):
        body = None
        for k in ("body", "text", "comment", "message"):
            v = obj.get(k)
            if isinstance(v, dict) and v.get("type") == "root":
                v = _rich_text(v)          # note_comments の形（2026-10-21）
            if isinstance(v, str) and v.strip():
                body = v.strip()
                break
        if body and obj.get("is_creator_replied") is True:
            if replied is not None:        # ★数えてから返す（上のコメント参照）
                replied.append({"text": body, "id": str(obj.get("key") or obj.get("id") or "")})
            return out                     # 返信済み＝拾わない（二重返信を防ぐ）
        if body:
            who = ""
            for k in ("user", "author", "creator"):
                u = obj.get(k)
                if isinstance(u, dict):
                    who = (u.get("nickname") or u.get("name") or "").strip()
                    h = (u.get("urlname") or u.get("key") or "").strip()
                    if h:
                        who = f"{who}(@{h})" if who else f"@{h}"
                    break
            if not who:
                who = (obj.get("nickname") or obj.get("name") or "").strip()
            out.append({"author": who, "text": body,
                        "id": str(obj.get("id") or obj.get("key") or "")})
        for v in obj.values():
            _walk_comments(v, out, replied)
    elif isinstance(obj, list):
        for v in obj:
            _walk_comments(v, out, replied)
    return out


def fetch_comments_via_api(page, note_key: str, debug: bool = False, note_id: str = ""):
    """note の API からコメントを取る。取れなければ [] と、保存した応答のパスを返す。

    ★2026-10-10 変更点（なぜ）:
      これまでは **最初に 200 を返した応答だけ**を保存し、あとは黙って次を試していた。
      そのため「7本とも total_count=0」とは分かっても、**残りの候補が何を返したのかが
      一切残らず**、次に何を直せばいいのか決められなかった。
      いまは **候補ごとに応答を保存し、一覧を `_api_summary.tsv` に1行ずつ書く**。
      次の便のログを見れば、どの URL が何件返したかが確定する（A1 で今は確かめられないため）。
    """
    if not note_key:
        return [], None
    saved = None
    summary = []
    for tpl in _API_PATHS:
        if "{id}" in tpl and not note_id:
            continue                      # 数値 id が取れていない記事では試さない
        url = tpl.format(key=note_key, id=note_id or note_key)
        try:
            r = page.request.get(url, timeout=20000)
        except Exception as e:
            summary.append((url, f"err:{type(e).__name__}", "", ""))
            continue
        if r.status != 200:
            summary.append((url, str(r.status), "", ""))
            continue
        try:
            data = r.json()
        except Exception:
            summary.append((url, "200", "not-json", ""))
            continue
        _tc = data.get("total_count") if isinstance(data, dict) else ""
        # ★2026-11-06: ここは `len(data["data"])` を書いていたが、v1 の data は
        #   {"comments": [...], "rest_comment_count": n} という **辞書**なので、
        #   件数ではなく **キーの数2** を記録していた。「v1 は2件返す」という誤読の出どころ。
        #   リストのときだけ件数として数え、辞書なら中の配列を探す。
        _d = data.get("data") if isinstance(data, dict) else None
        if isinstance(_d, list):
            _dl = len(_d)
        elif isinstance(_d, dict):
            _dl = sum(len(v) for v in _d.values() if isinstance(v, list))
        else:
            _dl = ""
        summary.append((url, "200", str(_tc), str(_dl)))
        if debug:
            try:
                DEBUG_DIR.mkdir(parents=True, exist_ok=True)
                _tag = re.sub(r"[^A-Za-z0-9]+", "_", url.split("note.com/")[-1])[:60]
                _f = DEBUG_DIR / f"api_{note_key}__{_tag}.json"
                _f.write_text(json.dumps(data, ensure_ascii=False, indent=1)[:200000],
                              encoding="utf-8")
                if saved is None:
                    saved = _f
            except Exception:
                pass
        _replied = []
        got = _walk_comments(data, [], _replied)
        # 記事本文そのもの（長すぎるもの）は除く＝コメントだけ残す
        got = [g for g in got if 1 <= len(g["text"]) <= 2000]
        # ★2027-01-02: 返信済みの root の**下に付いた返信**を拾う。
        #   この API は root と「こちらの最新の返信（latest_creator_reply）」しか返さない。
        #   相手がこちらの返信にさらに返信すると、root の reply_count だけが増え、本文はどこにも無い
        #   （実例＝iPhone Duo の記事：コメント数 2→3・reply_count=2 なのに『返信待ちなし』で DONE）。
        #   返信の一覧を返す URL は A1 で確かめられないので、候補を順に試し、応答はすべて保存する。
        #   どれも取れなければ『未確認の返信』として ops/comments/unseen_replies.tsv に残す（夜に人が見る）。
        got += _nested_replies(page, data, note_key, summary, debug)
        if got:
            log(f"    API命中: {url} （{len(got)}件）")
            _write_api_summary(note_key, note_id, summary)
            return got, saved, 0
        # ★2026-11-06: 返信待ちが0件でも、**返信済みのコメントが取れている**なら
        #   「本文が読めなかった」ではない。root が全部返信済みなら、ここで確定させる
        #   （total_count は root の数。_cc は返信を含むので突き合わせには使わない）。
        if _replied and isinstance(_tc, int) and _tc > 0 and len(_replied) >= _tc:
            log(f"    API命中: {url} （root {_tc}件はすべて返信済み＝返信待ちなし）")
            _write_api_summary(note_key, note_id, summary)
            return [], saved, len(_replied)
    _write_api_summary(note_key, note_id, summary)
    return [], saved, 0


_REPLY_PATHS = [
    "https://note.com/api/v3/note_comments/{ck}/replies",
    "https://note.com/api/v3/notes/{key}/note_comments/{ck}/replies",
    "https://note.com/api/v3/note_comments/{ck}/children",
    "https://note.com/api/v3/notes/{key}/note_comments?parent_key={ck}",
]
_SELF = "safe_canna441"


def _nested_replies(page, data, note_key, summary, debug):
    """返信済みの root で reply_count がこちらの返信数より多いものについて、下の返信を取りに行く。"""
    out = []
    roots = data.get("data") if isinstance(data, dict) else None
    if not isinstance(roots, list):
        return out
    for r in roots:
        if not isinstance(r, dict) or not r.get("is_creator_replied"):
            continue
        rc = r.get("reply_count") or 0
        lcr = r.get("latest_creator_reply") or {}
        if rc <= 1:
            continue                       # 返信はこちらの1件だけ＝取りに行かない
        ck = str(r.get("key") or "")
        since = str(lcr.get("created_at") or "")
        found = False
        for tpl in _REPLY_PATHS:
            url = tpl.format(ck=ck, key=note_key)
            try:
                resp = page.request.get(url, timeout=20000)
            except Exception as e:
                summary.append((url, f"err:{type(e).__name__}", "", ""))
                continue
            summary.append((url, str(resp.status), "", ""))
            if resp.status != 200:
                continue
            try:
                d2 = resp.json()
            except Exception:
                continue
            if debug:
                try:
                    _t = re.sub(r"[^A-Za-z0-9]+", "_", url.split("note.com/")[-1])[:60]
                    (DEBUG_DIR / f"api_{note_key}__reply_{_t}.json").write_text(
                        json.dumps(d2, ensure_ascii=False, indent=1)[:200000], encoding="utf-8")
                except Exception:
                    pass
            items = []
            def _w(o):
                if isinstance(o, dict):
                    if o.get("key") and isinstance(o.get("user"), dict) and o.get("comment") is not None:
                        items.append(o)
                    for v in o.values():
                        _w(v)
                elif isinstance(o, list):
                    for v in o:
                        _w(v)
            _w(d2)
            if not items:
                continue
            found = True
            for it in items:
                u = it.get("user") or {}
                if (u.get("urlname") or "") == _SELF or str(it.get("key")) == ck:
                    continue
                if since and str(it.get("created_at") or "") <= since:
                    continue                # こちらの最新の返信より前＝返信済み
                body = it.get("comment")
                if isinstance(body, dict):
                    body = _rich_text(body)
                body = (body or "").strip()
                if not body:
                    continue
                who = (u.get("nickname") or "").strip()
                h = (u.get("urlname") or "").strip()
                out.append({"author": f"{who}(@{h})" if h else who, "text": body,
                            "id": str(it.get("key") or "")})
            break
        if not found:
            log(f"    ⚠️ 返信済みのコメント {ck} の下に、こちらの返信以外の返信が {rc - 1} 件ある見込み（本文は取れなかった）")
            try:
                f = COMMENT_DIR / "unseen_replies.tsv"
                head = not f.exists() or f.stat().st_size == 0
                with open(f, "a", encoding="utf-8") as fh:
                    if head:
                        fh.write("at\tnote_key\troot_key\treply_count\tlatest_creator_reply_at\n")
                    fh.write(f"{datetime.datetime.now().isoformat(timespec='seconds')}\t{note_key}\t{ck}\t{rc}\t{since}\n")
            except Exception:
                pass
    return out


def _write_api_summary(note_key, note_id, rows):
    """どの URL が何を返したかを1行ずつ残す。**次の便で原因を決められるようにするため**。"""
    if not rows:
        return
    try:
        DEBUG_DIR.mkdir(parents=True, exist_ok=True)
        f = DEBUG_DIR / "_api_summary.tsv"
        head = not f.exists() or f.stat().st_size == 0
        with open(f, "a", encoding="utf-8") as fh:
            if head:
                fh.write("at\tnote_key\tnote_id\turl\tstatus\ttotal_count\tdata_len\n")
            at = datetime.datetime.now().isoformat(timespec="seconds")
            for url, st, tc, dl in rows:
                fh.write(f"{at}\t{note_key}\t{note_id}\t{url}\t{st}\t{tc}\t{dl}\n")
    except Exception:
        pass


def extract_comments(page, url, debug=False):
    """(comments, status) を返す。
    status は 'ok' / 'no-selector' / 'draft'（下書きで公開されていない）/
    'upstream-error'（note側が応答を返せなかった＝一時的な取得失敗）。"""
    _key = (re.search(r"/n/(n[0-9a-f]{12})", url) or [None, ""])[1] if "/n/n" in url else ""
    # ★2026-11-06: note 側のゲートウェイが落ちた応答（本文246バイトの
    #   "upstream connect error or disconnect/reset before headers"）を
    #   **セレクタ外れ**として数えていた。そのため「--debug のHTMLを送れ、codeが直す」と
    #   案内が出て、cowork が**壊れていないセレクタの調査を依頼してくる**ことになる。
    #   記事が開けていないだけなので、一時的な取得失敗として分ける（再訪で直る）。
    try:
        _html = page.content() or ""
    except Exception:
        _html = ""
    if len(_html) < 2000 and ("upstream connect error" in _html
                              or "disconnect/reset before headers" in _html
                              or "502 Bad Gateway" in _html
                              or "503 Service" in _html):
        return [], "upstream-error"
    _st, _cc = read_note_state(page, _key)
    if _st == "draft":
        # 公開されていない記事＝コメント欄が無いのは当然。セレクタの問題ではない。
        return [], "draft"
    if _cc == 0:
        # 埋め込み状態が「コメント0」と言っている＝DOMを探すまでもなく確定。
        return [], "ok"
    blocks = []
    for sel in COMMENT_BLOCK_SELECTORS:
        try:
            found = page.query_selector_all(sel)
        except Exception:
            continue
        if found:
            blocks = found
            log(f"    selector命中: {sel} ({len(found)}ブロック)")
            break
    if not blocks:
        # コメント欄そのものが存在するかを見る。存在するのに0件＝本当にコメント無し。
        try:
            has_area = bool(page.query_selector("[class*='omment']"))
        except Exception:
            has_area = False
        if debug:
            DEBUG_DIR.mkdir(parents=True, exist_ok=True)
            name = re.sub(r"[^A-Za-z0-9]+", "_", url)[-60:] + ".html"
            (DEBUG_DIR / name).write_text(page.content(), encoding="utf-8")
            log(f"    debug: {DEBUG_DIR / name} を保存")
        # ★2026-10-06: **件数が分かっているのに本文が取れない**のがいちばん危ない状態＝
        #   「0件」と報告されてコメントが放置される。件数を添えて別扱いにする。
        if _cc:
            # ★まず API を試す（DOM より確実）。取れたらそれを返す。
            _nid = read_note_id(page, _key)
            _api, _saved, _done_n = fetch_comments_via_api(page, _key, debug, note_id=_nid or "")
            if not _api and _done_n:
                # 返信待ちは無い。DOM が読めないこと自体は事故ではないので ok で返す。
                log(f"    ✅ コメント {_done_n}件はすべて返信済み（返信待ちなし）")
                return [], "ok"
            if _api:
                _out = []
                for i, c in enumerate(_api):
                    _cid = c["id"] or f"{_key}-{i}-{c['text'][:20]}"
                    _out.append({"id": f"api_{_cid}", "author": c["author"] or "?",
                                 "text": c["text"]})
                return _out, "ok"
            log(f"    ⚠️ コメントが {_cc}件あるのに本文が取れない"
                f"（API応答を保存: {_saved}）")
            return [], f"has-{_cc}-unreadable"
        return [], ("ok" if has_area else "no-selector")

    def first_text(el, selectors):
        for s in selectors:
            try:
                c = el.query_selector(s)
            except Exception:
                continue
            if c:
                t = (c.inner_text() or "").strip()
                if t:
                    return t
        return ""

    comments = []
    for i, el in enumerate(blocks):
        try:
            body = first_text(el, BODY_SELECTORS) or (el.inner_text() or "").strip()
        except Exception:
            continue
        body = re.sub(r"\s+", " ", body).strip()
        if not body:
            continue
        author = first_text(el, AUTHOR_SELECTORS)
        if author and body.startswith(author):
            body = body[len(author):].strip()
        if not body:
            continue
        # comment_id: note側のidが取れなければ URL+順番+本文先頭 で一意化する（再取得しても同じになる）
        cid = ""
        for attr in ("data-comment-id", "id", "data-id"):
            try:
                v = el.get_attribute(attr)
            except Exception:
                v = None
            if v:
                cid = f"{url.rsplit('/', 1)[-1]}#{v}"
                break
        if not cid:
            import hashlib
            cid = f"{url.rsplit('/', 1)[-1]}#h{hashlib.md5(body[:120].encode('utf-8')).hexdigest()[:10]}"
        comments.append({"id": cid, "author": author or "(不明)", "text": body})
    return comments, "ok"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=10, help="巡回する記事数（0=全部）")
    ap.add_argument("--url", default="", help="この記事URLだけを対象にする")
    ap.add_argument("--targets-file", default="",
                    help="ops/comments/new_comment_targets.tsv の OPEN 行の記事だけ開く（2026-12-17 コメント数の差分方式）")
    ap.add_argument("--backlog", action="store_true", help="未スイープの古い記事を優先する")
    ap.add_argument("--rescan", action="store_true", help="スイープ済みも対象に含める")
    ap.add_argument("--debug", action="store_true", help="セレクタが外れたページのHTMLを保存")
    ap.add_argument("--restale", type=float, default=0.0,
                    help="この日数より前に見たきりの記事を見直す（0=見直さない）。"
                         "既に巡回した記事に後から来たコメントは、これを付けないと永久に見つからない")
    args = ap.parse_args()

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        sys.exit("✗ playwright 未インストール（pip install playwright && playwright install chromium）")

    if not PROFILE_DIR.exists() or not any(PROFILE_DIR.iterdir()):
        sys.exit("✗ note 未ログイン。`python3 CDO/outputs/note_publisher/publish_to_note.py --login` を先に実行。")

    _tf_keys = []
    if args.targets_file:
        # ★2026-12-17: 過去記事を順に巡回するのをやめ、Actions がコメント数の増えた記事を
        #   new_comment_targets.tsv に OPEN で出す。ここではその記事だけ開く。
        _tf = Path(args.targets_file)
        _seen_k = set()
        for _l in (_tf.read_text(encoding="utf-8").splitlines() if _tf.exists() else [])[1:]:
            _c = _l.split("\t")
            if len(_c) >= 6 and _c[5] == "OPEN" and _c[0] not in _seen_k:
                _seen_k.add(_c[0]); _tf_keys.append((_c[0], _c[3]))
        if args.limit:
            _tf_keys = _tf_keys[:args.limit]
        targets = [(f"https://note.com/safe_canna441/n/{k}", ttl) for k, ttl in _tf_keys]
    elif args.url:
        targets = [(args.url, "")]
    else:
        targets = targets_from_registry(args.limit, include_swept=args.rescan, restale_days=args.restale)
        if args.backlog:
            targets = list(reversed(targets))   # 古い記事から
    if not targets:
        log("対象がありません（すべてスイープ済み）。")
        log("=== 結果: 巡回 0 / 新規コメント 0 / セレクタ外れ 0（対象なし＝正常） ===")
        return

    COMMENT_DIR.mkdir(parents=True, exist_ok=True)
    seen = load_seen_comment_ids()
    now = datetime.datetime.now().isoformat(timespec="seconds")
    new_rows, swept_rows, drafts = [], [], []
    # ★2026-12-04: **意図して下書きに戻した記事を、毎回「食い違い」として鳴らしていた。**
    #   実例＝氷見牛（n0443f87ce4df）。重複3本のうち1本を 2026-10-31 に下書きへ戻した記録が
    #   `ops/intentional_drafts.tsv` にあり、published_registry.json も `unpublished: True` に
    #   なっている。それなのに「registryは公開済みとしているが note 上は下書き」と出していた＝
    #   **報告文の中身も事実と違っていた。**
    #   ★鳴りっぱなしの警告は、本物の下書き事故（公開したつもりが下書きだった）が混ざったときに
    #     気づけなくする。R17 の誤検知と同じ型なので、意図した分は数から外す。
    _intentional_drafts = {}
    try:
        _idp = ROOT / "ops" / "intentional_drafts.tsv"
        if _idp.exists():
            for _l in _idp.read_text(encoding="utf-8").splitlines():
                if _l.strip() and not _l.startswith("#") and "\t" in _l:
                    _c = _l.split("\t")
                    _intentional_drafts[_c[0].strip()] = (_c[1].strip() if len(_c) > 1 else "")
    except Exception as _e:
        log(f"intentional_drafts.tsv が読めない: {type(_e).__name__}")
    unreadable, unreadable_urls = 0, []
    visited = found_total = no_selector = not_rendered = 0
    # 2026-09-22: 404等は**巡回では直らない**（削除/非公開/下書き/URL誤り）ので別に数える。
    # 同じ3本が毎日「未描画」に混ざっていて、何をすればいいのか分からない報告になっていた。
    not_found = 0

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR), channel="chrome", headless=False,
            args=["--disable-blink-features=AutomationControlled"],
        ) if _chrome_ok(p) else p.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR), headless=False,
            args=["--disable-blink-features=AutomationControlled"],
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        for url, title in targets:
            visited += 1
            log(f"[{visited}/{len(targets)}] {title[:28] or url}")
            try:
                # 2026-09-22: **HTTPステータスと最終URLを見る**。
                # 同じ3本（冷やしトマト/きのどくな/ひまわり）が毎日 NOT-RENDERED になっており、
                # 「note側のエラーか読み込み失敗」では原因が絞れない＝人が動けない報告だった。
                # 404 なら削除・非公開・下書き・URL誤りのいずれかで、**巡回では直らない**。
                # 200 なのに描画されないのとは対処がまったく違うので、最初から分けて数える。
                _resp = page.goto(url, timeout=45000, wait_until="domcontentloaded")
                _status = getattr(_resp, "status", None) if _resp else None
                _final = page.url
                # 2026-09-16: **「ページが描画されていない」を「セレクタ外れ」と報告していた**。
                # owner の Mac から --debug のHTMLを回収して判明:
                #   ・冷や汁 → note 側の upstream connect error（246バイトのエラーページ）
                #   ・他3本 → <title> が記事名でなく **note の汎用タイトル**のまま＝本文が未描画
                # どちらもセレクタとは無関係で、DOMが出来ていないだけだった。
                # 本文が現れるまで待ち、それでも来なければ NO-SELECTOR ではなく
                # **NOT-RENDERED** として区別する（原因の違う事故を同じ数字に混ぜない）。
                # 2026-09-17: 昨日入れたこの待ちは **偽陰性を出していた**。
                # `[class*='note-common-styles']` 等はSPAの殻にも存在するため、本文が空でも
                # 待ちが成功し、「未描画0件／セレクタ外れ6件」と報告していた。
                # 一方 --debug で保存したHTMLの <title> は **note の汎用タイトルのまま**＝
                # 記事が描画されていない動かぬ証拠だった。要素の有無より **title** が確実な判別材料。
                _NOTE_SHELL_TITLE = "note ――つくる、つながる、とどける。"
                _rendered = False
                for _ in range(15):
                    try:
                        if page.title().strip() != _NOTE_SHELL_TITLE:
                            _rendered = True
                            break
                    except Exception:
                        pass
                    page.wait_for_timeout(1000)
                if not _rendered:
                    if _status and _status >= 400:
                        not_found += 1
                        log(f"    ⚠️ NOT-FOUND（HTTP {_status}）＝削除・非公開・下書き・URL誤りのいずれか。"
                            f"**巡回では直らない。note の管理画面で確認が要る** / 最終URL: {_final}")
                    elif _final.rstrip("/") != url.rstrip("/"):
                        log(f"    ⚠️ REDIRECTED（HTTP {_status}）＝別のURLへ飛ばされた。"
                            f"記事が非公開/移動した可能性 / 最終URL: {_final}")
                    else:
                        log(f"    ⚠️ NOT-RENDERED（HTTP {_status}・URLは同じ）＝本文が描画されない。"
                            "セレクタの問題ではない")
                    if args.debug:
                        try:
                            DEBUG_DIR.mkdir(parents=True, exist_ok=True)
                            _n = re.sub(r"[^A-Za-z0-9]+", "_", url)[-60:] + ".html"
                            (DEBUG_DIR / _n).write_text(page.content(), encoding="utf-8")
                            log(f"    debug: {DEBUG_DIR / _n} を保存")
                        except Exception:
                            pass
                    not_rendered += 1
                    continue
                page.wait_for_timeout(2500)
                # コメント欄は下部にあるため一度最下部まで送る（遅延読み込み対策）
                page.mouse.wheel(0, 20000)
                page.wait_for_timeout(1500)
                comments, status = extract_comments(page, url, args.debug)
            except Exception as e:
                log(f"    ✗ 取得失敗: {e}")
                continue
            if status == "upstream-error":
                # note 側が応答を返せなかっただけ。セレクタの話ではないので別に数える。
                not_rendered += 1
                log("    ⚠️ note 側が応答を返せなかった（upstream error）＝一時的な取得失敗。"
                    "セレクタの問題ではないので次の便で再訪する")
                continue
            if status == "draft":
                _m_id = re.search(r"/n/(n[0-9a-f]{12})", url or "")
                _nid = _m_id.group(1) if _m_id else ""
                if _nid in _intentional_drafts:
                    # 意図して下書きに戻したもの（理由が台帳にある）＝食い違いではない
                    log(f"    ・下書きだが**意図したもの**（{_intentional_drafts[_nid][:40]}）＝数に入れない")
                    continue
                drafts.append(url)
                log("    ⚠️ この記事は note 上で **下書き(draft)** ＝公開されていない。"
                    "published_registry.json は公開済みとしているので食い違う。確認が要る"
                    "（意図したものなら ops/intentional_drafts.tsv に理由つきで足す）")
                continue
            if status.startswith("has-") and status.endswith("-unreadable"):
                # ★2026-10-06: **いちばん危ない状態**＝コメントが在ることは分かっているのに
                #   本文が取れない。黙って 0件 と報告されると、返信されないまま放置される。
                try:
                    _n = int(status.split("-")[1])
                except Exception:
                    _n = 0
                unreadable += _n
                unreadable_urls.append((url, _n))
                # ★2026-10-10 修正: ここは「保存HTMLを push すれば code が読める」と案内していたが、
                #   **それは誤り**だった。保存HTML 75本を調べたところ、コメント本文は**1本にも入っていない**
                #   （note は NoteCommentList を画面の後から読み込むので、保存した HTML には殻しか無い）。
                #   この誤案内のせいで、何日も「保存HTMLを読めば直せる」と思い込んでいた。
                #   いま本当に効くのは API 応答のほうなので、そちらを見るよう案内する。
                log(f"    ❌ コメントが {_n}件 あるのに本文が取れない＝**返信待ちが放置される**。"
                    "保存HTMLには本文が入らない（画面の後から読み込まれるため）。"
                    "ops/comments/_debug/_api_summary.tsv と api_*.json を push すれば、"
                    "どの API が何件返したかで原因を決められる")
                continue
            if status == "no-selector":
                no_selector += 1
                log("    ⚠️ NO-SELECTOR（コメント欄を特定できず＝0件と断定しない）")
                continue
            swept_rows.append([url, now, str(len(comments))])
            for c in comments:
                if c["id"] in seen:
                    continue
                seen.add(c["id"])
                found_total += 1
                new_rows.append([c["id"], url, c["author"], detect_lang(c["text"]), c["text"], now])
                log(f"    + 新規コメント {c['author']}: {c['text'][:40]}")
        ctx.close()

    if new_rows:
        header = not PENDING.exists() or PENDING.stat().st_size == 0
        with PENDING.open("a", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t")
            if header:
                w.writerow(["comment_id", "article", "author", "lang", "text", "fetched_at"])
            w.writerows(new_rows)
    if swept_rows:
        header = not SWEEP.exists() or SWEEP.stat().st_size == 0
        with SWEEP.open("a", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t")
            if header:
                w.writerow(["url", "swept_at", "comments_found"])
            w.writerows(swept_rows)

    # 結果行は**必ず**出す（対象0でも出す）。有料フッターで「結果行なし＝失敗扱い」の事故があったため。
    if args.targets_file and _tf_keys:
        # 開いてコメントを取れた記事だけ DONE にする（取れなかったものは OPEN のまま翌朝もう一度）
        _ok_urls = {r[0] for r in swept_rows} - {u for u, _ in unreadable_urls}
        _tf = Path(args.targets_file)
        _ls = _tf.read_text(encoding="utf-8").splitlines()
        _n_done = 0
        for _i, _l in enumerate(_ls):
            _c = _l.split("\t")
            if len(_c) >= 6 and _c[5] == "OPEN" and f"https://note.com/safe_canna441/n/{_c[0]}" in _ok_urls:
                _c[5] = "DONE"; _ls[_i] = "\t".join(_c); _n_done += 1
        _tf.write_text("\n".join(_ls) + "\n", encoding="utf-8")
        log(f"コメント数が増えた記事: 開いた {len(_tf_keys)} / 取れて DONE にした {_n_done}")
    log(f"=== 結果: 巡回 {visited} / 新規コメント {found_total} / セレクタ外れ {no_selector}"
        f" / 未描画 {not_rendered} / **到達不能(404等) {not_found}** / 未公開(draft) {len(drafts)}"
        f" / **コメント有りだが本文が取れない {unreadable}** ===")
    for _u, _n in unreadable_urls:
        log(f"    ❌ 返信待ち {_n}件: {_u}")
    for _u in drafts:
        log(f"  未公開: {_u}  ← registryは公開済みとしているが note 上は下書き")
    if no_selector:
        log("→ セレクタ外れがある。`--debug` で保存したHTMLをリポジトリに置いて報告してください（code が直します）。")
    if not_rendered:
        log("→ 未描画がある。**セレクタの問題ではない**（note側のエラー/読み込み失敗）。"
            "同じ記事で繰り返すなら、その記事がブラウザで開けるかを人が確認すること。")


def _chrome_ok(p):
    """本物Chromeが使えるか事前に判定（publish_to_note.py と同じ方針）。"""
    try:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR), channel="chrome", headless=True)
        ctx.close()
        return True
    except Exception:
        return False


if __name__ == "__main__":
    main()
