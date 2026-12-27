#!/usr/bin/env python3
"""恒常要件チェッカー（依存ゼロ）。

context/standing_requirements.md の各要件について「実行された証拠(observable)」を機械的に検証し、
OK / STALE / BROKEN / BLOCKED を出す。**日次点検で必ず実行し、非OKを owner に提示する。**
狙い: 要件が『途中から実行されなくなる』のを、静かな停止→毎日のアラームに変える。

使い方: python3 ops/check_requirements.py
終了コード: 非OKが1つでもあれば 1（点検フローで検知しやすいように）。
"""
import os, glob, time, datetime, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOW = time.time()
def days(path):
    try: return (NOW - os.path.getmtime(path)) / 86400
    except OSError: return None
def newest(pattern):
    fs = glob.glob(os.path.join(ROOT, pattern))
    return max(fs, key=os.path.getmtime) if fs else None

results = []  # (id, status, detail)
def add(i, st, d): results.append((i, st, d))

# R1 note公開: published の最新note記事が数日以内
n = newest("drafts/published/*note記事*.md")
if n:
    d = days(n)
    add("R1 note公開", "OK" if d <= 4 else "STALE", f"最新公開 {os.path.basename(n)[:28]}… {d:.1f}日前")
else:
    add("R1 note公開", "BROKEN", "published に note記事が無い")

# R2 実写サムネ: 直近記事の「サムネ被覆」を見る。
# ※以前は最新jpgの日付だけ見ていたため、新記事にサムネが付いていなくても古いjpgでOKに
#   なり、2026-09-02〜05 の生成停止を見逃した。被覆で見れば必ず気づく。
thumbdir = os.path.join(ROOT, "CDO/outputs/note_publisher/thumbnails")
# ※コンテナは毎回cloneするのでmtimeは全ファイル「今」＝日付判定に使えない(A7)。
#   ファイル名先頭の YYYY-MM-DD で判定する。
_cut = (datetime.date.today() - datetime.timedelta(days=21)).isoformat()
def _fname_date(f):
    b = os.path.basename(f)
    return b[:10] if re.match(r"^\d{4}-\d{2}-\d{2}", b) else ""
recent_arts = [f for f in glob.glob(os.path.join(ROOT, "CMO/outputs/*note記事*.md"))
               if "サムネ生成プロンプト" not in os.path.basename(f) and _fname_date(f) >= _cut]
# owner確認済み(_verified.txt)は owner管理＝自動取得の対象外。自動化の欠落として数えない。
_vf = os.path.join(thumbdir, "_verified.txt")
verified = set()
if os.path.exists(_vf):
    verified = {ln.strip() for ln in open(_vf, encoding="utf-8").read().splitlines()
                if ln.strip() and not ln.strip().startswith("#")}
_na = os.path.join(thumbdir, "_no_auto.txt")   # 意図的に無サムネ=自動化の欠落ではない
no_auto = set()
if os.path.exists(_na):
    no_auto = {ln.strip() for ln in open(_na, encoding="utf-8").read().splitlines()
               if ln.strip() and not ln.strip().startswith("#")}
# ★除外を先にやると「見ていないだけのOK」になる。まず**実在するか**を全件について確かめ、
# そのうえで「自動取得の欠落(missing)」と「_verified なのに画像が消えている(vanished)」を分ける。
_nojpg = [os.path.basename(f)[:-3] for f in recent_arts
          if not os.path.exists(os.path.join(thumbdir, os.path.basename(f)[:-3] + ".jpg"))]
vanished = [b for b in _nojpg if b in verified]          # owner確認済みなのに画像が無い＝事故
# ★2026-09-23 訂正: **「公開後はもう付けられない」は誤りだった。**
#   `ops/fix_header_images.sh` ＋ `set_header_image.py` が、**公開済みの投稿を開いて
#   見出し画像を後から設定する**。2026-09-19 に実際に7本これで直している（ops/header_image_todo.tsv）。
#   この仕組みを自分で作っておきながら、今日その存在を忘れて「付けられない」と書き、
#   検査の対象からも外してしまった。**直せるものを直せないことにしていた**ので元に戻す。
#   公開済みで無サムネのものは「欠落」であり、todo.tsv に積んで owner の Mac で直す。
#   （公開前に付けるのが本筋なのは変わらない＝R32。ここは取りこぼしの回収路）
try:
    import json as _json2
    _reg2 = _json2.load(open(os.path.join(ROOT, "CDO/outputs/note_publisher/published_registry.json"),
                             encoding="utf-8"))
    _pubtitles2 = {str(e.get("title", "")).strip() for e in _reg2 if isinstance(e, dict)}
except Exception:
    _pubtitles2 = set()


def _is_published(_stem):
    _md = os.path.join(ROOT, "CMO/outputs", _stem + ".md")
    try:
        _m = re.search(r"##\s*タイトル\s*\n```\n(.+?)\n```", open(_md, encoding="utf-8").read(), re.S)
    except OSError:
        return False
    return bool(_m) and _m.group(1).strip() in _pubtitles2


# ★2026-09-23 追加: R2 は **直近の記事しか見ていない**（recent_arts）。
#   そのため「公開済みで無サムネ 2本」と出るが、窓の外を含めると実際は17本あった。
#   R27/R28 と同じく、**窓の外の積み残しも必ず数えて併記する**（狭めて消しただけにしない）。
_all_arts = sorted(glob.glob(os.path.join(ROOT, "CMO/outputs/*_note記事_*.md")))
_old_nojpg = [os.path.basename(f)[:-3] for f in _all_arts
              if os.path.basename(f)[:-3] not in verified
              and os.path.basename(f)[:-3] not in no_auto
              and not os.path.exists(os.path.join(thumbdir, os.path.basename(f)[:-3] + ".jpg"))
              and f not in recent_arts]
# ★2026-11-13 追加: **写真待ち(`_await_photo.txt`)を「自動取得の欠落」に数えていた。**
#   R2 が見ていた除外は `_verified.txt` と `_no_auto.txt` の2つだけで、写真待ちは素通りしていた。
#   写真待ちは**取得側が意図的に引かない**ようにしてある記事（fetcher が JP_QUERY も EN_QUERY も
#   引かない）なので、R2 が出す指示「ops/run_requests/ にpushして note-thumbnails を起動」は
#   **押しても何も起きない**＝**満たしようのない BROKEN** を毎回出していた。
#   R30 で直したのと同じ「検査が嘘をつく」型なので、**消すのではなく別の欄に分ける**＝
#   枚数は必ず出し、**正しい手当て（オーナーに撮ってもらう）**を書く。
_ap = os.path.join(thumbdir, "_await_photo.txt")
await_photo = set()
if os.path.exists(_ap):
    await_photo = {ln.strip() for ln in open(_ap, encoding="utf-8").read().splitlines()
                   if ln.strip() and not ln.strip().startswith("#")}
_await_recent = [b for b in _nojpg if b in await_photo and b not in verified]
_missing_all = [b for b in _nojpg
                if b not in verified and b not in no_auto and b not in await_photo]
_missing_pub = [b for b in _missing_all if _is_published(b)]
missing = [b for b in _missing_all if b not in _missing_pub]
if not recent_arts:
    add("R2 実写サムネ", "OK", "直近21日の対象記事なし")
elif missing:
    add("R2 実写サムネ", "BROKEN",
        f"直近{len(recent_arts)}本中 {len(missing)}本がサムネ未取得(例:{missing[0][:26]}…)"
        " → ops/run_requests/ にpushして note-thumbnails を起動"
        + (f"／別に**写真待ち {len(_await_recent)}本**（自動取得の対象外。"
           f"オーナーに撮ってもらう＝`thumbnails/_await_photo.txt` に撮るものを書いてある）"
           if _await_recent else "")
        + (f"／別に**公開済みで無サムネのまま {len(_missing_pub)}本**"
           f"（`ops/header_image_todo.tsv` に積んで `bash ops/fix_header_images.sh` で後から付けられる）"
           if _missing_pub else ""))
elif _missing_pub:
    # ★2026-09-23: **ここが抜けていた。** 直前の修正は BROKEN 側の文言だけ直しており、
    #   OK 側は _missing_pub を無視したまま「すべてサムネ有り」と言っていた。
    #   実際、公開済みで無サムネの16本があるのに OK が出ていた。
    #   今朝 R2d で「文言だけ直して検出器を直していない」と書いた直後に、同じことをやっている。
    #   公開済みでも後から付けられる（fix_header_images.sh）ので、**これは欠落として数える**。
    add("R2 実写サムネ", "STALE",
        f"未公開分はすべてサムネ有り。ただし**公開済みで無サムネのまま {len(_missing_pub)}本**"
        f"(例:{sorted(_missing_pub)[0][:26]}…) → サムネを取って `_verified` に入れ、"
        f"`ops/header_image_todo.tsv` に積んで `bash ops/fix_header_images.sh` で後から付ける"
        + (f"／**窓の外にさらに {len(_old_nojpg)}本**（過去分・最古 {sorted(_old_nojpg)[0][:26]}…）"
           if _old_nojpg else ""))
else:
    add("R2 実写サムネ", "STALE" if _old_nojpg else "OK",
        f"直近{len(recent_arts)}本すべてサムネ有り（公開済みの無サムネも0本）"
        + (f"／**窓の外に {len(_old_nojpg)}本**（過去分・最古 {sorted(_old_nojpg)[0][:26]}…）"
           if _old_nojpg else ""))

# R2e: _verified.txt に載っているのに jpg が存在しない＝「owner確認済みだから対象外」で
# 静かに落ちていた分。旧R2は verified を存在確認の**前に**除外していたため、一度載せた記事は
# 画像が消えても永久にOKだった（CQO指摘）。窓に関係なく _verified 全件を見る。
_v_all_missing = sorted(b for b in verified
                        if not os.path.exists(os.path.join(thumbdir, b + ".jpg")))
if _v_all_missing:
    add("R2e 消えたverifiedサムネ", "BROKEN",
        f"_verified.txt 掲載 {len(verified)}件のうち **{len(_v_all_missing)}件の jpg が存在しない**"
        f"(例:{_v_all_missing[0][:30]}…) → 再取得するか _verified から外す")
else:
    add("R2e 消えたverifiedサムネ", "OK", f"_verified.txt 掲載 {len(verified)}件すべて jpg 実在")

# R2f: _verified.txt に載っている記事の見出し画像が、code が目視で落としたファイル
# (fetch_thumbnails_wikimedia.REJECTED_FILES) になっていないか。
# 2026-09-15 実測で1件検出＝**高岡大仏の記事に宇都宮大仏の写真が承認済みで入っていた**。
# 目視verifyは人（私）の目なので抜ける。落とした事実を名前で持っておけば、
# 承認リストに残っている取りこぼしを機械で拾える。
try:
    import importlib.util as _ilu, json as _json
    _fwp = os.path.join(ROOT, "CDO/outputs/note_publisher/fetch_thumbnails_wikimedia.py")
    _spec = _ilu.spec_from_file_location("_fw", _fwp)
    _fw = _ilu.module_from_spec(_spec); _spec.loader.exec_module(_fw)
    _provp = os.path.join(thumbdir, "_provenance.json")
    _prov = _json.load(open(_provp, encoding="utf-8")) if os.path.exists(_provp) else {}
    # ★母数を必ず出す。provenance にファイル名が無い stem は**判定できていない**のであって
    # 「該当なし」ではない。旧版は 119件の顔をして実際は19件しか見ておらず、同じスクリプトの
    # R16 が「100件が未記録」と正しく言っているのに R2f だけ知らないふりをしていた（CQO中1）。
    _bad2f, _judged = [], 0
    for _stem in verified:
        _rec = _prov.get(_stem)
        _f2f = _rec.get("file") if isinstance(_rec, dict) else None
        if not _f2f:
            continue                      # 出典未記録＝判定不能
        _judged += 1
        # ★2026-12-28: 落とした理由をトリミングで取り除いて**同じ記事で**採り直したものは、
        #   provenance に readopted_after_crop（理由の文字列）があるときだけ通す。
        #   台帳の file: は残す＝トリミング前の元画像は、ほかの記事では引き続き塞がれる。
        if _fw._is_rejected_file(_f2f) and not (isinstance(_rec, dict) and _rec.get("readopted_after_crop")):
            _bad2f.append((_stem, _f2f))
    _unk = len(verified) - _judged
    # ★2026-09-30: この検査は「過去に落とした**名前**」と照合するのに、
    #   却下台帳には長らく**名前が残っていなかった**（173件中5件だけ）。
    #   照合できる母数がどれだけ育っているかを毎回出す。
    #   `ops/reject_thumb.py` で却下すると 4列目に `file:` が入る。
    _rej_tot = _rej_named = 0
    try:
        for _l2f in open(os.path.join(thumbdir, "_rejected_hashes.tsv"), encoding="utf-8"):
            if not _l2f.strip() or _l2f.startswith("#"):
                continue
            _rej_tot += 1
            if any(_c.startswith("file:") for _c in _l2f.rstrip("\n").split("\t")[2:]):
                _rej_named += 1
    except OSError:
        pass
    _note2f = (f"（判定できた {_judged}件 / 出典未記録で未検査 {_unk}件 / _verified 計 {len(verified)}件。"
               f"REJECTED_FILES {len(_fw.REJECTED_FILES)}件と照合。"
               f"**却下台帳 {_rej_tot}件のうち取得元の名前が残っているのは {_rej_named}件**"
               "＝ここが増えないと名前フィルタを育てられない（ops/reject_thumb.py で却下すること）。"
               f"※この検査は**過去に落とした名前**しか見ないので、初出の誤サムネは原理的に拾えない）")
    if not verified:
        add("R2f 落とした画像の再承認", "STALE", "_verified.txt が空＝未検査")
    elif _bad2f:
        add("R2f 落とした画像の再承認", "BROKEN",
            f"目視で落としたファイルが _verified に残っている {len(_bad2f)}件"
            f"(例:{_bad2f[0][0][:24]}… ← {str(_bad2f[0][1])[:34]}) → _verified から外して再取得 {_note2f}")
    elif _judged < len(verified) * 0.8:
        add("R2f 落とした画像の再承認", "STALE",
            f"被覆が足りない＝判定できたのは {_judged}/{len(verified)} 件だけ。"
            f"該当なしと言い切れない {_note2f}")
    else:
        add("R2f 落とした画像の再承認", "OK", f"該当なし {_note2f}")
except Exception as _e:
    add("R2f 落とした画像の再承認", "STALE", f"判定不能: {type(_e).__name__} {str(_e)[:60]}")

# R20 報告と実体の突き合わせ: ops/cowork_run.sh が publisher の出力から grep している文字列が、
# publisher のソースに**実在するか**。
# 2026-09-12 実測: cowork_run.sh は「写真サムネは未設定」を grep して件数を数えていたが、
# publish_to_note.py はその文字列を**どこにも出していなかった**。結果、報告の
# 「写真サムネ未設定 N件」は**構造的に常に 0**で、何も測っていなかった。
# にもかかわらず、その 0 を「サムネが全部付いた証拠」として何日も報告に使っていた。
# 「報告する側」と「報告される側」は別ファイルなので、片方だけ直すとこの断線が起きる。
try:
    _runsh = os.path.join(ROOT, "ops/cowork_run.sh")
    _pubpy = os.path.join(ROOT, "CDO/outputs/note_publisher/publish_to_note.py")
    if not (os.path.exists(_runsh) and os.path.exists(_pubpy)):
        add("R20 報告と実体の突き合わせ", "STALE", "cowork_run.sh か publish_to_note.py が無い＝未検査")
    else:
        _rs = open(_runsh, encoding="utf-8").read()
        # ★**実際に出力される文字列だけ**を対象にする。ソース全文を検索すると、
        # **この検査自身が書いたコメント**に同じ文字列があるだけで「実在する」と誤判定する
        # （最初の実装がそうで、回帰テストが鳴らずに発覚した）。
        # ただし print() だけを見るのも誤りで、publisher は**sys.exit() でも**メッセージを出す
        # （ログイン切れは sys.exit）。両方を対象にしないと今度は誤検知（狼少年）になる。
        # 出力先スクリプトも1本ではない＝日次実行は publish_to_note.py と publish_paid_note.py の
        # 両方を回し、その出力をまとめて grep している。両方を突き合わせ対象にする。
        # 2026-09-22: コメント巡回の件数は **sed で抜いている**ため、grep だけを見ていた R20 は
        # それらを一度も検査していなかった（＝「写真サムネ未設定」と同じ断線が、
        # 別の抜き出し方で残っていた）。producer に fetch_note_comments.py も加える。
        # ★2026-10-08: **出力元の一覧が古いと、この検査自身が誤検知する。**
        #   日次に新しいスクリプトを足したのに、ここに追加し忘れて
        #   「== 投稿」が実在しないと鳴った（実際は post_comment_replies.py が出している）。
        #   **日次で件数を数える出力を増やしたら、必ずここにも足す。**
        _srcs = [_pubpy,
                 os.path.join(ROOT, "CDO/outputs/note_publisher/publish_paid_note.py"),
                 os.path.join(ROOT, "CDO/outputs/note_publisher/post_comment_replies.py"),
                 os.path.join(ROOT, "CDO/outputs/note_publisher/check_public_all.py"),
                 os.path.join(ROOT, "CDO/outputs/note_publisher/_cowork_growth.py"),
                 os.path.join(ROOT, "ops/auto_reply_comments.py"),
                 os.path.join(ROOT, "ops/follow_commenters.py"),
                 os.path.join(ROOT, "ops/growth_now.sh"),
                 os.path.join(ROOT, "CDO/outputs/note_publisher/fetch_note_comments.py")]
        _ps_parts = []
        for _sp in _srcs:
            if not os.path.exists(_sp):
                continue
            _txt = open(_sp, encoding="utf-8").read()
            # 2026-09-22: 呼び出し式を正規表現で切り出す方法は**括弧で破綻する**。
            # 「未公開(draft)」のように文言自体に ")" が入ると `\(.*?\)` が途中で閉じ、
            # 実在する文言を「無い」と報告した（狼少年の一歩手前）。出力関数名も print だけでなく
            # log(...) があり、そちらも見落としていた。
            # → **ソース中の文字列リテラルを全部集める**方式に変える。コメントはリテラルではないので
            #   「検査自身のコメントに一致して OK が出る」という最初の誤りも同時に防げる。
            _ps_parts += [m.group(0) for m in
                          re.finditer(r'"(?:[^"\\\n]|\\.)*"' + "|'(?:[^'\\\\\n]|\\\\.)*'", _txt)]
        _ps = "\n".join(_ps_parts)
        # `echo "$out" | grep -q "…"` / `grep -qE "A|B"` で publisher 出力を見ている行を拾う
        _pats = []
        for _m in re.finditer(r'echo\s+"\$out"\s*\|\s*grep\s+-q(E?)\s+"([^"]+)"', _rs):
            _alts = _m.group(2).split("|") if _m.group(1) == "E" else [_m.group(2)]
            for _a in _alts:
                _a = _a.strip()
                if _a:
                    _pats.append(_a)
        # sed で件数を抜いている行も対象にする。`sed -n 's/.*<文言> \([0-9]*\).*/\1/p'`
        for _m in re.finditer(r"sed\s+-n\s+'s/\.\*(.+?)\\\(\[0-9\]\*\\\)", _rs):
            _t = _m.group(1).strip()
            if _t:
                _pats.append(_t)
        _dead = [a for a in _pats if a not in _ps]
        if not _pats:
            add("R20 報告と実体の突き合わせ", "STALE",
                "cowork_run.sh から grep 対象を1つも抽出できなかった＝検査できていない")
        elif _dead:
            add("R20 報告と実体の突き合わせ", "BROKEN",
                f"cowork_run.sh が数えている文字列のうち **{len(_dead)}件が出力側のソースに文字列として存在しない**"
                f"（例:「{_dead[0][:24]}」）→ その件数は常に0＝何も測っていない。"
                f"（検査した grep パターン {len(_pats)}件）")
        else:
            add("R20 報告と実体の突き合わせ", "OK",
                f"cowork_run.sh が数える {len(_pats)}件の文言はすべて出力側（publisher 2本＋コメント巡回）の文字列に実在する")
except Exception as _e:
    add("R20 報告と実体の突き合わせ", "STALE", f"判定不能: {type(_e).__name__} {str(_e)[:60]}")

# R21 在庫があるのにキューが空: 2026-09-14/15 の日次実行が**公開0件**だった。
# 原因は drafts/queue/ が空だったこと＝code の投入漏れで、在庫（未公開の完成記事）は4本あった。
# R18 は「キューが空なら STALE」と言うだけで、**在庫があるのに空**という状態を区別しない。
# 記事を書いても投入しなければ1本も出ないので、ここは能動的に鳴らす。
try:
    _qdir = os.path.join(ROOT, "drafts/queue")
    _q = [f for f in glob.glob(os.path.join(_qdir, "*.md"))] if os.path.isdir(_qdir) else []
    _regp = os.path.join(ROOT, "CDO/outputs/note_publisher/published_registry.json")
    _pub_titles = set()
    if os.path.exists(_regp):
        import json as _j21
        def _w21(o):
            if isinstance(o, dict):
                for _k, _v in o.items():
                    if _k in ("title", "file", "filename") and isinstance(_v, str):
                        _pub_titles.add(os.path.basename(_v))
                for _v in o.values():
                    _w21(_v)
            elif isinstance(o, list):
                for _v in o:
                    _w21(_v)
        _w21(_j21.load(open(_regp, encoding="utf-8")))
    # 「本文が書かれていて、まだ公開台帳に載っていない」記事を在庫とみなす（タイトル一致で突合）
    # ★母数を「直近30日分の日付を持つ記事」に絞る。CMO/outputs には数ヶ月分のファイルがあり、
    # 過去のタイトル改稿などで台帳と突き合わない古い記事が大量に残る。全件を「在庫」と数えると
    # 「未投入の在庫151本」のような**意味のない大きな数**が出て、メッセージが嘘になる
    # （母数を確かめずに数を出すのは、このリポジトリで繰り返している失敗そのもの）。
    _cut = (datetime.date.today() - datetime.timedelta(days=30)).isoformat()
    # ★2026-12-20: 見出し画像が取れず『写真待ち』にした記事（_await_photo.txt）は、投入漏れではなく
    #   **わざと入れていない**（無サムネで出さないため）。これを在庫に数えると、毎晩キューを入れる前の
    #   時間帯に必ず BROKEN が出て、本物の投入漏れと区別できない。分けて数える。
    _await = set()
    try:
        for _l in open(os.path.join(ROOT, "CDO/outputs/note_publisher/thumbnails/_await_photo.txt"), encoding="utf-8"):
            _l = _l.strip()
            if _l and not _l.startswith("#"):
                _await.add(_l)
    except Exception:
        pass
    _stock, _waiting = [], []
    for _f in sorted(glob.glob(os.path.join(ROOT, "CMO/outputs/2026-*_note記事_*.md"))):
        if os.path.basename(_f)[:10] < _cut:
            continue
        _t = open(_f, encoding="utf-8").read()
        _m = re.search(r"## タイトル\n```\n(.+?)\n```", _t)
        if not _m:
            continue
        if _m.group(1).strip() in _pub_titles:
            continue
        if os.path.basename(_f) in {os.path.basename(x) for x in _q}:
            continue
        if os.path.basename(_f)[:-3] in _await:
            _waiting.append(os.path.basename(_f)[:-3])
            continue
        _stock.append(os.path.basename(_f)[:-3])
    _wnote = f"（写真待ちで入れていない {len(_waiting)}本は数えていない＝_await_photo.txt）" if _waiting else ""
    if not _q and _stock:
        add("R21 在庫があるのにキューが空", "BROKEN",
            f"公開キューが空なのに**未公開の完成記事が {len(_stock)}本**ある"
            f"(例:{_stock[-1][:30]}…) → 次の日次実行が**公開0件**になる。drafts/queue/ へ投入する{_wnote}")
    elif not _q:
        add("R21 在庫があるのにキューが空", "OK", f"キューは空だが未公開の在庫も無い＝投入漏れではない{_wnote}")
    else:
        add("R21 在庫があるのにキューが空", "OK",
            f"キューに {len(_q)}本（未投入の在庫 {len(_stock)}本）")
except Exception as _e:
    add("R21 在庫があるのにキューが空", "STALE", f"判定不能: {type(_e).__name__} {str(_e)[:60]}")

# R22 日次実行(cowork側)の生存: 最後に auto-publish 報告が届いたのはいつか。
# R33 ワーカー起動の不発: R22 は cowork の**報告が届いたか**しか見ていないので、
# 「起動はしたが本体が1行も動かず、それでも rc=0 で終わった」便を拾えない。
# 実測(2026-09-23 08:45): ランチャーの `$CLA` が空のまま実行され
# `run_worker.sh: line 51: : command not found` だけが並び、キューに3本あるのに公開0本。
# それでも `exit_code=0` だった（`| tee` を挟むとパイプラインの終了コードは tee のものになるため）。
# ここでは **最新の worker ログの終了コードと launcher_error 行**を見る。
_wlogs = sorted(glob.glob(os.path.join(ROOT, "ops/logs/worker_2*.log")))
# ★2026-12-11: オーナー指示「Macのワーカーは止めて」。ops/stop_mac_worker.sh を実行した記録が
#   最新の worker ログより新しければ、止めた状態が正しい＝OK（止めたのに BROKEN を出し続けない）。
_wstop = sorted(f for f in glob.glob(os.path.join(ROOT, "ops/logs/stop_mac_worker_2*.log"))
                if "STOP_COMPLETED" in open(f, encoding="utf-8", errors="ignore").read())  # 途中で落ちた回は数えない
_wstop_ok = bool(_wstop) and (not _wlogs or os.path.basename(_wstop[-1])[len("stop_mac_worker_"):] > os.path.basename(_wlogs[-1])[len("worker_"):])
if _wstop_ok:
    add("R33 ワーカー起動の不発", "OK", f"Mac ワーカーはオーナー指示で停止済み（{os.path.basename(_wstop[-1])}）")
elif not _wlogs:
    add("R33 ワーカー起動の不発", "STALE", "worker ログが1件も無い＝判定不能")
else:
    _wl = _wlogs[-1]
    _wtxt = open(_wl, encoding="utf-8", errors="ignore").read()
    _wname = os.path.basename(_wl)
    _rc = ""
    for _ln in _wtxt.splitlines():
        if _ln.startswith("exit_code="):
            _rc = _ln.split("=", 1)[1].strip()
    _lerr = [l for l in _wtxt.splitlines() if l.startswith("launcher_error=")]
    # 旧ランチャー（2026-09-23 の修正前）は本体が空実行でも rc=0 を出すので、
    # **文言でも見る**。積み上がった worker.log の tail を送っていた時期のログには
    # 過去便の失敗も混ざるため、これは「疑い」までにとどめ、rc と launcher_error を主にする。
    _sig = ("command not found" in _wtxt) or ("Not logged in" in _wtxt)
    if _lerr:
        add("R33 ワーカー起動の不発", "BROKEN",
            f"最新便({_wname})が**本体を動かせずに終わっている**＝{_lerr[-1][len('launcher_error='):][:60]}"
            " → owner の Mac 側の対応が要る")
    elif _rc not in ("", "0"):
        # ★2026-09-23: 終了コードだけでは owner が何をすればよいか分からない。
        #   実際に出た文言を見て、**対処が決まっているものは対処を名指しする**。
        _known = [
            # ★2026-10-21 訂正: これを「ログイン切れ」と読んで `/login` を案内したが、**外れだった**。
            #   オーナーがターミナルで `claude` を叩くと普通に起動する（"API Usage Billing" と出る）。
            #   つまりログインは生きていて、**認証情報が cron / launchd に渡っていない**のが実体。
            #   run_worker.sh は PATH は丁寧に直していたのに、環境変数は何も引き継いでいなかった。
            #   `/login` を何度やっても直らない種類の故障なので、案内を変える。
            # ★2026-10-21 再訂正: 上の訂正も外していた。鍵はどの rc ファイルにも無く、
            #   しかも**オーナー自身の端末から手で走らせても同じエラー**で落ちた＝
            #   cron/launchd の環境の問題ではない。
            #   最初の「ログイン切れ」が正しかった可能性が高い。
            #   **`claude` の起動画面が出たことを「ログインが有効」と読んだのが誤り**で、
            #   起動画面は課金設定を出すだけ。一度も入力していないなら認証は試されていない。
            #   決め手になる確認＝`claude -p "hi"` を1回打つ（これが通らなければ `/login`）。
            ("OAuth session expired", "まず `claude -p \"hi\"` を1回打って確かめる（**起動画面が出ただけでは有効の証拠にならない**）。"
                                      "同じエラーなら対話の claude で `/login`。"
                                      "環境変数は見ていない＝ANTHROPIC_API_KEY はどの rc にも無いことを確認済み（2026-10-21）。旧案内＝"
                                      "認証情報が cron/launchd に渡っていない。run_worker.sh が引き継ぐようにした（2026-10-21）。"
                                      "次の便で `auth: ANTHROPIC_API_KEY を引き継ぎました` が出るか確認する。"
                                      "出ないなら `$HOME/.agent-team.env` に `export ANTHROPIC_API_KEY=...` を置く"),
            ("Failed to authenticate", "**`/login` では直らない**。認証情報が自動実行に渡っていない（上と同じ）"),
            ("Not logged in",         "Mac の claude が未ログイン → ターミナルで `claude` を起動して `/login`"),
            ("No such file or directory", "PATH に必要なコマンドが無い（cron は対話シェルと PATH が違う）"),
            ("command not found",     "PATH に必要なコマンドが無い（cron は対話シェルと PATH が違う）"),
        ]
        _hint = next((h for k, h in _known if k in _wtxt), "")
        add("R33 ワーカー起動の不発", "BROKEN",
            f"最新便({_wname})の exit_code={_rc}"
            + (f" → **{_hint}**" if _hint else " → ログ本文を読んで原因を切り分ける"))
    elif _sig:
        add("R33 ワーカー起動の不発", "STALE",
            f"最新便({_wname})は rc=0 だが、ログに `command not found` か `Not logged in` がある。"
            "旧ランチャーは積み上がった worker.log の tail を送っていたので**過去便の残骸の可能性**もある。"
            "次の便が新ランチャーで走れば判別できる")
    else:
        add("R33 ワーカー起動の不発", "OK", f"最新便({_wname})は起動に成功している（rc={_rc or 'なし'}）")

# R8 は STATE.md の更新日しか見ておらず、**code（私）が動いていれば OK を出す**。
# つまり Mac 側の cron が止まっていても OK のままで、実際 2026-09-16 の 08:00 実行が
# 丸ごと落ちたのに気づいたのは数日後だった。「誰が動いているか」を取り違えていた。
# 一次証拠＝cowork が投函する auto-publish 報告のファイル更新時刻（processed/ 込み）。
try:
    _rep = sorted(
        glob.glob(os.path.join(ROOT, "ops/outbox/*_cowork_code.yaml")) +
        glob.glob(os.path.join(ROOT, "ops/processed/*_cowork_code*.yaml")),
        key=lambda f: os.path.getmtime(f))
    _pubrep = [f for f in _rep
               if "auto-publish" in open(f, encoding="utf-8", errors="ignore").read()[:400]]
    if not _pubrep:
        add("R22 日次実行の生存", "STALE", "auto-publish 報告が1件も無い＝判定不能")
    else:
        _age_h = (time.time() - os.path.getmtime(_pubrep[-1])) / 3600
        _last = os.path.basename(_pubrep[-1])
        if _age_h > 26:
            add("R22 日次実行の生存", "BROKEN",
                f"最後の auto-publish 報告から **{_age_h:.0f}時間**（{_last}）"
                f" → Mac側の日次実行（launchd の com.agentteam.publish・毎朝8:00）が動いていない疑い。"
                f" Mac がスリープ/電源オフ/ネット切れでないか、`launchctl list | grep agentteam` と"
                f" ops/logs/launchd.out.log を確認する。オーナーに Mac で cowork_run.sh を回すよう頼む")
        else:
            add("R22 日次実行の生存", "OK",
                f"最後の auto-publish 報告は {_age_h:.0f}時間前（{_last}）")
except Exception as _e:
    add("R22 日次実行の生存", "STALE", f"判定不能: {type(_e).__name__} {str(_e)[:60]}")

# R23 ハッシュタグ: 公開キューの記事に `## ハッシュタグ` ブロックがあるか。
# 2026-09-19 実測: **2026-08-22 以降に書いた記事にタグが1本も付いていなかった**（約25本）。
# publisher は `## ハッシュタグ` の有無でしか判断しないので、書き忘れれば**タグ0個で公開される**。
# note ではタグがタグページ・おすすめ経由の主要な発見経路なので、これは reach の直接的な取りこぼし。
# 385本中295本にはタグがあるのに、途中から私が書かなくなっていた＝**人が書く前提のものは必ず抜ける**。
# ★2026-09-23 追加: R23 は**キューしか見ていない**ので、「すでにタグ0個で公開されてしまった分」を
#   1本も数えていなかった。実測すると公開済み196本のうち **39本がタグ0個**だった。
#   見出し画像と同じで、公開後でも `ops/fix_tags.sh` で後から付けられる＝欠落として数える。
#   検査そのものは増やさず、R23 の文面に**未処理の残り本数**を併記する。
try:
    _tb = os.path.join(ROOT, "ops/tag_backfill_todo.tsv")
    _tb_left = 0
    if os.path.exists(_tb):
        for _l in open(_tb, encoding="utf-8"):
            _l = _l.strip()
            if _l and not _l.startswith("#") and not _l.startswith("DONE"):
                _tb_left += 1
    _tbn = (f"／**公開済みでタグ0個のまま {_tb_left}本**"
            f"（`cd ~/agent-team-run && bash ops/fix_tags.sh` で後から付けられる）"
            if _tb_left else "")
except Exception:
    _tbn = ""

try:
    _qmd = glob.glob(os.path.join(ROOT, "drafts/queue/*.md"))
    _notag, _thin = [], []
    for _f in _qmd:
        _t = open(_f, encoding="utf-8").read()
        _m = re.search(r"##\s*ハッシュタグ.*?\n```\n(.+?)\n```", _t, re.S)
        if not _m:
            _notag.append(os.path.basename(_f)[:-3])
        elif len(re.findall(r"#\S+", _m.group(1))) < 5:
            _thin.append(os.path.basename(_f)[:-3])
    if not _qmd:
        add("R23 ハッシュタグ", "STALE" if not _tbn else "BROKEN", "公開キューが空＝未検査" + _tbn)
    elif _notag:
        add("R23 ハッシュタグ", "BROKEN",
            f"**タグ無しの記事が {len(_notag)}本**(例:{_notag[0][:30]}…) → タグ0個で公開されてしまう。"
            f"`## ハッシュタグ` ブロックを足す" + _tbn)
    elif _thin:
        add("R23 ハッシュタグ", "BROKEN",
            f"タグが5個未満の記事が {len(_thin)}本(例:{_thin[0][:30]}…) → 発見経路が細くなる" + _tbn)
    else:
        add("R23 ハッシュタグ", "BROKEN" if _tbn else "OK", f"キュー {len(_qmd)}本すべてに5個以上のタグあり" + _tbn)
except Exception as _e:
    add("R23 ハッシュタグ", "STALE", f"判定不能: {type(_e).__name__} {str(_e)[:60]}")

# R24 見出し画像の未修復: 画像なしで公開された記事が残っていないか。
# 2026-09-18 実測: publisher のサムネ用セレクタ7候補が全部Timeout（note のUI変更）し、
# **5本が見出し画像なしで公開された**。note の一覧・SNSカードは画像で決まるので、無画像は
# そのまま clickthrough の損失になる。owner が ops/fix_header_images.sh を回して DONE を付けるまで
# 未完として出し続ける（「対応予定」と覚えているだけでは必ず流れる）。
try:
    _todo = os.path.join(ROOT, "ops/header_image_todo.tsv")
    if not os.path.exists(_todo):
        add("R24 見出し画像の未修復", "STALE", "ops/header_image_todo.tsv が無い＝未検査")
    else:
        _rows = [l for l in open(_todo, encoding="utf-8").read().splitlines()
                 if l.strip() and not l.startswith("#")]
        # ★2026-11-18: 行ごとの `REPLACE<TAB>` 札に対応する（set_header_image.py と同じ読み方）。
        #   これを知らないと、note_id の欄に "REPLACE" が入って
        #   「画像なしで公開されたまま(REPLACE…)」という意味の通らない報告になる。
        def _nid24(_l):
            _c = _l.split("\t")
            if _c and _c[0].strip() == "REPLACE":
                _c = _c[1:]
            return _c[0].strip() if _c else ""
        _pend = [_nid24(l) for l in _rows if not l.startswith("DONE")]
        if _pend:
            add("R24 見出し画像の未修復", "BROKEN",
                f"**画像なしで公開されたまま {len(_pend)}本**({_pend[0]}…) → "
                "owner の Mac で `bash ops/fix_header_images.sh`")
        else:
            add("R24 見出し画像の未修復", "OK", f"{len(_rows)}本すべて修復済み")
except Exception as _e:
    add("R24 見出し画像の未修復", "STALE", f"判定不能: {type(_e).__name__} {str(_e)[:60]}")

# R25 X投稿の生存: キューに溜めるだけで一度も投稿されていない状態を検知する。
# 2026-09-17 実測: x_queue に38スレッド（現在40）あるのに ops/logs/x_posted.tsv が存在せず、
# **投稿実績ゼロ**。素材を作る側（code）だけが動いていて、出す側が一度も動いていなかった。
# 作った物が出ていないことは、作っていないことと reach 上は同じ。
try:
    _xlog = os.path.join(ROOT, "ops/logs/x_posted.tsv")
    _q = os.path.join(ROOT, "ops/x_queue.txt")
    _pending_th = 0
    if os.path.exists(_q):
        for _l in open(_q, encoding="utf-8"):
            if re.match(r"^===\s*(.+?)\s*===\s*$", _l.strip()) and "[POSTED]" not in _l:
                _pending_th += 1
    # 2026-09-19: **ファイルが在るだけで OK を出していた**。--undo で中身が空になった直後に
    # 「累計0件・最終0.0日前」で ✅ が出た＝実績ゼロなのに正常と報告する状態。
    # 「ファイルの有無」ではなく **行数（＝実際に出た本数）** で判定する。
    _xrows = 0
    if os.path.exists(_xlog):
        _xrows = len([l for l in open(_xlog, encoding="utf-8") if l.strip()])
    if _xrows == 0:
        # ★2026-09-23: 「何日続いているか」を出す。29日目と1日目が同じ1行では緊急度が伝わらない。
        #   キューファイルの mtime は追記のたびに動くので使えない（実測で 0日 と出た）。
        #   **素材そのものの最古の日付**を見る＝滞留が始まった時点。
        _xsrc = sorted(glob.glob(os.path.join(ROOT, "EN/outputs/x_tweets/*.md")))
        _qage = None
        if _xsrc:
            try:
                _qage = (datetime.date.today() - datetime.date.fromisoformat(
                    os.path.basename(_xsrc[0])[:10])).days
            except Exception:
                _qage = None
        add("R25 X投稿の生存", "BROKEN",
            f"**投稿実績ゼロ**（記録0行）／未投稿スレッド {_pending_th}本が滞留"
            + (f"・**最古の素材は {_qage}日前**" if _qage is not None else "") + " → "
            "owner の Mac で `bash ops/run_x.sh --manual`（APIキー不要・文面を出して手で投稿）"
            "、またはキーを入れて `--go`")
    else:
        _age = days(_xlog)
        _n = _xrows
        if _age > 7:
            add("R25 X投稿の生存", "STALE",
                f"最後の投稿が {_age:.0f}日前（累計{_n}件）／未投稿 {_pending_th}本")
        else:
            add("R25 X投稿の生存", "OK", f"累計{_n}件・最終 {_age:.1f}日前／未投稿 {_pending_th}本")
except Exception as _e:
    add("R25 X投稿の生存", "STALE", f"判定不能: {type(_e).__name__} {str(_e)[:60]}")

# R26 キューの題材重複: キューに入れた記事が、既公開と同題材で門前払いされないか。
# 2026-09-18 実測: 前日にキューへ入れた2本が**両方とも公開時の題材ゲートではねられ、公開0件**になった。
# 在庫は108本あるのに0件。「キューは埋まっている」という見た目だけ正しく、中身が全部通らない状態。
# 公開の瞬間に判定するのでは遅い（その日の枠が消える）ので、**入れた時点で同じ判定をする**。
# ★2026-09-25 修正: ここは台帳の `topic` フィールドだけを見る**独自実装**だった。
#   公開側のゲートは `topic_conflict()`（タイトルの題材トークン照合）も使うため、**判定が食い違った**。
#   実害: 「氷見と高岡：港町と古都は何が違うのか」を R26 は「重複なし」と言い、
#   公開側は『富山2日完璧ガイド：氷見と高岡を2日で巡る旅程』と同題材として弾いた。
#   判定の実装が2つあれば、いつか必ずずれる。**publisher の関数をそのまま呼ぶ**。
#   （publish_to_note.py は Playwright 未導入でも import できるようにした＝2026-09-25）
try:
    _q26 = sorted(glob.glob(os.path.join(ROOT, "drafts/queue/*.md")))
    if not _q26:
        add("R26 キューの題材重複", "STALE", "公開キューが空＝未検査")
    else:
        import sys as _sys26
        _pubdir = os.path.join(ROOT, "CDO/outputs/note_publisher")
        if _pubdir not in _sys26.path:
            _sys26.path.insert(0, _pubdir)
        import publish_to_note as _P26          # 失敗したら except で STALE（黙って通さない）
        _dup = []
        for _f in _q26:
            _t = open(_f, encoding="utf-8").read()
            _m = re.search(r"##\s*タイトル\s*\n```\n(.+?)\n```", _t, re.S)
            if not _m:
                continue
            _title = _m.group(1).strip()
            _hit = _P26.topic_conflict(_title)
            if _hit:
                _dup.append((os.path.basename(_f)[:-3], _hit[0].get("title", ""), sorted(_hit[1])))
        if _dup:
            _b, _pt, _sh = _dup[0]
            add("R26 キューの題材重複", "BROKEN",
                f"**既公開と同題材の記事が {len(_dup)}本**: {_b[:30]}… が「{'/'.join(_sh[:2])}」で "
                f"『{_pt[:30]}…』と重なる → 公開時にはねられてその日の枠が消える。"
                "キューから外すか、切り口が違うなら --allow-topic-dup で出す")
        else:
            add("R26 キューの題材重複", "OK",
                f"キュー {len(_q26)}本すべて、公開側と同じ判定(topic_conflict)で重複なし")
except Exception as _e:
    add("R26 キューの題材重複", "STALE", f"判定不能: {type(_e).__name__} {str(_e)[:60]}")

# R32 サムネ未確定のままキューに入れていないか。
# 2026-09-22 実測: 直近に公開した7本（衣替え/むかご/二番穂/鮭/落ち葉/柿/渡り鳥）は**全部**、
# サムネが届く前に公開され、note 既定サムネで出た。画像はそのあと到着している。
# **公開済みの記事に後からサムネは付かない**ので、取得も検品もまるごと無駄打ちになる。
# キューに入れる時点で、その記事のサムネが **採用済み(_verified) になっていなければならない**。
# ★2026-09-23 方針変更（オーナー確定）: **サムネは全記事に必ず付ける**。
#   それまでは「_no_auto（無サムネ確定）でもよい」としていたが、これは code が勝手に作った
#   「誤サムネより無サムネが正」という基準で、**9月の30本中11本が無サムネで公開されていた**。
#   指示は「毎日サムネつきで書く」なので、この運用自体が誤りだった。
#   判定は「題材が合っていれば採用」で、落とすのは**明らかに別物**のときだけ。落としたら取り直す。
#   → **キューに _no_auto の記事が入っていたら BROKEN**（公開済みで後から付けられない記事を除く）。
try:
    # ★2026-09-28: **オーナーが個別に承認した無サムネ**だけは通す。
    #   何度取り直しても使える画像が無いケースは実在する（長靴＝4巡して4回とも不可）。
    #   ただし例外を黙って作らないため、承認は `_no_thumb_approved.tsv` に
    #   「記事・承認日・理由」で残し、**そこに載っているものだけ**を対象外にする。
    #   載っていない _no_auto は従来どおり BROKEN（9月の11本を無サムネで出した反省）。
    _approved32 = set()
    _ap32 = os.path.join(thumbdir, "_no_thumb_approved.tsv")
    if os.path.exists(_ap32):
        for _l in open(_ap32, encoding="utf-8"):
            _l = _l.strip()
            if _l and not _l.startswith("#"):
                _approved32.add(_l.split("\t")[0].strip())
    _q32 = sorted(glob.glob(os.path.join(ROOT, "drafts/queue/*.md")))
    if not _q32:
        add("R32 公開前の未確定", "OK", "公開キューが空＝該当なし")
    else:
        # ★2026-09-23 拡張: この検査は「公開前に決まっているべきこと」のゲート。
        #   サムネに加えて **マガジン指定**も見る。マガジンは note の回遊導線だが、
        #   5つ作ってあるのに **196本が1本も入っていなかった**（編成リストは6月にできていたが
        #   手でクリックする前提だった）。公開の瞬間に入れないと、後から196本の手作業になる。
        #   publisher は記事情報の `- マガジン: A／B` 行を読んで /publish/ 画面で追加する。
        # ★2026-10-22 追加: **クレジット行**も公開前に決まっているべきこと。
        #   10-21 に検品してキューへ入れた4本が、**4本ともクレジット無しで公開された**
        #   （カレー/包丁/届いていなかった/白ねぎ。すべて CC BY-SA ＝表示義務あり）。
        #   サムネを `_verified.txt` に入れる作業と、本文にクレジットを書く作業が
        #   別々で、片方だけやっても誰も止めなかった。R16 は**公開後**に気づく検査なので遅い。
        #   表示義務は守らなければならないものなので、**キューのゲートで止める**。
        #   直す道具＝`python3 CDO/outputs/note_publisher/thumb_credit.py --apply <md>`
        _prov32 = {}
        _pp32 = os.path.join(thumbdir, "_provenance.json")
        if os.path.exists(_pp32):
            try:
                import json as _j32
                _prov32 = _j32.load(open(_pp32, encoding="utf-8"))
            except Exception:
                _prov32 = {}

        def _needs_credit32(_st):
            """表示義務があるか。CC0/PD は不要、ライセンス不明は判定しない（Falseを返す）。

            ★2026-11-28 追加: **オーナー自身が撮った写真も不要。**
              きっかけ＝涙巻きの記事に**オーナーの実写**を付けたら「クレジット行なし」と鳴った。
              `ops/use_my_photo.sh` は出典を `license: "owner own work"` / `backend: "owner"` で
              記録し、**「クレジット行は本文に入りません」と明記している**のに、
              この判定がそれを知らなかった。
              ⚠️**自分の写真に自分への表示義務は無い。** 鳴らすほうが誤り。
            """
            # ★2026-12-05 追加: **画像が手元に無いなら表示義務も無い。**
            #   きっかけ＝「すべて公開して」で36本をキューに入れたら、**16本が「クレジット行なし」で鳴った**。
            #   調べたら、`reject_thumb.py` が jpg を消したあとも **_provenance.json の行が残っていて**、
            #   「ライセンス表示義務のある画像を使っている」と判定されていた。
            #   実際には画像は1枚も無い（灯油を買う＝石油ストーブと同一画像で却下済み）。
            #   ★**使っていない画像に表示義務は無い。鳴らすほうが誤り**（オーナー実写のときと同じ型）。
            #   ⚠️根本は reject_thumb.py 側＝同日に provenance も消すように直した。
            #     この判定は、**過去に残ってしまった行**に対する守りとして残す。
            if not os.path.exists(os.path.join(thumbdir, _st + ".jpg")):
                return False
            _v = _prov32.get(_st)
            if not isinstance(_v, dict):
                return False
            if (_v.get("backend") or "").strip().lower() == "owner":
                return False
            _lic = (_v.get("license") or "").strip().lower()
            if not _lic:
                return False
            if ("cc0" in _lic or "public domain" in _lic or _lic.startswith("pd")
                    or "own work" in _lic):
                return False
            return True

        _undecided, _noimg, _nomag, _nocredit = [], [], [], []
        for _f in _q32:
            _st = os.path.basename(_f)[:-3]
            if _st not in verified and _st not in _approved32:
                (_noimg if _st in no_auto else _undecided).append(_st)
            try:
                _body32 = open(_f, encoding="utf-8").read()
                if not re.search(r"^-\s*マガジン:\s*\S", _body32, re.M):
                    _nomag.append(_st)
                if _needs_credit32(_st) and "（見出し画像：" not in _body32:
                    _nocredit.append(_st)
            except OSError:
                pass
        if _undecided or _noimg or _nomag or _nocredit:
            _msg = []
            if _undecided:
                _msg.append(f"**サムネ未確定 {len(_undecided)}本**({_undecided[0][:32]}…)")
            if _noimg:
                _msg.append(f"**無サムネのまま {len(_noimg)}本**({_noimg[0][:32]}…)"
                            "＝2026-09-23 の方針変更でサムネは全記事必須。"
                            "題材が合っていれば採用し、明らかな別物なら語を変えて取り直す")
            if _nomag:
                _msg.append(f"**マガジン指定なし {len(_nomag)}本**({_nomag[0][:32]}…)"
                            "＝記事情報に `- マガジン: 高岡の食／北陸の暮らし` の行を足す。"
                            "無いと**どのマガジンにも入らずに公開**され、後から手作業になる")
            if _nocredit:
                _msg.append(f"**クレジット行なし {len(_nocredit)}本**({_nocredit[0][:32]}…)"
                            "＝見出し画像に表示義務があるのに本文に書いていない。"
                            "`python3 CDO/outputs/note_publisher/thumb_credit.py --apply <md>` で入れる。"
                            "**10-21 はこのゲートが無くて4本が無クレジットで公開された**")
            # ★2026-09-23: 末尾の定型文が「あとから画像は付けられない」のままだった。
            #   これは同じ日に訂正した誤り（fix_header_images.sh で後から付けられる）。
            #   しかもマガジンだけ欠けている場合にもサムネの話が出ていた。
            #   **欠けているものに応じた一文**にする。後から直せることは、直せると書く。
            _tail = ("公開前に決めておけば、あとで手作業の回収をしなくて済む"
                     "（回収は ops/fix_header_images.sh / fix_tags.sh / fix_magazines.sh で可能だが、"
                     "**1本ずつブラウザを開く作業になる**）")
            add("R32 公開前の未確定", "BROKEN", "／".join(_msg) + " → " + _tail)
        else:
            add("R32 公開前の未確定", "OK",
                f"キュー {len(_q32)}本すべて、サムネ採用済み＋マガジン指定あり"
                + (f"（うち {len(_approved32 & {os.path.basename(_x)[:-3] for _x in _q32})}本は"
                   "**オーナー承認の無サムネ**＝_no_thumb_approved.tsv に理由を記録）"
                   if (_approved32 & {os.path.basename(_x)[:-3] for _x in _q32}) else ""))
except Exception as _e:
    add("R32 公開前の未確定", "STALE", f"判定不能: {type(_e).__name__} {str(_e)[:60]}")

# R27 サムネ検索語の登録漏れ: 新しい記事を書いたのに JP_QUERY へ題材語を登録し忘れていないか。
# 2026-09-20 実測: 09-20の2本を書いてサムネ依頼まで出したのに、fetcher の JP_QUERY に登録が無く
# **クラウドの取得が丸ごと空振り**した（成功 0 / 失敗 59）。しかもログの文言は「土地名を含むクエリが無い」で、
# 実際の原因（検索語が1本も無い）と食い違っていた。記事を書くたび人が手で登録する仕組みは必ず忘れる。
try:
    _fq = open(os.path.join(ROOT, "CDO/outputs/note_publisher/fetch_thumbnails_wikimedia.py"),
               encoding="utf-8").read()
    _keys = re.findall(r'^\s*\("([^"]+)",\s*[\["]', _fq, re.M)
    _thumbdir = os.path.join(ROOT, "CDO/outputs/note_publisher/thumbnails")
    _noauto = set()
    _na = os.path.join(_thumbdir, "_no_auto.txt")
    if os.path.exists(_na):
        _noauto = {l.strip() for l in open(_na, encoding="utf-8") if l.strip() and not l.startswith("#")}
    # ★2026-10-18: **オーナーの写真待ち**も対象外にする。検索語が無いのは登録漏れではなく、
    #   「自動では当たらないと分かったので止めた」という判断の結果（肉ケーキ9巡・ジンギスカン4巡）。
    #   ここを数えると、意図した状態が毎朝 BROKEN として鳴り続ける。
    _aw = os.path.join(_thumbdir, "_await_photo.txt")
    if os.path.exists(_aw):
        _noauto |= {l.strip() for l in open(_aw, encoding="utf-8") if l.strip() and not l.startswith("#")}
# ★2026-09-21 修正: ここは `os.path.getmtime()` で「直近1週間」を切っていたが、**mtime は記事の
#   属性ではなく checkout の属性**。コンテナは使い捨て(A7)なので clone した瞬間に全記事の mtime が
#   同じ「今」になり、**353本すべてが「直近1週間に書いた記事」として母数に入っていた**
#   （実測: 353本中331本はファイル名の日付では1週間より古い）。
#   R21 が同じ罠を避けて**ファイル名の日付**で切っているのに、ここだけ mtime のままだった。
#   日付は記事名に入っていて checkout で変わらないので、そちらで切る。
    _cut = (datetime.date.today() - datetime.timedelta(days=7)).isoformat()
    # 窓を直近1週間に絞ったぶん、**窓の外に溜まっている分は必ず数えて出す**。
    # そうしないと「母数を狭めて警報を消しただけ」になる（このリポジトリで繰り返している失敗）。
    _unreg, _old_unreg = [], []
    for _f in glob.glob(os.path.join(ROOT, "CMO/outputs/*_note記事_*.md")):
        _b = os.path.basename(_f)[:-3]
        if os.path.exists(os.path.join(_thumbdir, _b + ".jpg")) or _b in _noauto:
            continue                          # 取得済み／意図的な無サムネは対象外
        if not any(k in _b for k in _keys):
            (_unreg if _b[:10] >= _cut else _old_unreg).append(_b)
    _bl = (f"／**窓の外に {len(_old_unreg)}本の積み残し**（過去分・日次では鳴らさないが消えてはいない。"
           f"最古 {sorted(_old_unreg)[0][:26]}…）" if _old_unreg else "")
    if _unreg:
        add("R27 サムネ検索語の登録漏れ", "BROKEN",
            f"**JP_QUERY に検索語が無い記事が {len(_unreg)}本**({_unreg[0][:34]}…) → "
            "クラウドが取りに行けず空振りする。fetch_thumbnails_wikimedia.py の JP_QUERY に題材語を足す" + _bl)
    else:
        add("R27 サムネ検索語の登録漏れ", "OK",
            "直近1週間の未取得記事はすべて検索語が登録済み" + _bl)
except Exception as _e:
    add("R27 サムネ検索語の登録漏れ", "STALE", f"判定不能: {type(_e).__name__} {str(_e)[:60]}")

# R28 既公開とのフック重複: 新しい記事のタイトル/書き出しが、既公開のタイトルと同じ言い回しでないか。
# 2026-09-20 実測: 「弁当を忘れても、傘は忘れるな」で1本書いたが、**2026-07-28 に同じことわざの記事を
# 公開済み**だった（「富山では、弁当を忘れても傘を忘れるな。— 変わりやすい空と、虹の話」）。
# R26 はファイル名の題材トークン（置き傘 vs 富山の空）しか見ないので**すり抜ける**。
# 題材が違っても**フック（ことわざ・言い回し）が同じなら読者には同じ記事**なので、文字列で重なりを見る。
try:
    import json as _json28
    _reg28 = _json28.load(open(os.path.join(ROOT, "CDO/outputs/note_publisher/published_registry.json"),
                               encoding="utf-8"))
    # ★2026-12-05: **連載名の定型を比較から外す。**
    #   実害＝「レタスが、熱い皿の上で温まっていく。— 佐賀・シシリアンライス（お取り寄せ52）」が
    #   『ご飯の上に、層が四つある。— 石川・ハントンライス（お取り寄せ㊲）』と
    #   **「ンライスお取り寄」** で8文字一致して鳴った。重なっているのは
    #   **シシリア|ンライス と ハント|ンライス の末尾4文字＋連載名の頭4文字**で、
    #   料理名は別物、フックも別物。**公開ゲート（topic_conflict）を直接呼んで、通ることを確かめた**
    #   （ゲートが実際に止めたのは「ご飯の上」のほうで、そちらは題を変えて解消した）。
    #   ★★**「（お取り寄せNN）」は52本すべてが持つ定型**なので、比較に入れると
    #   **料理名の末尾が4文字重なるだけで必ず8文字一致する**＝この検査は連載が伸びるほど誤検知が増える。
    #   ⚠️2026-10-03 に同じ型（『おでんお取り寄せ』）が出たとき、記事側に
    #   「- R28: 意図した重複」と書く逃げ道を作ったが、**これは意図した重複ではなく検査の作り方の問題**で、
    #   毎回手で但し書きを書かせるのは筋が悪かった。定型を落とすほうが正しい。
    _series28 = lambda t: re.sub(r"[（(]お取り寄せ[^）)]*[）)]", "", t or "")
    _norm = lambda t: re.sub(r"[^\wぁ-んァ-ヶ一-龥]", "", re.sub(r"[はをがのにへとも、。・—\-—…]", "", _series28(t)))
    _ptitles = [(e.get("title", ""), _norm(e.get("title", ""))) for e in _reg28 if e.get("title")]
    _ptopics28 = {e.get("topic", "") for e in _reg28 if e.get("topic")}
    # ★2026-09-21: R27 と同じ理由で mtime をやめ、記事名の日付で切る（上の註を参照）。
    _cut28 = (datetime.date.today() - datetime.timedelta(days=7)).isoformat()
    # R27 と同じく、窓の外の分も数えて必ず出す（狭めて消しただけにしない）。
    _dups, _old_dups = [], []
    for _f in glob.glob(os.path.join(ROOT, "CMO/outputs/*_note記事_*.md")):
        _b = os.path.basename(_f)[:-3]
        _recent28 = _b[:10] >= _cut28
        _m = re.match(r"\d{4}-\d{2}-\d{2}_note記事_([^_]+)_", _b)
        if _m and _m.group(1) in _ptopics28:
            continue                       # 既公開＝R26/題材ゲートの担当
        _t = open(_f, encoding="utf-8").read()
        _ti = re.search(r"##\s*タイトル\s*\n```\n(.+?)\n```", _t, re.S)
        # ★2026-09-23: **公開済みの記事が自分自身と照合されて鳴っていた。**
        #   除外は台帳の `topic` だけを見ていたが、台帳側の topic は publisher の
        #   `_norm_title` を通っており、**カタカナの長音「ー」が落ちている**
        #   （実例: 「石油ストーブ」が台帳では「石油ストブ」）。
        #   そのためファイル名の題材と一致せず、公開直後の記事が「未公開」として
        #   自分のタイトルと重なる、と鳴った。**タイトルでも公開済みを判定する**。
        if _ti and _norm(_ti.group(1)) in {_pn for _, _pn in _ptitles}:
            continue
        # ★2026-10-03: シリーズ記事は**題材の語とシリーズ名が設計上そろう**。
        #   「おでんを、駄菓子屋で買う。— 静岡おでん（お取り寄せ②）」と
        #   「おでんに、味噌をかける。— 名古屋のおでん（お取り寄せ③）」で『おでんお取り寄せ』が重なった。
        #   これは**比較のために並べている**ので、重複ではなく意図。
        #   検査を緩めず、**記事側に理由を書いたときだけ**外す（後から誰が見ても意図が分かる形）。
        if "- R28: 意図した重複" in _t:
            continue
        _bo = re.search(r"##\s*本文\s*\n```\n(.+?)\n```", _t, re.S)
        _head = _norm((_ti.group(1) if _ti else "") + (_bo.group(1)[:120] if _bo else ""))
        for _pt, _pn in _ptitles:
            # 8文字以上の連続一致を探す（助詞・記号を落としたうえで）
            for _i in range(0, max(0, len(_pn) - 7)):
                _frag = _pn[_i:_i + 8]
                if _frag and _frag in _head:
                    (_dups if _recent28 else _old_dups).append((_b, _pt, _frag))
                    break
            else:
                continue
            break
    _bl28 = (f"／**窓の外に {len(_old_dups)}本**（過去分・日次では鳴らさないが消えてはいない。"
             f"例 {sorted(_old_dups)[0][0][:26]}…）" if _old_dups else "")
    if _dups:
        _b, _pt, _frag = _dups[0]
        add("R28 既公開とのフック重複", "BROKEN",
            f"**既公開と同じ言い回しの記事が {len(_dups)}本**: {_b[:30]}… が「{_frag}」で "
            f"『{_pt[:34]}…』と重なる → フックを変えるか題材を差し替える" + _bl28)
    else:
        add("R28 既公開とのフック重複", "OK",
            "直近1週間の未公開記事に既公開タイトルとの重なりなし" + _bl28)
except Exception as _e:
    add("R28 既公開とのフック重複", "STALE", f"判定不能: {type(_e).__name__} {str(_e)[:60]}")

# R29 英語ページのリンク切れ: 内部リンク先のファイルが実在するか。
# 2026-09-22 新設。英語ページは160枚を超え、記事を書くたびに「関連記事」を手で並べている。
# **存在しないページへのリンクは、踏んだ読者をそのまま失う**（North Star が海外読者なので直撃する）。
# 人が毎回目視する前提のものは必ず抜けるので機械に見張らせる。新設時点の実測は 0件。
try:
    _gd = os.path.join(ROOT, "apps/toyama-guide")
    _miss = []
    for _f in glob.glob(os.path.join(_gd, "*.html")):
        _t = open(_f, encoding="utf-8", errors="replace").read()
        for _h in set(re.findall(r'href="((?:en-|ja-|zh-|index)[^"#?]*\.html)"', _t)):
            if not os.path.exists(os.path.join(_gd, _h)):
                _miss.append(f"{os.path.basename(_f)}→{_h}")
    if _miss:
        add("R29 英語ページのリンク切れ", "BROKEN",
            f"**リンク切れ {len(_miss)}件**(例:{_miss[0]}) → 読者をそのまま失う。綴りかファイル名を直す")
    else:
        _n = len(glob.glob(os.path.join(_gd, "*.html")))
        add("R29 英語ページのリンク切れ", "OK", f"{_n}枚の内部リンクはすべて実在")
except Exception as _e:
    add("R29 英語ページのリンク切れ", "STALE", f"判定不能: {type(_e).__name__} {str(_e)[:60]}")

# R30 サムネの地名不一致: 採用したサムネのファイル名に、記事に出てこない他所の地名が入っていないか。
# 2026-09-22 実測: **高岡万葉線の記事に京都市電（明治村の保存車両）が使われていた**。
# 出典の埋め戻しが進んで初めて分かった＝それまで1年近く、誤ったサムネのまま公開されていた。
# fetcher 側の `_place_mismatch()` は**クエリ**が土地を名乗るかしか見ず、**取れてきたファイル名**は見ない。
# 英語の一般語（"tram streetcar japan city"）で引くと、日本の写真ではあるが別の土地のものが来る。
# 記事が土地を名乗っていなければ他所で撮った写真でも構わない（仏壇/神棚＝東京の博物館は可）ので、
# **記事名に出てこない地名がファイル名にある**ときだけ鳴らす。
try:
    # ★2026-09-21: 地名リストが**手で書いた31語**しかなく、**新潟・福井・福島・千葉が入っていなかった**。
    #   そのため採用中の次の4件を素通りさせていた（いずれも富山の記事なのに県外の写真）:
    #     消雪パイプ → Snow removal - **Yuzawa, Niigata**
    #     夕方のチャイム → **福井県越前市**の防災行政無線
    #     水力発電 → **秋元湖**（福島）の水力発電所
    #     おはぎ → Botamochi, **Katori-city**（千葉）
    #   思いついた地名を並べる作りは、思いつかなかった地名を永久に見逃す。
    #   **47都道府県を漏れなく（富山＝地元だけ除く）** 並べ、ローマ字も対で持つ。
    # ★2026-11-19: 地名の表を `ops/placenames.py` に移した（正本は1か所）。
    #   取得側（fetch_thumbnails_wikimedia.py）が**同じ判定を取得の時点で**するようになったので、
    #   **同じ表が2か所にあると、片方だけ育って食い違う**。
    #   2026-09-21 に「手で書いた31語しかなく新潟・福井・福島・千葉が抜けていた」失敗をしており、
    #   その再発は**表が増える側ではなく、増えたほうを見ていない側**で起きる。
    #   読み込めなければ**ここだけ従来どおりの内蔵リスト**に落ちる（検査が止まらないように）。
    try:
        import importlib.util as _ilu30
        _sp30 = _ilu30.spec_from_file_location("placenames", os.path.join(ROOT, "ops/placenames.py"))
        _PN30 = _ilu30.module_from_spec(_sp30)
        _sp30.loader.exec_module(_PN30)
        _PREF = _PN30.PREF_PAIRS
        _pl = _PN30.ALL_PLACES
    except Exception:
        _PREF = [
            ("北海道", "hokkaido"), ("青森", "aomori"), ("岩手", "iwate"), ("宮城", "miyagi"),
            ("秋田", "akita"), ("山形", "yamagata"), ("福島", "fukushima"), ("茨城", "ibaraki"),
            ("栃木", "tochigi"), ("群馬", "gunma"), ("埼玉", "saitama"), ("千葉", "chiba"),
            ("東京", "tokyo"), ("神奈川", "kanagawa"), ("新潟", "niigata"), ("石川", "ishikawa"),
            ("福井", "fukui"), ("山梨", "yamanashi"), ("長野", "nagano"), ("岐阜", "gifu"),
            ("静岡", "shizuoka"), ("愛知", "aichi"), ("三重", "mie"), ("滋賀", "shiga"),
            ("京都", "kyoto"), ("大阪", "osaka"), ("兵庫", "hyogo"), ("奈良", "nara"),
            ("和歌山", "wakayama"), ("鳥取", "tottori"), ("島根", "shimane"), ("岡山", "okayama"),
            ("広島", "hiroshima"), ("山口", "yamaguchi"), ("徳島", "tokushima"), ("香川", "kagawa"),
            ("愛媛", "ehime"), ("高知", "kochi"), ("福岡", "fukuoka"), ("佐賀", "saga"),
            ("長崎", "nagasaki"), ("熊本", "kumamoto"), ("大分", "oita"), ("宮崎", "miyazaki"),
            ("鹿児島", "kagoshima"), ("沖縄", "okinawa"),
        ]   # ※富山は地元なので入れない
        _pl = [x for pair in _PREF for x in pair] + [
            "kobe", "kanazawa", "nagoya", "kamakura", "sendai", "yokohama", "nikko", "hakone",
            "meiji-mura", "harajuku", "yuzawa", "katori", "echizen", "yokosuka", "神戸", "金沢",
            "名古屋", "鎌倉", "横浜", "日光", "箱根", "原宿", "湯沢", "香取", "越前", "江戸東京",
            "横須賀", "大山千枚田", "鳴門", "naruto", "只見", "tadami",
        ]
    import json as _json30
    _pv = _json30.load(open(os.path.join(ROOT, "CDO/outputs/note_publisher/thumbnails/_provenance.json"),
                            encoding="utf-8"))
    _bad30 = []
    for _st in verified:
        _v = _pv.get(_st)
        if not isinstance(_v, dict):
            continue
        _f = (_v.get("file") or "").lower()
        if not _f:
            continue
        _found = [x for x in _pl if x in _f]
        # 記事名（または本文末のクレジット行）にその地名が出ていれば、開示済みとみなす
        if _found and not any(x in _st for x in _found):
            _md = os.path.join(ROOT, "CMO/outputs", _st + ".md")
            _body = open(_md, encoding="utf-8").read() if os.path.exists(_md) else ""
            # 開示のされ方は2通りある。地名をそのまま書く場合と、
            # **「※撮影地は県外」のように地名を出さずに断る**場合。
            # 地名の文字列しか探さないと後者を見落として**開示済みの記事を3件も鳴らした**
            # （消雪パイプ=「※撮影地は新潟」／さつまいも=「※撮影地は県外」／おはぎ=「撮影地は富山県外」）。
            # 要件は「県外だと読者に分かるか」なので、断り書きも開示として数える。
            # ★2026-11-13: ここに**取りこぼし**があった。_pl は (漢字, ローマ字) の対を
            #   平らにして作るので**対の相手が分からなくなる**。ファイル名は英語なので
            #   ローマ字側（nagano）で一致するのに、**日本語の本文は漢字（長野）で書く**ため、
            #   `"nagano" in _body` は永久に偽になる。
            #   実例＝おやき（File:Nozawana-Oyaki-**Nagano**.JPG／本文に「長野」が14回）。
            #   しかも _body を小文字化していないので、英語要約の "Nagano" とも一致しない。
            #   **ちゃんと開示している記事が BROKEN になる**＝検査が嘘をつく側の失敗。
            #   ※いま鳴っているのは1件だが、これは**お取り寄せシリーズの構造**＝
            #     記事名に県名が入らない料理（おやき・焼きまんじゅう・甲府鳥もつ煮…）で
            #     ローマ字のファイル名を引くたびに再発する。だから個別ではなく共通側を直す。
            _pair = {}
            for _k, _r in _PREF:
                _pair.setdefault(_k, set()).add(_r)
                _pair.setdefault(_r, set()).add(_k)
            _lb = _body.lower()
            _disclosed = (
                any(x in _body or x in _lb for x in _found)
                or any(_q in _body or _q.lower() in _lb
                       for x in _found for _q in _pair.get(x, ()))
                or "撮影地" in _body
            )
            if not _disclosed:
                _bad30.append((_st, _v.get("file"), _found[0]))
    if _bad30:
        _st, _f, _p = _bad30[0]
        add("R30 サムネの地名不一致", "BROKEN",
            f"**記事に無い地名のサムネ {len(_bad30)}件**: {_st[:30]}… に「{_p}」の写真"
            f"（{str(_f)[:40]}） → 別の土地の写真を使っていないか確認する")
    else:
        add("R30 サムネの地名不一致", "OK",
            f"採用 {len(verified)}件のうち、記事に出てこない地名を含むファイル名はなし")
except Exception as _e:
    add("R30 サムネの地名不一致", "STALE", f"判定不能: {type(_e).__name__} {str(_e)[:60]}")

# R3 英語SEO: en-*.html 総数
cnt = len(glob.glob(os.path.join(ROOT, "apps/toyama-guide/en-*.html")))
add("R3 英語SEO", "OK" if cnt >= 100 else "STALE", f"en-*.html {cnt}枚")

# R4 クロスポスト: **作った素材の鮮度ではなく、実際に配信された本数**を見る。
# ★2026-09-23 に作り直した。旧実装は crosspost テンプレの更新日だけを見て「更新 2.8日前 ✅」を
#   出していたが、その裏で **Reddit の下書き250本が118日間、1本も投稿されていなかった**。
#   素材が新しいことは配信の証拠にならない。緑の検査が「大丈夫」の意味で読まれ、
#   到達側が止まっていることを4か月隠していた。
#   → 生成を数えるのをやめ、**未配信の滞留本数と、最古の素材が何日前か**を出す。
_rd_dir = os.path.join(ROOT, "EN/outputs/reddit")
_rd = sorted(glob.glob(os.path.join(_rd_dir, "*.md")))
_rd_log = os.path.join(ROOT, "ops/logs/reddit_posted.tsv")
_rd_posted = 0
if os.path.exists(_rd_log):
    _rd_posted = len([l for l in open(_rd_log, encoding="utf-8")
                      if l.strip() and not l.startswith("#")])
if not _rd:
    add("R4 クロスポスト配信", "STALE", "Reddit 素材が1本も無い＝判定不能")
elif _rd_posted == 0:
    _oldest = os.path.basename(_rd[0])[:10]
    try:
        _age_d = (datetime.date.today() - datetime.date.fromisoformat(_oldest)).days
        _agetxt = f"最古の素材は **{_age_d}日前**（{_oldest}）"
    except Exception:
        _agetxt = f"最古の素材 {_oldest}"
    add("R4 クロスポスト配信", "BROKEN",
        f"**Reddit 配信実績ゼロ**（記録0行）／素材 {len(_rd)}本が未投稿で滞留。{_agetxt}"
        " → 素材があることは届いたことではない。owner が投稿するか、投稿導線を作る")
else:
    add("R4 クロスポスト配信", "OK",
        f"Reddit 配信 {_rd_posted}件／素材 {len(_rd)}本（未投稿 {len(_rd) - _rd_posted}本）")

# R5 note→X 自動投稿: x_posted.tsv の行数（★実行の一次証拠）
xp = os.path.join(ROOT, "ops/logs/x_posted.tsv")
if os.path.exists(xp) and os.path.getsize(xp) > 0:
    with open(xp, encoding="utf-8") as f: rows = sum(1 for _ in f)
    add("R5 note→X投稿", "OK", f"投稿記録 {rows}件")
else:
    add("R5 note→X投稿", "BLOCKED", "実行ゼロ。前提=owner の X API Free tierキー(環境変数)が未投入")

# R6 コメント自動返信: replies.tsv の POSTED ＋ 過去記事の全件棚卸し進捗
rp = os.path.join(ROOT, "ops/comments/replies.tsv")
posted = 0
if os.path.exists(rp):
    posted = sum(1 for l in open(rp, encoding="utf-8") if "\tPOSTED\t" in l)
pend = os.path.join(ROOT, "ops/comments/pending.tsv")
pend_rows = (sum(1 for _ in open(pend, encoding="utf-8")) - 1) if os.path.exists(pend) else 0
# backlog sweep 進捗（backlog_targets.tsv の swept=YES 割合）
bt = os.path.join(ROOT, "ops/comments/backlog_targets.tsv")
sweep_total = sweep_done = 0
if os.path.exists(bt):
    rows = [l for l in open(bt, encoding="utf-8").read().splitlines()[1:] if l.strip()]
    sweep_total = len(rows)
    sweep_done = sum(1 for l in rows if "\tYES\t" in l)
# _sweep.tsv = fetch_note_comments.py が実際に巡回した記事の記録（cowork の日次に組み込み済）。
# backlog_targets.tsv の手書きYESより、こちらが「本当に巡回したか」の一次証拠になる。
sw = os.path.join(ROOT, "ops/comments/_sweep.tsv")
sweep_actual = (sum(1 for _ in open(sw, encoding="utf-8")) - 1) if os.path.exists(sw) else 0
sweep_note = (f"／過去記事棚卸し {sweep_done}/{sweep_total}" if sweep_total else "") + \
             f"／実巡回 {sweep_actual}本"
# ★2026-12-13 オーナー「コメントあった記事に返信してますか？」: 投稿済みが1件でもあると OK になり、
#   **12-13 の2件が READY のまま出ていない**ことに気づけなかった（id の頭の api_ で照合に失敗していた）。
#   READY のまま2日以上たった返信／照合できない id の形が残っていれば BROKEN にする。
_r6_stuck = []
try:
    import csv as _c6, datetime as _d6
    for _r in _c6.DictReader(open(os.path.join(ROOT, "ops/comments/replies.tsv"), encoding="utf-8"), delimiter="\t"):
        if _r.get("status") == "READY":
            _age = (_d6.date.today() - _d6.date.fromisoformat((_r.get("updated_at") or "")[:10] or "2000-01-01")).days
            if _age >= 2 or (_r.get("comment_id") or "").startswith(("api_", "ntf_")):
                _r6_stuck.append(f"{_r.get('comment_id')}（{_age}日）")
        # ★2026-12-18: 自動返信は決まり文句を出さず HOLD-personal で夜の便に渡す。1日たっても書いていなければ詰まり。
        if (_r.get("status") or "").startswith("HOLD-") and _r.get("status") != "HOLD-spam":
            _age = (_d6.date.today() - _d6.date.fromisoformat((_r.get("updated_at") or "")[:10] or "2000-01-01")).days
            if _age >= 1:
                _r6_stuck.append(f"{_r.get('comment_id')}（{_r.get('status')}・{_age}日・個別の返信を書く）")
except Exception:
    pass
# ★2026-12-17: コメント数の増えた記事（Actions が出す OPEN）を2日以上開けていなければ、それも詰まり。
try:
    import datetime as _d6b
    for _l in open(os.path.join(ROOT, "ops/comments/new_comment_targets.tsv"), encoding="utf-8").read().splitlines()[1:]:
        _c = _l.split("\t")
        if len(_c) >= 6 and _c[5] == "OPEN":
            _age = (_d6b.date.today() - _d6b.date.fromisoformat(_c[4])).days
            if _age >= 2:
                _r6_stuck.append(f"{_c[0]}（コメント数が増えたのに{_age}日開いていない）")
except Exception:
    pass
if _r6_stuck:
    add("R6 コメント返信", "BROKEN", f"**返信が出ていないコメント {len(_r6_stuck)}件**: {' / '.join(_r6_stuck[:4])}"
        " → post_comment_replies.py のログを見る（id の形・同じ記事は1日1件の制限）")
elif posted > 0:
    add("R6 コメント返信", "OK", f"投稿済 {posted}件{sweep_note}")
elif pend_rows > 0:
    add("R6 コメント返信", "BROKEN", f"pending {pend_rows}件あるのに投稿0{sweep_note}")
elif sweep_actual > 0:
    # 巡回は動いているがコメントが1件も無い＝「仕組みが動いていない」ではなく「コメントが無い」。
    # この2つを混同すると、実績ゼロの理由を誤診する（過去に BLOCKED 表示で6日放置した）。
    # ★2026-09-16: **被覆を見ずに OK を出していた**。実測は 115/202 本＝56%で、
    # **87本は一度も巡回していない**。その状態で「コメント0件＝返信対象なし」と言うのは、
    # 見ていない範囲まで「無い」と断言していることになる（このリポジトリで繰り返している失敗）。
    # 公開記事の何％を見たのかを必ず出し、8割未満なら OK を出さず STALE にする。
    _regp6 = os.path.join(ROOT, "CDO/outputs/note_publisher/published_registry.json")
    _pub_urls = set()
    try:
        import json as _j6
        def _w6(o):
            if isinstance(o, dict):
                if isinstance(o.get("url"), str):
                    _pub_urls.add(o["url"])
                for v in o.values():
                    _w6(v)
            elif isinstance(o, list):
                for v in o:
                    _w6(v)
        _w6(_j6.load(open(_regp6, encoding="utf-8")))
    except Exception:
        pass
    _swept_urls = set()
    try:
        for _l in open(sw, encoding="utf-8").read().splitlines()[1:]:
            if _l.strip():
                _swept_urls.add(_l.split("\t")[0])
    except Exception:
        pass
    _cov = (len(_swept_urls & _pub_urls) * 100 // len(_pub_urls)) if _pub_urls else 0
    _unswept = len(_pub_urls - _swept_urls)
    _cnote = (f"（公開 {len(_pub_urls)}本中 **{len(_swept_urls & _pub_urls)}本を巡回＝{_cov}%**"
              f" ／ **未巡回 {_unswept}本**）")
    if _pub_urls and _cov < 80:
        add("R6 コメント返信", "STALE",
            f"巡回した範囲ではコメント0件だが、**被覆が足りない**{_cnote}"
            f"{sweep_note} → --backlog を回して全件を見るまで「コメントは無い」と言えない")
    else:
        add("R6 コメント返信", "OK",
            f"収集は稼働中でコメント0件＝返信対象なし{_cnote}{sweep_note}")
else:
    add("R6 コメント返信", "BLOCKED",
        f"pending空・**実巡回0本**{sweep_note}。取得スクリプト(fetch_note_comments.py)は"
        "cowork日次(ops/cowork_run.sh)に組込み済 → 次回のcowork実行で巡回数が入るはず")

# R10 有料フッター差し込みの健全性: 「結果行なし」誤失敗のコード修正が入っているか
paidscript = os.path.join(ROOT, "CDO/outputs/note_footer/append_paid_footer.py")
if os.path.exists(paidscript):
    src = open(paidscript, encoding="utf-8").read()
    fixed = "対象なし＝すべて処理済み・正常" in src  # 対象0本でも結果行を出す修正の目印
    if fixed:
        add("R10 有料フッター差込", "OK",
            "『結果行なし』誤失敗の根本修正を反映済み(対象0本でも結果行を出す・検証済)。※新記事へ付与は要manifest再生成＋有人--apply検証")
    else:
        add("R10 有料フッター差込", "BROKEN", "append_paid_footer.py に結果行修正が入っていない")

# R2d フォールバック汚染: 同じ画像が複数記事に配られていたら「記事固有のサムネ」ではない。
# 実測(2026-09-06 CQO)=318枚中ユニーク176種、うち1枚の汎用画像が71ファイルに配られており、
# 「jpgが在る＝サムネ有り」という被覆を水増ししていた。3記事以上で共有＝フォールバックとみなす。
import hashlib as _hl
from collections import defaultdict as _dd
_groups = _dd(list)
for _f in glob.glob(os.path.join(thumbdir, "*.jpg")):
    try:
        _groups[_hl.md5(open(_f, "rb").read()).hexdigest()].append(os.path.basename(_f)[:-4])
    except OSError:
        pass
# _verified 掲載分は「code目視verifyのうえで意図的に同じ実写を流用した」もの(例:夏野菜かご/高岡大仏)。
# これは事故ではないので汚染から除外する＝R2dは「無意識に配られた汎用画像」だけを検知する。
# 判定基準の見直し(2026-09-07): 「3記事以上で同一」は**同一題材の重複ドラフト**（例: ころ柿が2本＋干し柿、
# 魚津の蜃気楼が2本）にも当たってしまい、常時STALEになって検知が形骸化する。
# 本当に捕まえたいのは「無関係な題材に1枚が広く配られる」＝汎用フォールバック（実測59〜71ファイル）なので、
# **_verified を除いた実質の共有数が4以上**のときだけ異常とする。3件は明細だけ出して警告にしない。
# ★2026-09-22 追加: **_verified を「意図的な流用」と決めつけて検知から外していたのが穴だった**。
# 実際、おとぎの森公園2本が**埼玉の道満グリーンパーク**、富山ブラック2本が**澄んだスープのラーメン**を
# 共有しており、どちらも verified で、どちらも主題と合っていなかった（2026-09-22 に取り消し）。
# 「verifyしたから意図的なはず」は成り立たない。**verified 同士の共有は黙って除外せず、必ず明細に出す**。
# ★2026-09-23 追加: この「採用済みどうしの共有」は**毎回同じ7組を出し続けていた**。
# 中身を見たら7組とも**同一題材の別記事**（かき氷×2／蚊取り線香×2／鮎×2／高岡コロッケ×3／
# 花火×2／高岡大仏と高岡の街歩き／そば×2）で、意図的な流用だった。
# 直せないもの・直す必要のないものを毎日出し続けると、**本当に新しく現れた共有がその中に埋もれる**
# （R2 で公開済みを対象から外したのと同じ理由）。
# そこで **判断を1回だけ記録する台帳** `_shared_ok.tsv` を置き、そこに md5 がある組は数から外す。
# 台帳に無い組＝**まだ誰も見ていない共有**だけを出す。台帳は `_rejected_hashes.tsv` と同じ作法。
_sok_path = os.path.join(thumbdir, "_shared_ok.tsv")
_shared_ok = set()
if os.path.exists(_sok_path):
    for _l in open(_sok_path, encoding="utf-8"):
        _l = _l.strip()
        if _l and not _l.startswith("#"):
            _shared_ok.add(_l.split("\t")[0].strip())
_ver_shared_all = [(_h, sorted(st for st in v if st in verified))
                   for _h, v in _groups.items() if sum(1 for st in v if st in verified) >= 2]
_ver_shared = [g for _h, g in _ver_shared_all if _h not in _shared_ok]
_ver_shared_known = [g for _h, g in _ver_shared_all if _h in _shared_ok]
# ★2026-09-19 修正: 09-22 の「verified も明細に出す」対応は **報告文だけ** を直していて、
# 警報そのものは依然 verified を取り除いた数で数えていた（下の _shared が st not in verified）。
# そのため **1枚が5記事に配られていても、5本とも verified なら実質0本と数えられて ✅ が出ていた**。
# 実測(2026-09-19): 夏野菜のかご1枚が5記事（畑/家庭菜園/とうもろこし/トマト/無人販売所）に、
# 海沿いの道1枚が5記事（蜃気楼2本/魚の宝庫/海水浴/有料note）に付いていたのに OK だった。
# **配布数はverifiedを含めた全体で数える**。verified かどうかは重大度の判断にだけ使う。
_all_groups = [v for v in _groups.values() if len(v) >= 3]
_wide = [v for v in _all_groups if len(v) >= 4]                      # 4記事以上に同じ画像
_wide_used = [v for v in _wide if sum(1 for st in v if st in verified) >= 2]  # うち実際に見出しに出る
_minor = sum(1 for v in _all_groups if len(v) == 3)
_vs_note = ""
if _ver_shared:
    _vs_note = (f"／**採用済みどうしで同じ画像を共有 {len(_ver_shared)}組が未監査**"
                f"(例: {_ver_shared[0][0][:26]}…) ＝意図的な流用か、同じ誤サムネが2本に付いているかを見て、"
                f"問題なければ md5 を thumbnails/_shared_ok.tsv に記録する")
elif _ver_shared_known:
    _vs_note = f"／採用済みどうしの共有 {len(_ver_shared_known)}組はすべて監査済み(_shared_ok.tsv・同一題材の流用)"
if _wide_used:
    _ex = sorted(_wide_used, key=len, reverse=True)[0]
    add("R2d フォールバック汚染", "BROKEN",
        f"**1枚の画像が4記事以上の見出しに出ている {len(_wide_used)}組**"
        f"（最大 {len(_ex)}本: {sorted(_ex)[0][:34]}… ほか）"
        f" → 記事固有のサムネになっていない。_verified から外して個別に取り直す" + _vs_note)
elif _wide:
    add("R2d フォールバック汚染", "STALE",
        f"1枚を4記事以上で共有 {len(_wide)}組（いずれも未採用なので公開には出ない）"
        + _vs_note)
else:
    add("R2d フォールバック汚染", "OK",
        f"ユニーク画像 {len(_groups)}種／汎用配布(4本以上)なし"
        + (f"（3記事で共有 {_minor}組）" if _minor else "") + _vs_note)

# R31 中身で落とした画像の残留: REJECTED_FILES は **これから引く候補** をファイル名で弾くだけで、
# すでに thumbnails/ に落ちたコピーには効かない。実際、Marshall のビール缶は 2026-09-22 に
# REJECTED_FILES へ入れたのに、別記事(枝豆)の見出し画像としては 2026-09-19 まで残っていた。
# 出典が旧形式(文字列のみ)の 93件は元のファイル名が分からないので、**md5 でしか止められない**。
_rej_path = os.path.join(thumbdir, "_rejected_hashes.tsv")
_rej, _rej_scope = {}, {}
if os.path.exists(_rej_path):
    for _l in open(_rej_path, encoding="utf-8"):
        _l = _l.strip()
        if not _l or _l.startswith("#"):
            continue
        _cols = _l.split("\t")
        _h = _cols[0].strip()
        _why = _cols[1].strip() if len(_cols) > 1 else ""
        # 3列目 `only:<stem>[,<stem>]` ＝ **その記事だけ**で不可（2026-09-24 追加）。
        # 却下理由は記事ごとに違う（「いちじくにススキ」は、ススキが正解の記事には当てはまらない）。
        _scope = _cols[2].strip() if len(_cols) > 2 else ""
        _rej[_h] = _why
        if _scope.startswith("only:"):
            _rej_scope[_h] = {_x.strip() for _x in _scope[5:].split(",") if _x.strip()}
_left_used, _left_pool = [], []
for _h, _stems in _groups.items():
    if _h not in _rej:
        continue
    for _st in _stems:
        # その記事だけで不可の指定なら、指定された記事以外は問題にしない
        _sc = _rej_scope.get(_h)
        if _sc is not None and _st not in _sc:
            continue
        (_left_used if _st in verified else _left_pool).append(_st)
if _left_used:
    # 例に出す stem と、その stem 自身の理由を対にする。
    # ★最初の実装は「_rej のうち最初に見つかったハッシュの理由」を出しており、
    #   例に挙げた記事とは無関係の理由が並んでいた（メッセージだけが嘘になる型）。
    _ex_st = sorted(_left_used)[0]
    _ex_why = ""
    for _h, _stems in _groups.items():
        if _ex_st in _stems and _h in _rej:
            _ex_why = _rej[_h]
            break
    add("R31 中身で落とした画像の残留", "BROKEN",
        f"**落としたはずの画像が {len(_left_used)}本の見出しに出たままになっている**"
        f"(例: {_ex_st[:34]}…／理由: {_ex_why[:40]}…)"
        f" → _verified.txt から外し、jpg を消して取り直す"
        + (f"／未採用プールにも {len(_left_pool)}本" if _left_pool else ""))
elif _left_pool:
    # ★2026-09-23 追記: これは「公開には出ないから無害」ではない。
    # fetch_thumbnails_wikimedia.py は `if out.exists(): continue` で**jpgが在る記事を飛ばす**ので、
    # 落とした画像がそこに残っている限り、その記事は**二度と取り直されない**＝枠を塞いでいる。
    # 取り直したい記事は、jpg を消してから Action を起こすこと（消せば次のrunで対象に入る）。
    add("R31 中身で落とした画像の残留", "STALE",
        f"未採用プールに {len(_left_pool)}本残っている。見出しには出ないが、"
        f"**jpgが在る記事は取得側が飛ばす**ので取り直しの枠を塞いでいる"
        f"（取り直すなら jpg を消してから Action を起こす）")
else:
    add("R31 中身で落とした画像の残留", "OK",
        f"md5で落とした {len(_rej)}枚はどの記事にも付いていない")

# R2b サムネが実際に「使われる」か: publish は _verified.txt 掲載分しか見出し画像に使わない
# (CQO指摘D2)。jpgが在るだけでは無サムネ公開になるため、被覆を別要件で可視化する。
# ★2026-09-21: **意図的に落としたものを「登録漏れ」として鳴らしていた**。
#   栗ご飯（他県の駅弁）と有料noteの大仏（高岡大仏ではない）は目視で見て外した jpg なのに、
#   「jpg があるのに _verified に無い＝登録し忘れ」と毎回出ていた。
#   _no_auto と同じく、**中身(md5)で落としたものは対象外**にする。
#   落とした理由が残っているのに催促が続くと、本当の登録漏れが埋もれる。
_rejhash = set()
for _h, _stems in _groups.items():
    if _h in _rej:
        _rejhash.update(_stems)
unverified = [os.path.basename(f)[:-3] for f in recent_arts
              if os.path.exists(os.path.join(thumbdir, os.path.basename(f)[:-3] + ".jpg"))
              and os.path.basename(f)[:-3] not in verified
              and os.path.basename(f)[:-3] not in _rejhash]
if not recent_arts:
    add("R2b サムネ採用可否", "OK", "直近21日の対象記事なし")
elif unverified:
    add("R2b サムネ採用可否", "STALE",
        f"jpg有だが_verified未登録 {len(unverified)}本(例:{unverified[0][:24]}…)"
        " → codeが目視verifyして _verified.txt に追記（未登録だとpublishが使わない）")
else:
    # 「直近はOK」だけだと全体の未登録が見えない（CQO指摘・中4）。全件の被覆も必ず数字で出す。
    _all_jpg = len(glob.glob(os.path.join(thumbdir, "*.jpg")))
    add("R2b サムネ採用可否", "OK",
        f"直近のjpg有記事はすべて_verified登録済（全体: jpg {_all_jpg}枚 / _verified {len(verified)}件"
        f" ＝ 未登録 {max(0, _all_jpg - len(verified))}枚は公開時に見出し画像として使われない）")

# R2c 無サムネ確定の順守: _no_auto の記事に jpg が在ってはならない
# (残っているとpublisher経路が拾い、誤サムネのまま公開されうる。実際3回発生)
stray = [t for t in no_auto if os.path.exists(os.path.join(thumbdir, t + ".jpg"))]
if stray:
    add("R2c 無サムネ順守", "BROKEN",
        f"_no_auto なのにjpgが存在 {len(stray)}本({stray[0][:30]}…) → 削除する(誤サムネ公開の危険)")
else:
    add("R2c 無サムネ順守", "OK", f"_no_auto {len(no_auto)}本すべてjpg無し")

# R11 sitemap 鮮度: toyama-guide の全 en ページが sitemap に載っているか
sm = os.path.join(ROOT, "apps/ai-agency-hp/sitemap.xml")
guide = os.path.join(ROOT, "apps/toyama-guide")
if os.path.exists(sm) and os.path.isdir(guide):
    smtext = open(sm, encoding="utf-8").read()
    en_pages = [os.path.basename(f) for f in glob.glob(os.path.join(guide, "en-*.html"))]
    # 変数名は R2 の missing と分ける。同名だと R2 と R11 の間に処理を足したときに
    # 静かに壊れる（CQO軽2）。R2 側は add() 済みなので今は害が無いだけ。
    _sm_missing = [p for p in en_pages if f"/toyama/{p}" not in smtext]
    if not _sm_missing:
        add("R11 sitemap鮮度", "OK", f"toyama en {len(en_pages)}枚すべて sitemap 掲載")
    else:
        add("R11 sitemap鮮度", "STALE",
            f"sitemap未掲載 {len(_sm_missing)}枚(例:{_sm_missing[0]})→ python3 apps/toyama-guide/gen_sitemap.py")

# R12 ops ID衝突: 同じIDが複数の場所に在ると、process_inbox.py done <id> が取り違える／
# processed への move が過去の完了記録を黙って上書きする。
# 2026-09-07 拡張(CQO指摘・高4): 当初は inbox×outbox だけを見ていたが、実際の次の事故は
# **inbox×processed** で起きた。監視要件を「事故の再現形」で書くと次の変奏を取り逃す。
# 本来の要件は「IDは inbox / outbox / processed を通じて一意」なので、そう書き直す。
def _ops_ids(sub):
    out = {}
    for f in glob.glob(os.path.join(ROOT, f"ops/{sub}/*.yaml")):
        parts = os.path.basename(f).split("_")
        if len(parts) >= 2:
            out.setdefault(parts[0] + "_" + parts[1], []).append(sub)
    return out
_seen = {}
for _sub in ("inbox", "outbox", "processed"):
    for _i, _where in _ops_ids(_sub).items():
        _seen.setdefault(_i, []).extend(_where)
# 実害があるのは次の2つだけ。ID文字列が processed の古い相方と一致するだけでは事故らない
# （ファイル名が `<id>_code_cowork` と `<id>_cowork_code` で違うため move は上書きしない）ので、
# それを BROKEN にすると常時赤くなって検知が形骸化する（R2dで学んだのと同じ失敗）。
#   (a) 未処理(inbox+outbox)に同じIDが2件以上 → `done <id>` がどちらを閉じるか分からない（実際に2回発生）
#   (b) 未処理のファイル名が processed に既に在る → move が過去の完了記録を黙って上書きする（実際に発生）
_active_ids = {}
for _sub in ("inbox", "outbox"):
    for _f in glob.glob(os.path.join(ROOT, f"ops/{_sub}/*.yaml")):
        _parts = os.path.basename(_f).split("_")
        if len(_parts) >= 2:
            _active_ids.setdefault(_parts[0] + "_" + _parts[1], []).append(os.path.basename(_f))
_ambiguous = sorted(i for i, fs in _active_ids.items() if len(fs) > 1)
_overwrite = sorted(n for fs in _active_ids.values() for n in fs
                    if os.path.exists(os.path.join(ROOT, "ops/processed", n)))
_clash = _ambiguous + _overwrite
if _clash:
    add("R12 ops ID衝突", "BROKEN",
        f"未処理で取り違え {len(_ambiguous)}件 / processed上書きの恐れ {len(_overwrite)}件"
        f"（例:{_clash[0]}）→ IDを振り直すこと")
else:
    add("R12 ops ID衝突", "OK",
        f"未処理 {len(_active_ids)}件はID一意、かつ processed と同名なし（上書き事故なし）")

# R14 字数メタの実測一致: 記事メタの「文字数」をその場で数えていたため、2日で基準が変わっていた
# （改行込み/改行除きで約30字ずれ、公開済みの記事は目標値2000のまま実測1475だった）。
# 正本を body_stats.body_len()（＝copy_body.py と同じ len(body)）に統一し、毎点検で一致を確認する。
try:
    import importlib.util as _ilu
    _bs_path = os.path.join(ROOT, "CDO/outputs/note_publisher/body_stats.py")
    _spec = _ilu.spec_from_file_location("body_stats", _bs_path)
    _bs = _ilu.module_from_spec(_spec); _spec.loader.exec_module(_bs)
    _mismatch = []
    for _f in recent_arts:
        _t = open(_f, encoding="utf-8").read()
        _a, _m = _bs.body_len(_t), _bs.meta_len(_t)
        if _a is not None and _m is not None and _a != _m:
            _mismatch.append(os.path.basename(_f))
    if _mismatch:
        add("R14 字数メタの実測一致", "STALE",
            f"メタと実測が不一致 {len(_mismatch)}本(例:{_mismatch[0][:24]}…) → "
            "`python3 CDO/outputs/note_publisher/body_stats.py --sync <md>` で同期")
    else:
        add("R14 字数メタの実測一致", "OK", f"直近{len(recent_arts)}本すべて メタ＝実測(len(body)基準)")
except Exception as _e:
    add("R14 字数メタの実測一致", "STALE", f"判定不能: {type(_e).__name__} {str(_e)[:60]}")

# R19 A4自己申告の一貫性: 同じファイルの中で「事実検証ノート」と「記事情報」の A4 欄が
# 食い違っていないか。2026-09-14 に、検証ノート側だけ実態に直して**記事情報側は断定形のまま**
# 残す、という状態が2本で起きた（CQO重大3）。A4欄は「次に書く人」と「点検」が最初に読む欄なので、
# 同じファイルに真の自己申告と偽の自己申告が同居しているのが最も危険。
# 判定: 本文中にクレジット行（＝撮影者名などの固有名詞が入る）があるのに、記事情報の A4 行が
# 「〜なし」で終わる断定形だけなら BROKEN。留保（ただし/クレジット/表示義務）があれば OK。
try:
    _bad19 = []
    for _f in recent_arts:
        _t = open(_f, encoding="utf-8").read()
        _has_credit = "（見出し画像：" in _t
        _m19 = re.search(r"^- A4[:：](.*)$", _t, re.M)
        if not _has_credit or not _m19:
            continue
        _a4 = _m19.group(1)
        if not re.search(r"ただし|クレジット|表示義務|本文には", _a4):
            _bad19.append(os.path.basename(_f)[:-3])
    if not recent_arts:
        add("R19 A4自己申告の一貫性", "STALE", "直近21日の対象記事なし＝未検査")
    elif _bad19:
        add("R19 A4自己申告の一貫性", "BROKEN",
            f"クレジット行があるのに 記事情報のA4欄が『〜なし』の断定のまま {len(_bad19)}本"
            f"(例:{_bad19[0][:30]}…) → 検証ノートと同じ文言に揃える")
    else:
        add("R19 A4自己申告の一貫性", "OK",
            f"直近{len(recent_arts)}本: クレジット行のある記事のA4欄はすべて留保付き")
except Exception as _e:
    add("R19 A4自己申告の一貫性", "STALE", f"判定不能: {type(_e).__name__} {str(_e)[:60]}")

# R15 題材トークンの有無: 重複ゲート(topic_conflict)はタイトルから抽出した「題材トークン」で判定するが、
# 純ひらがなの主題語（例:「ぎんなん」）は「漢字を含む or 3字以上カタカナ」条件で落ち、
# トークンが長い句だけになって**重複判定に一切現れない**（CQO指摘・中1）。
# 実測: 「ぎんなん：街路樹に実る、拾って食べるもの」→ {街路樹に実る, 拾って食べる} だけだった。
# 短い題材語が1つも出ない記事を検知し、TOPIC_SYNONYMS への登録を促す。
try:
    import re as _re
    _pub = open(os.path.join(ROOT, "CDO/outputs/note_publisher/publish_to_note.py"), encoding="utf-8").read()
    _ns = {"re": _re}
    exec(_pub[_pub.index("TOPIC_STOPWORDS = {"):_pub.index("def topic_conflict(")], _ns)
    # ファイル名は `YYYY-MM-DD_note記事_<主題>_<サブタイトル>` の形＝<主題>が著者の宣言した題材語。
    # その主題語がトークン化されない（＝重複判定に現れない）ものだけを拾う。
    # 長さで足切りすると28/32が引っかかって常時赤くなり検知が形骸化するので、この形にする。
    _weak = []
    for _f in recent_arts:
        _b = os.path.basename(_f)[:-3]
        _parts = _b.split("_")
        if len(_parts) < 4:            # 主題セグメントが無い命名は対象外
            continue
        _subject = _parts[2]
        _toks = _ns["_topic_tokens"](_b.split("_", 2)[-1])
        _canon = _ns["_canon_topic"](_subject)
        if _canon not in _toks and not any(_subject in t for t in _toks):
            _weak.append(f"{_b}（主題語『{_subject}』が拾われていない）")
    if _weak:
        add("R15 題材トークンの有無", "STALE",
            f"主題語が重複ゲートに載らない記事 {len(_weak)}本(例:{_weak[0][:40]}…) → "
            "主題語を publish_to_note.py の TOPIC_SYNONYMS に登録すること（純ひらがな語は特に落ちる）")
    else:
        add("R15 題材トークンの有無", "OK", f"直近{len(recent_arts)}本すべて主題語が重複ゲートに載る")
except Exception as _e:
    add("R15 題材トークンの有無", "STALE", f"判定不能: {type(_e).__name__} {str(_e)[:60]}")

# R16 見出し画像のライセンス表示: Commons の写真には CC BY / CC BY-SA があり **表示が義務**。
# 出典を記録し始めた直後に CC BY-SA 3.0/4.0 の写真を2枚採用していたことが判明した（2026-09-11）。
# 「気づいて書く」ではなく、_verified 登録済みの記事について毎点検で機械確認する。
try:
    import importlib.util as _ilu2
    _tc_path = os.path.join(ROOT, "CDO/outputs/note_publisher/thumb_credit.py")
    _spec2 = _ilu2.spec_from_file_location("thumb_credit", _tc_path)
    _tc = _ilu2.module_from_spec(_spec2); _spec2.loader.exec_module(_tc)
    _prov2 = _tc.load_prov()
    _nocredit = []
    for _f in glob.glob(os.path.join(ROOT, "CMO/outputs/*note記事*.md")) + \
               glob.glob(os.path.join(ROOT, "drafts/queue/*.md")):
        _st = os.path.basename(_f)[:-3]
        if _st not in verified:
            continue
        if _tc.credit_line(_st, _prov2) and not _tc.has_credit(open(_f, encoding="utf-8").read()):
            _nocredit.append(os.path.basename(_f))
    # 2026-09-11(CQO指摘・重大1): 従来は「表示義務ありと判定できた分」しか数えず、
    # **ライセンス未記録の96本が静かに対象外に落ちて** ✅ が出ていた。母数を必ず出す。
    # Commons は CC BY / BY-SA の比率が高く、未記録の中に表示義務のあるものが混じっている可能性が高い。
    # 2026-09-22: 「未記録」を**まだ試していない**ものと**試したが照合できなかった**ものに分ける。
    # backfill は毎run同じ先頭25件を取り直していて残りを一度も試していなかった（修正済み）。
    # 両者を一緒に数えていると、**進んでいないのか到達不能なのかが報告から分からない**。
    _need = _cc0 = _untried = _failed = 0
    for _k in verified:
        _v = _prov2.get(_k)
        _lic = _v.get("license") if isinstance(_v, dict) else None
        if _lic:
            if _tc.needs_credit(_lic):
                _need += 1
            else:
                _cc0 += 1
        elif isinstance(_v, dict) and _v.get("match") == "failed":
            _failed += 1        # 3回試して Commons 上に一致が見つからなかった（Pexels由来の疑い等）
        else:
            _untried += 1
    _unknown = _untried + _failed
    _cov = (f"（採用 {len(verified)}件の内訳: 表示義務あり {_need} / CC0・PD {_cc0} / "
            f"**未照合 {_untried} / 照合不能 {_failed}**）")
    if _nocredit:
        add("R16 見出し画像のクレジット", "BROKEN",
            f"表示義務なのにクレジット無し {len(_nocredit)}本(例:{_nocredit[0][:26]}…){_cov}"
            " → `python3 CDO/outputs/note_publisher/thumb_credit.py --apply <md>`")
    elif _unknown > 10:
        add("R16 見出し画像のクレジット", "STALE",
            f"判定できたものは全てクレジット済だが、**{_unknown}件がライセンス未記録＝判定できていない**{_cov}"
            " → backfill_provenance.py が毎run 25件ずつ照合中（codeはCommonsに繋げない=A1）。"
            "**未照合が減らないなら回っていない**＝試行回数は thumbnails/_backfill_attempts.json を見る")
    else:
        add("R16 見出し画像のクレジット", "OK", f"表示義務のある採用サムネはすべてクレジットあり{_cov}")
except Exception as _e:
    add("R16 見出し画像のクレジット", "STALE", f"判定不能: {type(_e).__name__} {str(_e)[:60]}")

# R17 文体の反復(A5/A6): メタの自己申告ではなく**本文から測る**。
# 2026-09-11(CQO指摘・重大2/3/4): 記事メタのA6欄は「英語見出し」と「英語の締め」しか比較しておらず、
#   ①日本語の冒頭・言い回し ②同日の相方との重複 ③英語の統語フレーム(命令形+and)
# が構造的な死角になっていた。実際「Live in Toyama and …」が命令形+and の4本目、
# 「たいてい〜な顔をされる／驚く」が直近5本中4本、締めの「Xではない。Yだ。」が3本連続になりかけていた。
# 人が書くメタを信じず、直近の本文どうしを機械で突き合わせる。
import re as _re17
# 2026-09-12(CQO指摘・高6): 窓が「7本」＝1日2本なので**3.5日分**しかなく、
# 実際の衝突相手（09-08虫の声・09-09初冠雪）が両方とも窓の外だった。**日数で切る**。
_A6_DAYS = 10
_cut17 = (datetime.date.today() - datetime.timedelta(days=_A6_DAYS)).isoformat()
_arts17 = sorted([f for f in glob.glob(os.path.join(ROOT, "CMO/outputs/*note記事*.md"))
                  if "サムネ生成プロンプト" not in os.path.basename(f)
                  and os.path.basename(f)[:10] >= _cut17],
                 key=lambda f: os.path.basename(f))


def _jp_body(_t):
    # ★2026-12-03 修正: **英語まで含めて返していた**ので、最終段落がいつも英文になり、
    #   日本語の締めの「骨格」が ◯ 1文字に潰れて、**未公開記事どうしが必ず一致していた**。
    #   実際、11-23 の2本で `骨格:◯` が出て、締めを書き直しても消えなかった。
    #   ★これは「通ってしまう失敗」ではなく「鳴りっぱなしの失敗」＝毎日 BROKEN が出るので、
    #     本物の反復が混ざっても気づけなくなる（警報が無意味になる）。
    #   2026-09-30 に英語要約を本文ブロックの中へ移した（R36）ときから、ここがずれていた。
    #   日本語の締めを見る関数なので、`【English】` 以降と、フォロー誘導・あわせて読む・
    #   クレジット行が入る区切り線以降は落とす。
    _m = _re17.search(r"##\s*本文.*?\n```\n(.+?)\n```", _t, _re17.S)
    if not _m:
        return ""
    _b = _m.group(1)
    _b = _b.split("【English】")[0]
    _b = _b.split("\n――――――――――")[0]
    return _b.rstrip()


def _en_summary(_t):
    _m = _re17.search(r"##\s*English Summary\n\n\*\*(.+?)\*\*\n\n(.+?)\n\n---", _t, _re17.S)
    return _m.group(2) if _m else ""


_dupes = []
_seen_open, _seen_close, _seen_en = {}, {}, {}
# 使い回されがちな言い回し（見つかった記事名を集めて2本以上なら警告）
# 2026-09-14 作り直し(CQO重大1)。**リテラルではなく修辞の装置**で捕まえる。
# 旧版は「たいてい驚く」を持っていたのに、「驚くのは、たいてい大きさだ」「海外から来た人が家に
# 上がると、たいてい〜」を4本連続で通した。語順が違うだけで同じ装置なので、
# 「何度も使う型」を1本の正規表現で書く。新しい装置に気づいたら**文ではなく型**を足すこと。
_PHRASES = (
    # 「海外/外国の人は〜驚く・たいてい〜な顔をする」型。当社の最頻出テンプレ。
    # 文境界(。)で止めていたため、装置を2文に割ると素通りした（2026-09-15 用水路の初稿で実証）。
    # 段落＝行の中なら拾えるよう [^\n]{0,40} に広げる。多少の誤検知は警告なので許容する。
    # アンカーが「海外|外国|外から来た」固定だったため、**「外から見れば」「よそから見ると」を素通り**した
    # （2026-09-15 用水路・2026-09-16 新蕎麦で2本連続。両方未公開なのに OK が出ていた＝CQO重大4）。
    # 同じ装置は「外部者の視点を借りて自分の当たり前を相対化する」ことなので、アンカーと反応語の両方を広げる。
    ("海外の人が驚く型", r"(海外|外国|外から来た|外から見|よそから見|日本の外)[^\n]{0,40}"
                        r"(驚|たいてい|不思議な顔|微妙な顔|納得しない|奇妙|変に見え|おかしく見え|結びつかない|伝わ)"),
    ("読者に試させる型", r"(てみてほしい|試してみて|確かめてもらえたら)"),
    ("説明に詰まる型",   r"(毎回|いつも)?[^。]{0,10}(つまず|言葉に詰ま|うまく説明できない|うまく言えない)"),
    ("何も足していない型", r"(何も足して|加えているものが何も|余計なものが何も)"),
    ("もし〜なら型",     r"^もし[^。]{0,20}(なら|たら)"),
)
# 英語成果物用。日本語と同じ装置が英語に逃げるので、英語でも型で捕まえる。
_EN_PHRASES = (
    ("EN:外部者に説明する型", r"(explain(ing)?[^.]{0,30}(abroad|from outside|to (someone|people)))"
                              r"|((from|to) outside Japan)|(rarely lands)|(defeats me)"),
    ("EN:相手が驚く型",       r"(visitors?|foreigners?|people from abroad)[^.]{0,40}"
                              r"(surpris|startl|taken aback|puzzl|baffl)"),
    # 2026-09-19: `try it` が **"coun try it hatched"** のような語またぎに部分一致して誤検知した。
    # さらに「you try it a few times（何度かやってみる）」は読者への勧めですらない。
    # 語境界を付け、**読者に勧める言い回しに限定**する。狼少年になると検査ごと信用されなくなる。
    ("EN:読者に試させる型",   r"\b(try it yourself|give it a go|see for yourself|worth a try|you should try|do try)\b"),
)
_phrase_hits = {name: [] for name, _ in list(_PHRASES) + list(_EN_PHRASES)}
for _f in _arts17:
    _b = os.path.basename(_f)[:-3]
    _t = open(_f, encoding="utf-8").read()
    _body, _en = _jp_body(_t), _en_summary(_t)
    if not _body:
        continue
    # クレジット行(（見出し画像：…）)は権利表示であって締めではない。除かないと
    # R16でクレジットを入れた記事の「本当の締め」が永久に比較されなくなる（CQO指摘・高8）。
    _paras = [p for p in _body.split("\n")
              if p.strip() and not p.startswith(("#", "[", "（見出し画像："))]
    if _paras:
        _o, _c = _paras[0][:12], _paras[-1][:12]
        _seen_open.setdefault(_o, []).append(_b)
        _seen_close.setdefault(_c, []).append(_b)
        # 2026-09-16(CQO中3): 締めには骨格比較があるのに**冒頭には無かった**＝非対称な穴。
        # さらに第2段落を一切見ておらず、同日2本が両方「秋になると〜」で始まっていたのを逃した。
        _oskel = _re17.sub(r"[^もしたらならばときにはがをでとへや、。ならそれこれあれというだけでもしかない]+", "◯", _paras[0][:24])
        _seen_open.setdefault("骨格:" + _oskel, []).append(_b)
        if len(_paras) > 1:
            _seen_open.setdefault("第2段:" + _paras[1][:10], []).append(_b)
        # 文字列一致だけだと「もし日本の秋に泊まる機会」と「もし日本の秋に焼き芋を買」がすり抜ける
        # ＝R17が潰すはずだった「型は同じ・名詞だけ違う」がまさに素通りしていた（CQO指摘・高7）。
        # 名詞を落として**統語の骨格**で比べる。
        _skel = _re17.sub(r"[^もしたらならばときにはがをでとへや、。ならそれこれあれというだけでもしかない]+", "◯", _paras[-1][:24])
        _seen_close.setdefault("骨格:" + _skel, []).append(_b)
        # 2026-09-13(CQO指摘・高8): 先頭12/24字しか見ていなかったため、**段落の後半に置かれた反復**が
        # 原理的に通過していた。実測で「一般論を認める。ただ〜」という譲歩ピボットの締めが3本連続、
        # 「〜という話である」が2日連続。最終段落の**全文**から接続と文末型を抜いて比べる。
        _last = _paras[-1]
        _pivot = next((w for w in ("。ただ", "。しかし", "。けれども", "。だが", "。それでも", "。もっとも")
                       if w in _last), "")
        _tail = _re17.sub(r"^.*?([^。]{0,10}。?)$", r"\1", _last)   # 最終文の末尾10字
        if _pivot:
            _seen_close.setdefault(f"譲歩ピボット{_pivot}", []).append(_b)
        _seen_close.setdefault("文末:" + _tail[-8:], []).append(_b)
    if _en:
        _first3 = " ".join(_en.split()[:3])
        _seen_en.setdefault(_first3, []).append(_b)
    for _name, _rx in _PHRASES:
        if re.search(_rx, _body, re.M):
            _phrase_hits[_name].append(_b)
    # 英語側も装置で見る。海外読者に読まれることが North Star なので、**英語の反復のほうが致命的**
    # なのに、従来は英語要約の先頭3語しか比較していなかった（CQO中2）。
    # 実測: 「外部者に説明する」装置が EN要約に直近6日で4本あり、全部不可視だった。
    if _en:
        for _name, _rx in _EN_PHRASES:
            if re.search(_rx, _en, re.I):
                _phrase_hits[_name].append(_b + "(EN)")

# 公開済み記事は**もう直せない**ので、警告に混ぜると常時STALEになって検知が形骸化する
# （R2dで学んだのと同じ失敗）。**未公開の記事が絡む反復だけ**を「対応が要る」とし、
# 公開済みどうしの反復は件数だけ添える（次に書くときの参考情報）。
_published = {os.path.basename(f) for f in glob.glob(os.path.join(ROOT, "drafts/published/*.md"))}


def _has_unpublished(_names):
    return any(f"{n}.md" not in _published for n in _names)


_hist = 0
for _label, _d in (("日本語の冒頭", _seen_open), ("日本語の締め", _seen_close), ("英語要約の書き出し", _seen_en)):
    for _k, _v in _d.items():
        if len(_v) > 1:
            if _has_unpublished(_v):
                _dupes.append(f"{_label}が同型: {_k}…（{', '.join(x[:16] for x in _v)}）")
            else:
                _hist += 1
for _p, _v in _phrase_hits.items():
    if len(_v) > 1:
        if _has_unpublished(_v):
            _dupes.append(f"言い回し『{_p}』が{len(_v)}本（{', '.join(x[:16] for x in _v)}）")
        else:
            _hist += 1

_note17 = f"（公開済みどうしの反復 {_hist}件は変更不能のため対象外）" if _hist else ""
if _dupes:
    add("R17 文体の反復(A5/A6)", "BROKEN",
        f"**未公開記事が絡む反復 {len(_dupes)}件** → {_dupes[0][:70]}… ／ 公開前に冒頭・締め・言い回しを変える{_note17}")
else:
    add("R17 文体の反復(A5/A6)", "OK",
        f"直近{_A6_DAYS}日{len(_arts17)}本／未公開{len([f for f in _arts17 if os.path.basename(f) not in _published])}本に反復なし{_note17}")

# R18 North Star からの逸脱: 記事は「海外読者に高岡・氷見・富山を読ませる」ためのもの。
# 2026-09-12(CQO指摘・中14): 焼き芋稿は本文に「富山」が**0件**なのに、ENのdescriptionは
# "A local in Toyama"、Xは #Toyama を付けていた＝本文に根拠のない地域タグ。
# 全国題材を書くこと自体は良いが、**富山からの一次観察が1行も無いまま地域タグを付けない**。
_TOYAMA_WORDS = ("富山", "高岡", "氷見", "北陸", "立山")
# 対象は**これから公開する drafts/queue** に絞る。CMO/outputs 全体を見ると、
# 公開予定でない古い随筆（AI論など）まで拾って常時STALEになり、検知が形骸化する。
# 2026-09-13(CQO指摘・重大4): キューが空のとき `_offstar` も空になり **「0本すべてOK」** と表示していた。
# 公開直後はキューが空になるので、平常時はほぼ常に空振りのOKを出し続ける＝典型的な「対象0件＝合格」。
# 対象が無いときは OK ではなく **STALE（未検査）** と言う。
_queue_files = sorted(glob.glob(os.path.join(ROOT, "drafts/queue/*.md")))
# ★2026-10-02（オーナー指示「富山の紹介は紹介、お取り寄せはお取り寄せとして紹介」）:
#   「全国のお取り寄せ」シリーズは**富山の記事ではない**。その土地のものとして閉じるのが正で、
#   富山の記述を混ぜるほうが指示違反になる。だからこのシリーズは富山語の有無では判定しない。
#   代わりに **タグの地域が本文に出てくるか**を見る＝「地域タグに根拠があるか」という
#   R18 本来の目的はそのまま保つ（富山かどうかではなく、名乗った土地のことを書いているか）。
_SERIES_MARK = "シリーズ「全国のお取り寄せ」"
# ★2026-11-11: **この2つがどちらも効いていなかった**ので直した。
# (1) お取り寄せの判定が `_SERIES_MARK` の一文だけを見ていた。
#     キューの4本を数えたら**1本もこの文字列を持っていない**＝例外の枝に一度も入らず、
#     全国題材が「富山の語が無い」で鳴る（または下の(2)で素通りする）状態だった。
#     → **カテゴリ行かタイトルの「お取り寄せ」**でも判定する。
# (2) 富山語の判定が**本文ブロック全体**を見ていた。本文ブロックの末尾には
#     「富山の暮らしのことを毎日書いています。よければフォローしてください。」という
#     **定型フッター**が入る＝**どの記事でも必ず「富山」が1回出る**。
#     10月以降の49本で数えたら、**18本が本編に富山圏の語が無いのに定型文だけで通っていた**。
#     R18 の目的は「**本文に根拠のない地域タグを付けない**」ことなので、これでは意味が無い。
#     → **区切り線より前（＝日本語本編）だけ**を見る。
def _r18_main_body(_body: str) -> str:
    """定型フッター（フォロー導線・あわせて読む・英語要約）を落として本編だけ返す。"""
    return _body.split("――――――――――")[0]

def _r18_is_series(_t: str) -> bool:
    if _SERIES_MARK in _t:
        return True
    for _ln in _t.splitlines():
        if _ln.startswith("- カテゴリ") and "お取り寄せ" in _ln:
            return True
    _tm = re.search(r"##\s*タイトル.*?\n```\n(.+?)\n```", _t, re.S)
    return bool(_tm and "お取り寄せ" in _tm.group(1))

_offstar = []
for _f in _queue_files:
    _b = os.path.basename(_f)[:-3]
    _t = open(_f, encoding="utf-8").read()
    _m = re.search(r"##\s*本文.*?\n```\n(.+?)\n```", _t, re.S) if "re" in dir() else None
    _body = _m.group(1) if _m else _t
    if _r18_is_series(_t):
        # タグに書いた都道府県が本文に出ているか（例: #静岡 なら本文に「静岡」）
        _tm = re.search(r"##\s*ハッシュタグ.*?\n```\n(.+?)\n```", _t, re.S)
        _pref = [x.lstrip("#") for x in re.findall(r"#\S+", _tm.group(1))] if _tm else []
        _pref = [x for x in _pref if x.endswith(("県", "都", "府")) or x in (
            "北海道", "青森", "岩手", "宮城", "秋田", "山形", "福島", "茨城", "栃木", "群馬",
            "埼玉", "千葉", "東京", "神奈川", "新潟", "富山", "石川", "福井", "山梨", "長野",
            "岐阜", "静岡", "愛知", "三重", "滋賀", "京都", "大阪", "兵庫", "奈良", "和歌山",
            "鳥取", "島根", "岡山", "広島", "山口", "徳島", "香川", "愛媛", "高知", "福岡",
            "佐賀", "長崎", "熊本", "大分", "宮崎", "鹿児島", "沖縄")]
        # 2026-10-03: 名古屋の記事が「#愛知」を持つのに本文では「名古屋」としか書いておらず鳴った。
        #   見たいのは「名乗った土地のことを書いているか」なので、**市名など他のタグも見る**。
        _place = [x for x in [t.lstrip("#") for t in re.findall(r"#\S+", _tm.group(1))] if _tm] \
            if _tm else []
        _place = [x for x in _place if x not in (
            "お取り寄せ", "B級グルメ", "japan", "Japan", "JapaneseFood", "毎日note",
            "日本の日常", "レトルト", "日本の道具", "JapaneseCraft")]
        if _place and not any(x.rstrip("県都府") in _body for x in _place):
            _offstar.append(_b + "（お取り寄せ：タグの土地が本文に出てこない）")
        continue
    if not any(w in _r18_main_body(_body) for w in _TOYAMA_WORDS):
        # 定型フッターの「富山の暮らしのことを毎日書いています」では通さない
        _offstar.append(_b + "（本編に富山圏の記述がない＝定型フッターだけ）")
if not _queue_files:
    add("R18 North Star整合", "STALE",
        "公開キューが空＝**検査対象なし**（0本を『すべてOK』と表示しない）。次の記事を投函したら判定される")
elif _offstar:
    add("R18 North Star整合", "STALE",
        f"**公開キュー**の記事で本文に富山/高岡/氷見/北陸/立山が0件 {len(_offstar)}本(例:{_offstar[0][:26]}…)"
        " → 一次観察を1段落入れるか、EN/Xの地域タグを外す")
else:
    add("R18 North Star整合", "OK", f"公開キュー{len(_queue_files)}本すべて本文に富山圏の記述あり（地域タグの根拠がある）")

# R13 制御ファイルの追跡: thumbnails/ は .gitignore 済なので、_verified.txt / _no_auto.txt は
# `git add -f` されていないと **codeの手元にしか存在しない**。実際 _no_auto.txt は管理外のままで、
# ランナーにもcoworkにも届かず「意図的な無サムネ」が一度も効いていなかった
# （獅子舞の誤サムネが8回復活した真因）。設定ではなく機構として毎回確認する。
import subprocess as _sp
# 2026-09-22: _backfill_attempts.json を追加。thumbnails/ は .gitignore 済なので
# -f で追跡しないと**次のrunに残らず、毎回先頭の同じ数件を試し続ける**（実際そうなっていた）。
_ctl = ["CDO/outputs/note_publisher/thumbnails/_verified.txt",
        "CDO/outputs/note_publisher/thumbnails/_no_auto.txt",
        # 2026-09-28 新設: オーナーが承認した無サムネの記録。追跡漏れだと承認が消えて
        # R32 が鳴り続ける（_verified/_no_auto が追跡漏れで効かなかったのと同じ型）。
        "CDO/outputs/note_publisher/thumbnails/_no_thumb_approved.tsv",
        # 2026-09-21 追加。作った当日に git add -f を忘れ、コンテナ内にしか無い状態だった。
        "CDO/outputs/note_publisher/thumbnails/_rejected_hashes.tsv",
        "CDO/outputs/note_publisher/thumbnails/_backfill_attempts.json",
        # 2026-09-23 追加。R2d の「採用済みどうしの共有は監査済みか」を持つ台帳。
        # これも -f で追跡しないと、次のセッションで7組がまた未監査に戻る。
        "CDO/outputs/note_publisher/thumbnails/_shared_ok.tsv"]
try:
    _tracked = set(_sp.run(["git", "ls-files"] + _ctl, cwd=ROOT, capture_output=True,
                           text=True, timeout=20).stdout.split())
except Exception:
    _tracked = set(_ctl)   # gitが使えない環境では判定しない（誤報を出さない）
_untracked = [c for c in _ctl if c not in _tracked]
# ★2026-09-23 追加: **末尾に改行が無いと、次の追記が最終行にくっつく**。
# 実際この日、_verified.txt の最後がコメント行で改行無しに終わっており、
# `echo "<stem>" >> _verified.txt` がその**コメントの続き**になって、採用登録が効かなかった。
# R32 が拾ったので公開前に気づけたが、検査が無ければ「登録したつもり」で通っていた。
# 追記で育てる台帳はこれで全部黙って壊れるので、機構として毎回見る。
# 対象は **追記で育てるテキスト台帳だけ**。_backfill_attempts.json はプログラムが
# 丸ごと書き直す JSON で、`echo >>` することがないので末尾改行は問題にならない。
_nonl = []
for _c in _ctl:
    if not _c.endswith((".txt", ".tsv")):
        continue
    _p = os.path.join(ROOT, _c)
    try:
        with open(_p, "rb") as _fh:
            _fh.seek(-1, 2)
            if _fh.read(1) != b"\n":
                _nonl.append(_c)
    except OSError:
        pass          # 無い/空のファイルは追記事故が起きないので対象外
if _untracked:
    add("R13 制御ファイル追跡", "BROKEN",
        f"git管理外 {len(_untracked)}件({os.path.basename(_untracked[0])}) → "
        "`git add -f` しないとランナー/coworkに届かず、無サムネ指定も検証済み指定も効かない")
elif _nonl:
    add("R13 制御ファイル追跡", "BROKEN",
        f"**末尾に改行が無い台帳 {len(_nonl)}件**({os.path.basename(_nonl[0])}) → "
        "次の `echo >> ` が最終行にくっついて、登録したつもりが効かない（2026-09-23 に実際に起きた）")
else:
    add("R13 制御ファイル追跡", "OK", f"制御ファイル {len(_ctl)}件（" + " / ".join(os.path.basename(c) for c in _ctl) + "）はすべて追跡下・末尾改行あり")

# R8 STATE鮮度
st = os.path.join(ROOT, "context/STATE.md")
add("R8 日次点検の生存", "OK" if days(st) <= 2 else "STALE", f"STATE更新 {days(st):.1f}日前")

# R9 ops open 滞留
opens = 0
for f in glob.glob(os.path.join(ROOT, "ops/inbox/*.yaml")):
    with open(f, encoding="utf-8") as fh:
        if re.search(r"^status:\s*open\s*$", fh.read(), re.M): opens += 1
add("R9 ops滞留防止", "OK" if opens <= 10 else "STALE", f"open {opens}件" + ("（多すぎ→棚卸し要）" if opens > 10 else ""))

# R34 取り下げた記事への再公開: 2026-09-24 に実際に起きた事故の再発検知。
# `set_magazine.py` の後付け保存が `更新する` を見つけられず `投稿する` にフォールバックし、
# **7月に下書きへ戻した重複記事 nc7a3522ade60（氷見牛2本目）を再公開**した。
# 台帳が「非公開に戻した記事」を公開済みのまま持っていたので作業リストに混ざり、
# ボタンの選び方が「最初に見えたものを押す」だったので公開まで通ってしまった。
# ここでは ①ツールが下書きを公開した痕跡 ②取り下げ待ちの記事が残っていないか を見る。
_r34 = []
try:
    import importlib.util as _ilu
    _sp = os.path.join(ROOT, "CDO/outputs/note_publisher/_note_safety.py")
    _spec = _ilu.spec_from_file_location("_note_safety", _sp)
    _mod = _ilu.module_from_spec(_spec); _spec.loader.exec_module(_mod)
    _dnt = _mod.DO_NOT_TOUCH
except Exception:
    _dnt = {}

if not _dnt:
    add("R34 取り下げ記事の再公開", "STALE",
        "_note_safety.py を読めない＝下書きを公開しない安全弁が効いているか判定できない")
else:
    # ① ツールが「投稿する」を押した痕跡（公開済み記事の保存なら必ず「更新する」になる）
    _pub = []
    for _f in glob.glob(os.path.join(ROOT, "ops/logs/*fix_2*.log")):
        try:
            for _ln in open(_f, encoding="utf-8", errors="ignore"):
                if "UPDATED:投稿する" in _ln or "UPDATED:公開する" in _ln:
                    _m = re.search(r"(n[0-9a-f]{12,13})", _ln)
                    if _m: _pub.append((_m.group(1), os.path.basename(_f)))
        except OSError:
            pass
    _pub = sorted(set(_pub))

    # ② 取り下げ待ち（DO_NOT_TOUCH のうち「要再取り下げ」と書いたもの）
    _pending = [k for k, v in _dnt.items() if "要再取り下げ" in v]

    # ③ 作業リストに触ってはいけない ID が残っていないか
    _queues = ["ops/magazine_todo.tsv", "ops/tag_backfill_todo.tsv", "ops/header_image_todo.tsv"]
    _leak = []
    for _q in _queues:
        _qp = os.path.join(ROOT, _q)
        if not os.path.exists(_qp): continue
        for _ln in open(_qp, encoding="utf-8", errors="ignore"):
            if _ln.startswith("#") or _ln.startswith("DONE") or not _ln.strip(): continue
            _cols34 = _ln.split("\t")
            if _cols34 and _cols34[0].strip() == "REPLACE":   # ★2026-11-18: 行ごとの REPLACE 札
                _cols34 = _cols34[1:]
            _nid = _cols34[0].strip() if _cols34 else ""
            if _nid in _dnt: _leak.append((_nid, os.path.basename(_q)))

    if _pending:
        add("R34 取り下げ記事の再公開", "BROKEN",
            f"**取り下げ待ち {len(_pending)}本が公開されたまま**（{', '.join(_pending)}）"
            + (f"／{_pub[0][0]} を {_pub[0][1]} が公開した記録あり" if _pub else "")
            + " → note は code から操作できない(A1)。owner/cowork が下書きへ戻し、"
              "戻したら `_note_safety.py` の DO_NOT_TOUCH から「要再取り下げ」を外す")
    elif _leak:
        add("R34 取り下げ記事の再公開", "BROKEN",
            f"下書きに戻した記事 {len(_leak)}件が作業リストに残っている"
            f"（{_leak[0][0]} in {_leak[0][1]}）→ 後付け作業が再公開しうる")
    else:
        add("R34 取り下げ記事の再公開", "OK",
            f"触ってはいけない記事 {len(_dnt)}本はリストから除外済み・下書きを公開した記録なし")

# R35 見出し画像の全体被覆: R2/R24 は**直近の窓**しか数えないので「2本」「7本」としか出ない。
# 2026-09-24 に全件で数えたら、**公開 226本のうち見出し画像が入っているのは 115本**だった。
# 「毎日サムネつきで」という指示に対して、実際の到達は半分。窓が残り半分を隠していた。
# ここは**窓を持たない**。数が減らない限り鳴り続ける。内訳も出す（何をすれば減るかが分かるように）:
#   未検品のjpgあり  = code が画像を開いて採否を決めれば済む（いちばん多い）
#   落とした画像を抱えたまま = jpg を消さないと取得側が飛ばすので取り直せない
#   jpgが無い      = 検索語を直して note-thumbnails を回す
try:
    import hashlib as _h35, json as _j35
    _d35 = os.path.join(ROOT, "CDO/outputs/note_publisher/thumbnails")
    _ver35 = {_l.strip() for _l in open(os.path.join(_d35, "_verified.txt"), encoding="utf-8")
              if _l.strip() and not _l.startswith("#")}
    _na35p = os.path.join(_d35, "_no_auto.txt")
    _na35 = ({_l.strip() for _l in open(_na35p, encoding="utf-8")
              if _l.strip() and not _l.startswith("#")} if os.path.exists(_na35p) else set())
    _rej35 = set()
    for _l in open(os.path.join(_d35, "_rejected_hashes.tsv"), encoding="utf-8"):
        _l = _l.strip()
        if _l and not _l.startswith("#"):
            _rej35.add(_l.split("\t")[0])
    _reg35 = _j35.load(open(os.path.join(ROOT, "CDO/outputs/note_publisher/published_registry.json"),
                            encoding="utf-8"))
    _nm35 = lambda _x: re.sub(r"[^\w]", "", _x or "")
    _pub35 = {_nm35(_e.get("title")) for _e in _reg35 if not _e.get("unpublished")}
    _n_probe, _n_stuck, _n_nojpg, _n_ok = 0, 0, 0, 0
    for _p in glob.glob(os.path.join(ROOT, "CMO/outputs/*note記事*.md")):
        _st = os.path.basename(_p)[:-3]
        _s = open(_p, encoding="utf-8").read()
        _m = re.search(r"## タイトル\s*\n```\n(.+?)\n```", _s)
        if not _m or _nm35(_m.group(1)) not in _pub35:
            continue
        if _st in _ver35 or _st in _na35:
            _n_ok += 1
            continue
        _jp = os.path.join(_d35, _st + ".jpg")
        if not os.path.exists(_jp):
            _n_nojpg += 1
        elif _h35.md5(open(_jp, "rb").read()).hexdigest() in _rej35:
            _n_stuck += 1
        else:
            _n_probe += 1
    _miss35 = _n_probe + _n_stuck + _n_nojpg
    _tot35 = _miss35 + _n_ok
    if _miss35 == 0:
        add("R35 見出し画像の全体被覆", "OK", f"公開 {_tot35}本すべてに見出し画像がある")
    else:
        add("R35 見出し画像の全体被覆", "BROKEN",
            f"**公開 {_tot35}本のうち見出し画像が入っているのは {_n_ok}本**（未 {_miss35}本）"
            f" → 内訳: 未検品のjpgあり {_n_probe} / 落とした画像を抱えたまま {_n_stuck} / jpgが無い {_n_nojpg}。"
            "R2・R24 は直近の窓しか数えないので、ここが本当の数")
except Exception as _e35:
    add("R35 見出し画像の全体被覆", "STALE", f"判定不能: {type(_e35).__name__} {str(_e35)[:60]}")

# R36 英語が公開本文に入っているか: publisher は `## 本文` 直下の ``` ブロック**だけ**を note に貼る。
# 英語要約を `## English Summary` セクション（＝ブロックの外）に書くと、md には残るのに
# **note 上は日本語だけ**で公開される。2026-09-30 に全件で数えて判明＝9/1以降の60本が全滅、
# 5月からの累計 141本が英語なしで出ていた。North Star は「海外読者に読まれる」なので、
# これは書いた英語がそのまま捨てられていたということ。8月までは本文末尾に `【English】` で
# 入れていた（＝届いていた）ので、途中で書き方が変わったのに誰も数えていなかった。
# 直し方: `python3 ops/inline_english.py --go`（md の英語要約を本文ブロックへ入れる）
try:
    import glob as _g36
    _SENT36 = re.compile(r"\b(?:[A-Za-z][A-Za-z'\-,\.]*\s+){7,}[A-Za-z]")
    _bad36, _tot36 = [], 0
    for _p36 in sorted(_g36.glob(os.path.join(ROOT, "CMO/outputs/*note記事*.md"))):
        _t36 = open(_p36, encoding="utf-8").read()
        _b36 = re.search(r"##\s*本文.*?\n```\n(.+?)\n```", _t36, re.S)
        if not _b36:
            continue
        _tot36 += 1
        # 見出し画像クレジット行は URL とライセンス名で英単語が並ぶので行ごと外す。
        # ※全角括弧が入れ子なので `（見出し画像：[^）]*）` では取り切れない（2026-09 に踏んだ）
        _keep36 = "\n".join(_l for _l in _b36.group(1).split("\n")
                            if "見出し画像" not in _l and not _l.strip().startswith("http"))
        if not _SENT36.search(_keep36):
            _bad36.append(os.path.basename(_p36))
    if not _bad36:
        add("R36 英語が公開本文に入る", "OK",
            f"記事 {_tot36}本すべての本文ブロックに英文がある（note 上でも海外読者に届く）")
    else:
        add("R36 英語が公開本文に入る", "BROKEN",
            f"**{len(_bad36)}本の本文ブロックに英文が無い**（md の英語要約はブロックの外＝note では日本語だけ）"
            f" 例: {', '.join(x[:30] for x in _bad36[:3])}"
            " → `python3 ops/inline_english.py --go`")
except Exception as _e36:
    add("R36 英語が公開本文に入る", "STALE", f"判定不能: {type(_e36).__name__} {str(_e36)[:60]}")

# R37 本文の最低字数: オーナー確定 2026-10-02「noteの記事の文字数は最低10000文字に」。
# これまでは本文600〜1,000字（英語要約を入れて2,000〜2,900字）だった。15倍になる。
# ★水増しで字数を作らないこと＝A5。10,000字を**内容で**埋める書き方は2つしかない:
#   ①ひとつの題材を深く（出自・作り方・地域差・体験）＝**調べ物が要るが code は A1 で調べられない**
#   ②複数の題材を1本にまとめる（テーマ記事）＝**いまの「1本1題材」から形を変える**
# この検査は長さだけを見る。中身が水増しかどうかは人が読むしかない。
try:
    import glob as _g37
    _short37 = []
    for _p37 in sorted(_g37.glob(os.path.join(ROOT, "drafts/queue/*.md"))):
        _t37 = open(_p37, encoding="utf-8").read()
        _m37 = re.search(r"##\s*本文.*?\n```\n(.+?)\n```", _t37, re.S)
        if not _m37:
            continue
        _n37 = len(_m37.group(1))
        if _n37 < 10000:
            _short37.append(f"{os.path.basename(_p37)[:30]}={_n37}字")
    if not os.path.exists(os.path.join(ROOT, "drafts/queue")) or not _g37.glob(
            os.path.join(ROOT, "drafts/queue/*.md")):
        add("R37 本文の最低字数", "STALE", "公開キューが空＝未検査")
    elif _short37:
        add("R37 本文の最低字数", "BROKEN",
            f"**10,000字に足りない記事が {len(_short37)}本**: {', '.join(_short37[:3])}"
            " → 題材を足すか、複数の題材を1本にまとめる。**水増しで字数を作らない（A5）**")
    else:
        add("R37 本文の最低字数", "OK", "公開キューの記事はすべて本文10,000字以上")
except Exception as _e37:
    add("R37 本文の最低字数", "STALE", f"判定不能: {type(_e37).__name__} {str(_e37)[:60]}")

# R38 台帳の記載漏れ: 記事を書いたのに CMO/_index.md へ書いていないことが繰り返し起きている。
# 2026-09-30（10/04の2本）と 2026-10-03（静岡おでん・名古屋おでん・包丁の3本）。
# どちらも**日次点検で人が気づいて拾った**。拾えたから良いのではなく、
# **拾う前提の作りがよくない**＝サムネ検品に気を取られると毎回飛ぶ。だから機械で見る。
# 台帳は「どの記事がどういう判断で書かれたか」の唯一の記録で、ここが抜けると
# 次のセッションが同じ題材を書いたり、同じ却下理由を踏み直したりする。
try:
    import glob as _g38
    _idx38 = os.path.join(ROOT, "CMO/_index.md")
    _idx_txt = open(_idx38, encoding="utf-8").read() if os.path.exists(_idx38) else ""
    # 直近2週間に書いた記事だけを見る（古い記事まで遡ると常時BROKENになって形骸化する）
    _since38 = (datetime.date.today() - datetime.timedelta(days=14)).isoformat()
    _miss38 = []
    for _p38 in sorted(_g38.glob(os.path.join(ROOT, "CMO/outputs/*note記事*.md"))):
        _b38 = os.path.basename(_p38)
        if _b38[:10] < _since38:
            continue
        if _b38 not in _idx_txt:
            _miss38.append(_b38)
    if not _miss38:
        add("R38 台帳の記載漏れ", "OK",
            "直近2週間に書いた記事はすべて CMO/_index.md に載っている")
    else:
        add("R38 台帳の記載漏れ", "BROKEN",
            f"**CMO/_index.md に載っていない記事が {len(_miss38)}本**: "
            f"{', '.join(x[:34] for x in _miss38[:3])}"
            " → 記事を書いたら**その場で**台帳に追記する（あとで拾う前提にしない）")
except Exception as _e38:
    add("R38 台帳の記載漏れ", "STALE", f"判定不能: {type(_e38).__name__} {str(_e38)[:60]}")

# R39 内部リンクの実在: 記事本文に書いた note の URL が、**本当に公開されている記事か**。
# 2026-10-06 に実際にやった: 風除室の記事で、リンク先の ID 2本を**記憶で書いて両方とも間違えた**。
# 公開してしまえば読者は 404 に飛ぶ。しかも内部リンクは「回遊を作る」ために増やしている最中で、
# 増やすほど間違える機会が増える。**書いた本人が気づけない型の誤り**なので機械で見る。
# 判定: 直近の記事（未公開・公開済みの両方）の本文にある /n/nXXXXXXXXXXXX が
#       published_registry.json に無ければ BROKEN。
try:
    import json as _json39
    _reg39 = _json39.load(open(os.path.join(
        ROOT, "CDO/outputs/note_publisher/published_registry.json"), encoding="utf-8"))
    _ids39 = set()
    for _r in _reg39:
        _m = re.search(r"/n/(n[0-9a-f]{12})", _r.get("url", "") or "")
        if _m:
            _ids39.add(_m.group(1))
    _bad39 = []
    for _f in recent_arts:
        _t = open(_f, encoding="utf-8").read()
        for _i in sorted(set(re.findall(r"note\.com/\S*?/n/(n[0-9a-f]{12})", _t))):
            if _i not in _ids39:
                _bad39.append((os.path.basename(_f)[:-3], _i))
    if not _ids39:
        add("R39 内部リンクの実在", "STALE", "公開台帳が読めない＝未検査")
    elif _bad39:
        add("R39 内部リンクの実在", "BROKEN",
            f"**公開台帳に無い note リンクが {len(_bad39)}件**: "
            + "／".join(f"{_n[:26]}… → {_i}" for _n, _i in _bad39[:3])
            + " → 読者が 404 に飛ぶ。ID を記憶で書かず、published_registry.json から引く")
    else:
        add("R39 内部リンクの実在", "OK",
            f"直近{len(recent_arts)}本の note リンクはすべて公開台帳に実在する")
except Exception as _e39:
    add("R39 内部リンクの実在", "STALE", f"判定不能: {type(_e39).__name__} {str(_e39)[:60]}")

# R40 公開したはずの記事が読者に見えているか: 台帳で公開済みなのに、note 上では下書き/非公開のまま
# になっていないか。2026-10-06 に「コメントに返信して」と言われてコメントを探したら 0 件で、
# 取得が壊れていないかを確かめるため失敗した 7 ページの保存 HTML を読んだら、**3本が下書きのまま**
# だった（ひまわり／きのどくな／冷やしトマト）。台帳では公開済みなのに読者には1文字も見えていない。
# 氷見牛の2本でも同じことが起きていて、そのときは単発の事故として処理していた＝**単発ではなかった**。
# 判定: ops/public_status.tsv（check_public_all.py がログアウト状態で書く）に DRAFT/GONE があれば BROKEN。
#       ファイルが無い／古い（14日より前）なら STALE＝**測っていないことを「問題なし」と読ませない**。
try:
    _f40 = os.path.join(ROOT, "ops", "public_status.tsv")
    if not os.path.exists(_f40):
        add("R40 記事が読者に見えているか", "STALE",
            "**一度も確認していない**（公開 237本が本当に読めるか不明） → `bash ops/check_public.sh`")
    else:
        _age40 = (time.time() - os.path.getmtime(_f40)) / 86400
        # ★2026-10-31: **意図して下書きにしているものを数えない。**
        #   氷見牛は同じ題材で3本あり、正しい1本（`nccce1e10499a`）が公開されていて、
        #   残り2本は重複として下書きへ戻してある。それを毎日 BROKEN で鳴らすと、
        #   **鳴っていることが当たり前になって、本物の異常を見落とす。**
        #   ※ 10-24 にこの仕組みを作りかけてやめた＝そのときは「オーナー判断待ち」で、
        #     判断が出ていないものを例外にするのは警報を黙らせるだけだったため。
        #     いま作るのは、**正しい記事が公開されていることが実測で分かった**から。
        #   除外した数は必ず表に出す（黙って減らさない）。
        _intentional40 = {}
        _ip40 = os.path.join(ROOT, "ops", "intentional_drafts.tsv")
        if os.path.exists(_ip40):
            for _l in open(_ip40, encoding="utf-8"):
                _l = _l.rstrip("\n")
                if not _l or _l.startswith("#"):
                    continue
                _c = _l.split("\t")
                if _c and _c[0].strip():
                    _intentional40[_c[0].strip()] = _c[1] if len(_c) > 1 else ""
        _bad40, _unk40, _n40, _skip40 = [], 0, 0, 0
        for _ln in open(_f40, encoding="utf-8").read().splitlines():
            if _ln.startswith("#") or _ln.startswith("note_id\t"):
                continue
            _p = _ln.split("\t")
            if len(_p) < 2:
                continue
            _n40 += 1
            if _p[1] in ("DRAFT", "GONE"):
                if _p[0] in _intentional40:
                    _skip40 += 1
                    continue
                _bad40.append((_p[0], _p[1], _p[3] if len(_p) > 3 else ""))
            elif _p[1] == "UNKNOWN":
                _unk40 += 1
        _tail40 = (f"／判定できなかった {_unk40}本" if _unk40 else "")
        if _skip40:
            _tail40 += f"／**意図して下書きにしている {_skip40}本は数えていない**（ops/intentional_drafts.tsv）"
        if _bad40:
            add("R40 記事が読者に見えているか", "BROKEN",
                f"**公開したはずなのに読者に見えていない記事が {len(_bad40)}本**: "
                + "／".join(f"{_v} {_i} {_t[:20]}" for _i, _v, _t in _bad40[:3])
                + " → note で下書きを開いて公開する（code からはできない＝A1）" + _tail40)
        elif _age40 > 14:
            add("R40 記事が読者に見えているか", "STALE",
                f"前回の確認から **{int(_age40)}日** 経っている（{_n40}本ぶん） → `bash ops/check_public.sh`")
        else:
            add("R40 記事が読者に見えているか", "OK",
                f"確認した {_n40}本はすべて読者に見えている（{int(_age40)}日前に確認）" + _tail40)
except Exception as _e40:
    add("R40 記事が読者に見えているか", "STALE", f"判定不能: {type(_e40).__name__} {str(_e40)[:60]}")

# R41 集客が止まっていないか: フォロワーを増やす施策（_cowork_growth.py）が動き続けているか。
# 2026-10-07 に分かったこと: この施策は 7/25→7/28 で **39→47（+8）** と実際に数字を動かした
# 唯一のものなのに、**日次に載っていなかったので70日間止まっていた**。
# マガジン196本・英語141本・フォロー導線・#毎日note と同じ型＝道具はあるのに繋がっていない。
# 止まったこと自体に誰も気づかなかったのが本質なので、**数字が動いているかを機械で見る**。
# 判定: ops/follower_log.tsv が無い→STALE（測っていない）。
#       最新が7日より前→BROKEN（止まっている）。
#       直近2週間でフォロワーが1人も増えていない→BROKEN（効いていない＝やり方を変える）。
try:
    _f41 = os.path.join(ROOT, "ops", "follower_log.tsv")
    if not os.path.exists(_f41):
        add("R41 集客が止まっていないか", "STALE",
            "**フォロワー数を一度も記録していない**（7月の実績はログに埋もれているだけ）"
            " → 朝の便に `_cowork_growth.py` を入れた。次の便から記録が始まる")
    else:
        _rows41 = []
        for _ln in open(_f41, encoding="utf-8").read().splitlines():
            if _ln.startswith("#") or _ln.startswith("date\t"):
                continue
            _p = _ln.split("\t")
            if len(_p) >= 2 and _p[0][:4].isdigit():
                _num = re.search(r"(\d[\d,]*)", _p[1] or "")
                _rows41.append((_p[0], int(_num.group(1).replace(",", "")) if _num else None))
        if not _rows41:
            add("R41 集客が止まっていないか", "STALE", "記録はあるが数が読めない")
        else:
            _last41 = _rows41[-1]
            _age41 = (datetime.date.today() - datetime.date(*map(int, _last41[0].split("-")))).days
            _nums41 = [n for _d, n in _rows41 if n is not None]
            _recent = [(d, n) for d, n in _rows41 if n is not None
                       and (datetime.date.today() - datetime.date(*map(int, d.split("-")))).days <= 14]
            if _age41 > 7:
                add("R41 集客が止まっていないか", "BROKEN",
                    f"**{_age41}日間ぶん記録が無い＝集客が止まっている**（最後は {_last41[0]} の {_last41[1]}人）"
                    " → 朝の便が回っていない。`bash ops/cowork_run.sh` の実行状況を見る")
            elif len(_recent) >= 3 and _recent[-1][1] is not None and _recent[0][1] is not None:
                # ★2026-10-07 オーナーが目標を決めた: **1日ひとり獲得**。
                #   「増えた/増えない」ではなく、**1日1人に届いているか**で見る。
                _days = max(1, (datetime.date(*map(int, _recent[-1][0].split("-")))
                                - datetime.date(*map(int, _recent[0][0].split("-")))).days)
                _gain = _recent[-1][1] - _recent[0][1]
                _pace = _gain / _days
                if _pace < 1.0:
                    add("R41 集客が止まっていないか", "BROKEN",
                        f"**目標1日1人に届いていない**（{_recent[0][0]} {_recent[0][1]}人 → "
                        f"{_recent[-1][0]} {_recent[-1][1]}人＝{_days}日で{_gain:+}人／1日あたり {_pace:.2f}人）"
                        " → フォローの手数を増やすか、届く面を変える")
                else:
                    add("R41 集客が止まっていないか", "OK",
                        f"**1日{_pace:.2f}人（目標1人）** {_recent[0][0]} {_recent[0][1]}人 → "
                        f"{_recent[-1][0]} {_recent[-1][1]}人")
            else:
                _d41 = (f"（{_recent[0][0]} {_recent[0][1]}人 → {_recent[-1][0]} {_recent[-1][1]}人）"
                        if len(_recent) >= 2 else "")
                add("R41 集客が止まっていないか", "OK",
                    f"フォロワー {_nums41[-1]}人・{_age41}日前に記録あり{_d41}")
except Exception as _e41:
    add("R41 集客が止まっていないか", "STALE", f"判定不能: {type(_e41).__name__} {str(_e41)[:60]}")

# R42 英語ページが止まっていないか: North Star は「海外の読者に読まれること」で、
# **海外の人は note に来ない**。届く場所は apps/toyama-guide/ の英語ページのほう。
# 2026-10-08 に分かったこと: その生成が **2026-09-23 で止まっていて、36本ぶん抜けていた**。
# 「作ってあるが繋がっていない」型の9件目で、しかも**目標に直接効く経路**だった。
# 判定: 公開済みの note 記事のうち、英語ページが無いものが一定数あれば BROKEN。
#       sitemap に入っていないページがあっても BROKEN（公開しても見つけてもらえない）。
try:
    import glob as _g42
    _guide = os.path.join(ROOT, "apps/toyama-guide")
    _smf = os.path.join(ROOT, "apps/ai-agency-hp/sitemap.xml")
    if not os.path.isdir(_guide):
        add("R42 英語ページが止まっていないか", "STALE", "apps/toyama-guide/ が無い＝未検査")
    else:
        _pages = [os.path.basename(x) for x in _g42.glob(os.path.join(_guide, "*.html"))]
        _en = [x for x in _pages if x.startswith("en-")]
        # sitemap に入っていないページ
        _notin = []
        if os.path.exists(_smf):
            _sm = open(_smf, encoding="utf-8").read()
            _locs = set(re.findall(r"<loc>(.*?)</loc>", _sm))
            _base = {os.path.basename(u) for u in _locs}
            _notin = [x for x in _pages if x not in _base and x != "index.html"]
        # 直近に書いた記事に対して英語ページがどれだけあるか（本数で見る）
        _recent_arts = [os.path.basename(x) for x in
                        _g42.glob(os.path.join(ROOT, "CMO/outputs/*note記事*.md"))]
        _recent_arts = sorted(_recent_arts)[-40:]
        if _notin:
            add("R42 英語ページが止まっていないか", "BROKEN",
                f"**sitemap に入っていない英語ページが {len(_notin)}本**（例:{_notin[0][:40]}）"
                " → `python3 apps/toyama-guide/gen_sitemap.py` で入れる。"
                "公開していても検索から見つけてもらえない")
        elif len(_en) < 150:
            add("R42 英語ページが止まっていないか", "BROKEN",
                f"英語ページが {len(_en)}本しか無い → 生成が止まっている可能性。"
                " `python3 EN/build_pages_from_articles.py --since <日付> --go` のあと "
                "`EN/deploy_wave_pages.py`")
        else:
            add("R42 英語ページが止まっていないか", "OK",
                f"英語ページ {len(_en)}本（全{len(_pages)}ページ）がすべて sitemap に入っている")
except Exception as _e42:
    add("R42 英語ページが止まっていないか", "STALE", f"判定不能: {type(_e42).__name__} {str(_e42)[:60]}")

# R43 ブラウザ操作が素の python3 で呼ばれていないか:
# 2026-10-08 に日次ログ(publish_2026-10-08_080005.log)で `ModuleNotFoundError: No module named
# 'playwright'` が出ていた。原因は **publish_to_note.py だけが $PYBIN（~/.note_venv/bin/python）で
# 呼ばれ、ほかのブラウザ操作は全部 `python3`（macOS 既定の 3.9）で呼ばれていた**こと。
# 公開だけ通るので表からは動いて見えるが、実際には毎日
#   フォロー（＝オーナーが何度も「フォロワー増やして」と言っていた）／コメント取得と返信の投稿／
#   閲覧数の取得／公開状態の確認
# が「実行はされるが必ず失敗する」状態だった。「作ってあるが繋がっていない」型の**10件目**。
# 判定: playwright を import するスクリプトが、シェルから `python3 ...` で呼ばれていたら BROKEN。
try:
    import glob as _g43
    _pw = set()
    for _f in _g43.glob(os.path.join(ROOT, "ops/*.py")) + \
              _g43.glob(os.path.join(ROOT, "CDO/outputs/note_publisher/*.py")):
        try:
            if "playwright" in open(_f, encoding="utf-8", errors="replace").read():
                _pw.add(os.path.relpath(_f, ROOT))
        except Exception:
            pass
    _bad = []
    for _sh in sorted(_g43.glob(os.path.join(ROOT, "ops/*.sh"))):
        _txt = open(_sh, encoding="utf-8", errors="replace").read()
        for _ln_no, _ln in enumerate(_txt.split("\n"), 1):
            if _ln.lstrip().startswith("#"):
                continue
            if "python3" not in _ln:
                continue
            for _t in _pw:
                if _t in _ln and re.search(r"(^|[^A-Za-z0-9_.\$\"/])python3\s", _ln):
                    _bad.append(f"{os.path.basename(_sh)}:{_ln_no} {os.path.basename(_t)}")
                    break
    if _bad:
        add("R43 ブラウザ操作の python 取り違え", "BROKEN",
            f"**playwright を使うスクリプトが素の python3 で呼ばれている箇所が {len(_bad)}件**"
            f"（例: {_bad[0]}） → `. \"$(dirname \"$0\")/_pybin.sh\"` を読み込んで `\"$PYBIN\"` で呼ぶ。"
            "macOS 既定の python3 には playwright が入っていないので、**毎回だまって失敗する**")
    else:
        add("R43 ブラウザ操作の python 取り違え", "OK",
            f"ブラウザを使う {len(_pw)}本は、シェルから素の python3 では呼ばれていない")
except Exception as _e43:
    add("R43 ブラウザ操作の python 取り違え", "STALE", f"判定不能: {type(_e43).__name__} {str(_e43)[:60]}")

# R44 macOS の Python 3.9 で落ちる型注釈が無いか:
# オーナーの Mac の既定は Python 3.9 で、`str | None` という書き方は 3.10 からの構文。
# 3.9 では **import した瞬間ではなく def を実行した瞬間** に
# `TypeError: unsupported operand type(s) for |: 'type' and 'NoneType'` で落ちる。
# 実際に落ちていた: 2026-10-08 `check_public_all.py`(公開状態の確認) ／
# 2026-10-09 `auto_reply_comments.py`(コメント自動返信) ／ `fetch_note_stats.py`(閲覧数)。
# **閲覧数が一度も取れていない**理由の片方がこれだった（もう片方は R43 の python 取り違え）。
# 直し方は1行＝ファイル冒頭（docstring の直後）に `from __future__ import annotations`。
# これで注釈は文字列のまま評価されないので 3.9 でも通る。
try:
    import glob as _g44
    _bad44 = []
    for _f in sorted(_g44.glob(os.path.join(ROOT, "ops/*.py")) +
                     _g44.glob(os.path.join(ROOT, "CDO/outputs/note_publisher/*.py")) +
                     _g44.glob(os.path.join(ROOT, "EN/*.py"))):
        try:
            _s44 = open(_f, encoding="utf-8", errors="replace").read()
        except Exception:
            continue
        if "from __future__ import annotations" in _s44:
            continue
        for _i44, _ln44 in enumerate(_s44.split("\n"), 1):
            if _ln44.lstrip().startswith("#"):
                continue
            if (re.search(r"def\s+\w+\([^)]*:\s*[\w\.\[\]]+\s*\|\s*[\w\.\[\]]+", _ln44) or
                    re.search(r"->\s*[\w\.\[\]]+\s*\|\s*[\w\.\[\]]+", _ln44) or
                    re.search(r"^\s*\w+\s*:\s*[\w\.\[\]]+\s*\|\s*None\s*=", _ln44)):
                _bad44.append(f"{os.path.relpath(_f, ROOT)}:{_i44}")
                break
    if _bad44:
        add("R44 Python3.9で落ちる型注釈", "BROKEN",
            f"**`X | None` を使っていて `from __future__ import annotations` が無いファイルが "
            f"{len(_bad44)}本**（例: {_bad44[0]}） → Mac の既定 python3 は 3.9 で、"
            "**def を実行した瞬間に TypeError で落ちる**。docstring の直後に1行足す")
    else:
        add("R44 Python3.9で落ちる型注釈", "OK",
            "`X | None` を使うファイルはすべて `from __future__ import annotations` 済み")
except Exception as _e44:
    add("R44 Python3.9で落ちる型注釈", "STALE", f"判定不能: {type(_e44).__name__} {str(_e44)[:60]}")

# R45 記事が黙って消えていないか:
# 2026-10-10 に実際に起きた。Mac 側の「自動バックアップ」が
# `merge: sync with origin before auto-backup` というコミットを作り、**origin の中身を取り込まずに潰した**。
# 失われたもの＝記事の .md 5本／サムネ 5枚／_verified.txt の 5行／台帳の 5行／STATE.md／
# `ops/_pybin.sh`／R43・R44／Python3.9 の修正3ファイル。published_registry も 247→244 に巻き戻った。
# **公開済みの記事がリポジトリから消えても、note 側には残る**ので、気づく手段が無かった。
# 記事の .md は**消えることがあってはならない**（公開後は drafts/published へ move されるだけ）。
# 判定: 直近のコミット履歴で削除された記事 .md のうち、いまワークツリーに存在しないものがあれば BROKEN。
try:
    import subprocess as _sp45
    _dead = []
    _out45 = _sp45.run(
        # ★ここは3回まちがえた。全部そろって初めて拾える:
        #   core.quotepath=false … 日本語パスが 8進エスケープされて grep が外れる（最初これで0件だった）
        #   --full-history -m    … **merge コミットは既定で差分を出さない**。今回の事故は merge で起きた
        #   drafts/ も対象       … 公開後は drafts/published へ move されるので、そちらも見る
        ["git", "-c", "core.quotepath=false", "log", "--full-history", "-m",
         "--diff-filter=D", "--name-only", "--pretty=format:", "-n", "120",
         "--", "CMO/outputs/", "drafts/queue/", "drafts/published/"],
        cwd=ROOT, capture_output=True, text=True, timeout=30).stdout
    _cand = {x.strip() for x in _out45.split("\n")
             if x.strip().endswith(".md") and "note記事" in x}
    # 現存するファイル名を**再帰で**集める。move 先は published だけではない＝
    # rejected_topicdup/ skipped_duplicate/ CMO/outputs/_shelved/ にも正しく置かれる
    # （最初これを見ておらず、意図的に棚上げした記事を「消えた」と誤報した）
    _alive = set()
    for _root45 in (os.path.join(ROOT, "CMO/outputs"), os.path.join(ROOT, "drafts")):
        for _dp, _dn, _fn in os.walk(_root45):
            for _f45 in _fn:
                if _f45.endswith(".md"):
                    _alive.add(_f45)
    # ★2026-11-18 追加: **書き直してファイル名を変えたものを除外する。**
    #   R45 が守りたいのは「事故で消えた＝気づく手段が無い」ケース。
    #   書き直しは正しくやった仕事なのに、元の名前が残らないので同じ形で鳴っていた
    #   （置き傘＝2026-09-20。cowork が2便続けて報告した）。
    #   ⚠️**黙って除外はしない**＝ops/intentional_rewrites.tsv に
    #   「消えた名前／書き直し後の名前／コミット／理由」を人が書いた行だけを外す。
    _rewritten = {}
    try:
        with open(os.path.join(ROOT, "ops/intentional_rewrites.tsv"), encoding="utf-8") as _fh45:
            for _l45 in _fh45:
                _l45 = _l45.rstrip("\n")
                if not _l45.strip() or _l45.startswith("#") or _l45.startswith("deleted_md"):
                    continue
                _c45 = _l45.split("\t")
                if len(_c45) >= 2 and _c45[0].strip():
                    _rewritten[_c45[0].strip()] = _c45[1].strip()
    except OSError:
        pass
    _skipped45 = 0
    for _base in sorted({os.path.basename(x) for x in _cand}):   # パス違いの二重計上を防ぐ
        if _base in _alive:
            continue
        _rep = _rewritten.get(_base)
        # 書き直し後のファイルが**実在するときだけ**除外する
        # （登録しただけで中身が無ければ、それは事故なので鳴らす）
        #
        # ★2026-11-28 追加: **移動先がリポジトリの別の場所でもよいことにした。**
        #   きっかけ＝`2026-05-28_note記事_高岡_サムネ生成プロンプト.md` は**記事ではなく**
        #   サムネ生成用のプロンプトで、`## タイトル` も `## 本文` も無いのに
        #   ファイル名が `note記事_` で始まるせいで記事として数えられていた。
        #   CDO（プロンプトの置き場）へ `git mv` したが、_alive は
        #   **CMO/outputs と drafts の下しか見ない**ので「消えた」と鳴った。
        #   ⚠️**黙って通さない**＝tsv の2列目に**パスを書いた行だけ**、そのパスの実在を見る。
        #   （基本は従来どおり「書き直し後のファイル名が記事の置き場に在ること」）
        if _rep and (_rep in _alive
                     or ("/" in _rep and os.path.isfile(os.path.join(ROOT, _rep)))):
            _skipped45 += 1
            continue
        _dead.append(_base)
    if _dead:
        add("R45 記事が黙って消えていないか", "BROKEN",
            f"**履歴では削除されたのに、どこにも残っていない記事が {len(_dead)}本**"
            f"（例: {_dead[0][:40]}…） → `git log --diff-filter=D -- CMO/outputs/` で消したコミットを特定し、"
            "`git checkout <その前のコミット> -- <パス>` で戻す。"
            "**公開済みでも note 側には残るので、ここで気づかないと誰も気づけない**")
    else:
        add("R45 記事が黙って消えていないか", "OK",
            f"直近120コミットで削除された記事 {len({os.path.basename(x) for x in _cand})}本は、すべて move 先に実在する"
            + (f"／**書き直して名前が変わった {_skipped45}本は数えていない**"
               "（ops/intentional_rewrites.tsv・書き直し後の実在を確認済み）" if _skipped45 else ""))
except Exception as _e45:
    add("R45 記事が黙って消えていないか", "STALE", f"判定不能: {type(_e45).__name__} {str(_e45)[:60]}")

# R46 公開したのに台帳に無い記事:
# 2026-10-15 に**同じ記事を2回公開してしまった**。八戸せんべい汁が 10-14 と 10-15 の両方で出て、
# note 上に2本ある（`n8f9a9e90ea57` と `n26bb822c8847`）。
# 起きたこと＝**10-14 の公開が記録されずに失われた**。registry への追記も、
# キュー→published の move も残らず、翌朝キューに残ったまま再公開された。
# note 側の重複ゲートは「note検索でヒットなし」で通している＝**前日の記事はまだ検索に載らない**ので、
# あのゲートでは翌日の重複を止められない。
# 判定: 公開ログに出た note ID（`最終URL: .../notes/<id>/publish/`）が registry に無ければ BROKEN。
#       **記録が落ちた瞬間に分かる**＝翌朝もう一度出す前に気づける。
try:
    import glob as _g46
    _ids46 = {}
    for _lf in sorted(_g46.glob(os.path.join(ROOT, "ops/logs/publish_*.log")))[-30:]:
        try:
            _txt46 = open(_lf, encoding="utf-8", errors="replace").read()
        except Exception:
            continue
        for _m46 in re.finditer(r"最終URL: https://editor\.note\.com/notes/(n[0-9a-f]{12})/publish/", _txt46):
            _ids46.setdefault(_m46.group(1), os.path.basename(_lf))
    # ★ここは最初 except で空集合に落としていた。すると**台帳が読めないだけで全件が「無い」**になり、
    #   実際 1本の取りこぼしを **20本** と誤報した。読めないなら「判定できない」と言うのが正しい。
    import json as _json46
    _reg46 = _json46.load(open(os.path.join(ROOT, "CDO/outputs/note_publisher/published_registry.json"),
                               encoding="utf-8"))
    _known46 = {x for r in _reg46 for x in re.findall(r"/n/(n[0-9a-f]{12})", r.get("url", "") or "")}
    # ★2026-11-02: **意図して下書きに戻したものは「台帳に無い」で鳴らさない。**
    #   実例＝`n8f9a9e90ea57`（八戸せんべい汁の重複の片割れ）。
    #   11-02 に下書きへ戻したので、**もう台帳に入れるべきではない**。
    #   入れるとライブに無い記事が台帳に載ることになり、R40 の側で逆に鳴る。
    #   「公開ログに出た」のは事実なので、記録としては `ops/intentional_drafts.tsv` に残る。
    _intentional46 = set()
    _ip46 = os.path.join(ROOT, "ops", "intentional_drafts.tsv")
    if os.path.exists(_ip46):
        for _l in open(_ip46, encoding="utf-8"):
            _l = _l.strip()
            if _l and not _l.startswith("#"):
                _intentional46.add(_l.split("\t")[0].strip())
    _known46 |= _intentional46
    # ★2026-12-13: **有料記事は無料の registry に載らない**（有料の記録＝ログの PAID_PUBLISHED 行と
    #   drafts/paid_published/）。有料テスト1本目 ncfef8e9c0d90 がここで「台帳に無い」と誤報された。
    for _lf in sorted(_g46.glob(os.path.join(ROOT, "ops/logs/publish_*.log")))[-30:]:
        try:
            _known46 |= set(re.findall(r"^PAID_PUBLISHED\t(n[0-9a-f]{12})\t",
                                       open(_lf, encoding="utf-8", errors="replace").read(), re.M))
        except Exception:
            continue
    if not _known46:
        raise RuntimeError("公開台帳からURLが1本も読めない")
    _lost46 = [(k, v) for k, v in _ids46.items() if k not in _known46]
    if not _ids46:
        add("R46 公開したのに台帳に無い", "STALE", "公開ログに最終URLの行が無い＝未検査")
    elif _lost46:
        add("R46 公開したのに台帳に無い", "BROKEN",
            f"**公開ログに出たのに台帳に無い note が {len(_lost46)}本**"
            f"（{_lost46[0][0]} / {_lost46[0][1]}） → **記録が落ちている**。"
            "このままだとキューに残った記事が翌朝もう一度公開される"
            "（note の重複ゲートは前日の記事をまだ検索で拾えない）。"
            "note 側を見て、要らないほうを消し、残すほうを registry に入れる")
    else:
        add("R46 公開したのに台帳に無い", "OK",
            f"直近30便の公開ログに出た {len(_ids46)}本は、すべて公開台帳にある"
            + (f"／**意図して下書きに戻した {len(_intentional46)}本は数えていない**"
               "（ops/intentional_drafts.tsv）" if _intentional46 else ""))
except Exception as _e46:
    add("R46 公開したのに台帳に無い", "STALE", f"判定不能: {type(_e46).__name__} {str(_e46)[:60]}")

# R47 「反映した」と記録したのにライブに無い編集: 2026-10-25 に cowork が実測で見つけた。
# `_note_safety.save_published` が本文を打った直後に /publish/ へ遷移しており、
# **エディタの「一時保存」を押していなかったので編集が捨てられていた**。
# 台帳には UPDATED と書かれるので、こちらからは「やった」ように見える。実測:
#   フォロー導線 156本 UPDATED → **ライブに有るのは 0本**
#   クレジット   74本 done    → **40本がライブに無い**（＝CC BY/BY-SA の表示義務が未達）
#   英語        97本 UPDATED → **77本がライブに無い**（2026-11-04 に実測で判明）
# この型（台帳は done、実物は未反映）はマガジン196本・英語141本・タグ25本と**同じ**で、
# 繰り返している。**台帳を信じない。実物と突き合わせた記録だけを見る。**
#
# ★2026-11-04: **フォローだけを数えていたので、英語の77本に気づけなかった。**
#   cowork は「english_live_recheck.tsv も数えてほしい」と言ってきたが、
#   **1つずつ足していくと、次に増えた台帳でまた同じことが起きる。**
#   → `ops/*_live_recheck.tsv` を**全部まとめて**数える。新しい照合ファイルが増えたら自動で入る。
#   いまあるのは credit / english / follow の3つ。
try:
    _f47s = sorted(_g46.glob(os.path.join(ROOT, "ops", "*_live_recheck.tsv")))
    if not _f47s:
        add("R47 反映したはずの編集がライブに無い", "STALE",
            "実測ファイルが1つも無い＝**測っていない**（台帳の UPDATED は実物を見ていない）")
    else:
        _tot_live = _tot_not = 0
        _per47 = []
        _oldest47 = 0.0
        for _f47 in _f47s:
            _live = _not = 0
            for _ln in open(_f47, encoding="utf-8").read().splitlines():
                if _ln.startswith("#"):
                    continue
                _p47 = _ln.split("\t")
                if len(_p47) < 2:
                    continue
                _v47 = _p47[1].strip()
                if _v47 == "LIVE_OK":
                    _live += 1
                elif _v47 == "NOT_LIVE":
                    _not += 1
            _tot_live += _live
            _tot_not += _not
            _oldest47 = max(_oldest47, (time.time() - os.path.getmtime(_f47)) / 86400)
            if _not:
                _per47.append(f"{os.path.basename(_f47).replace('_live_recheck.tsv', '')} {_not}本")
        if _tot_not:
            add("R47 反映したはずの編集がライブに無い", "BROKEN",
                f"**台帳では反映済みなのに、ライブ本文に無い記事が {_tot_not}本**"
                f"（{' / '.join(_per47)}／実測できたうち LIVE_OK {_tot_live}本）→ "
                "保存の不具合は修正済みなので、NOT_LIVE の分を done 台帳から外して再実行する。"
                "**再実行のたびにログアウトAPIで本文を照合し、見えたものだけ UPDATED にする**")
        elif _oldest47 > 14:
            add("R47 反映したはずの編集がライブに無い", "STALE",
                f"前回の実測から **{int(_oldest47)}日** 経っている（{_tot_live}本ぶん）")
        else:
            add("R47 反映したはずの編集がライブに無い", "OK",
                f"実測した {_tot_live}本はすべてライブ本文に反映されている"
                f"（{len(_f47s)}種類の台帳・{int(_oldest47)}日前までに実測）")
except Exception as _e47:
    add("R47 反映したはずの編集がライブに無い", "STALE", f"判定不能: {type(_e47).__name__} {str(_e47)[:60]}")

# R48 本文に混ざった非日本語・非ラテン文字: 2026-10-31 のブロック塀の初稿に **`одну`（キリル文字）**
# が入っていた。「道が一本の通路として見える」の「一本」が、書いている途中でロシア語の単語に
# 化けていた。**R36（英文の有無）でも R37（字数）でも拾えない**＝どちらも「有るか」「長いか」しか
# 見ていないので、日本語の中に別の文字体系が1語混ざっても両方 OK で通る。
# note に出れば読者には**文字化けか誤植**に見える（A5＝適当なものを出さない、に触れる）。
# 見るのは本文ブロックだけ。キリル・ギリシャ・アラビア・ヘブライ・ハングル・タイ・デーヴァナーガリー。
# ※中国語（漢字）は日本語と同じ字を使うので判定できない。ここでは見ない。
# ※ハングルは CDO の中国語/韓国語マガジンでは正当だが、`CMO/outputs/*note記事*` には入らない。
try:
    import glob as _g48
    _BAD48 = re.compile(r"[Ѐ-ӿͰ-Ͽ؀-ۿ֐-׿"
                        r"가-힯฀-๿ऀ-ॿ]+")
    _hit48, _tot48 = [], 0
    for _p48 in sorted(_g48.glob(os.path.join(ROOT, "CMO/outputs/*note記事*.md"))):
        _t48 = open(_p48, encoding="utf-8").read()
        _b48 = re.search(r"##\s*本文.*?\n```\n(.+?)\n```", _t48, re.S)
        if not _b48:
            continue
        _tot48 += 1
        # ★2026-11-23 拡張: **本文ブロックの外（記事情報・事実検証ノート）も見る。**
        #   2026-11-01 の牛たんで、記事情報の欄に `избег` が紛れた。
        #   R48 は本文しか見ていなかったので**素通りした**。
        #   公開されないメタ欄でも、**次のセッションが読む記録**なので誤字は困る。
        #   本文と同じ扱いで数える（クレジット行だけは下で外す）。
        _outside48 = _BAD48.findall(_t48.replace(_b48.group(1), ""))
        if _outside48:
            _hit48.append((os.path.basename(_p48) + "(本文外)", _outside48[:3]))
        # ★見出し画像のクレジット行は外す＝**撮影者名はどの文字体系でもありうる**
        #   （2026-08 の蚊取り線香は撮影者名が `مانفی`）。CC の表示義務は
        #   **名前をそのまま書くこと**なので、ここを直すのは間違い。
        _keep48 = "\n".join(_l for _l in _b48.group(1).split("\n")
                            if "見出し画像" not in _l and not _l.strip().startswith("http"))
        _f48 = _BAD48.findall(_keep48)
        if _f48:
            _hit48.append((os.path.basename(_p48), _f48[:3]))
    if not _hit48:
        add("R48 本文の文字体系の混入", "OK",
            f"記事 {_tot48}本の本文に、キリル・ギリシャ・アラビア等の混入なし")
    else:
        add("R48 本文の文字体系の混入", "BROKEN",
            f"**{len(_hit48)}本の本文に日本語でも英語でもない文字が混ざっている**（読者には誤植に見える）"
            f" 例: {' / '.join(f'{n[:28]}…={chr(44)}'.join([]) or f'{n[:28]} → {w}' for n, w in _hit48[:3])}"
            " → 該当語をその場で日本語に直す（置換前に `grep -n` で前後の空白を確かめる）")
except Exception as _e48:
    add("R48 本文の文字体系の混入", "STALE", f"判定不能: {type(_e48).__name__} {str(_e48)[:60]}")

# R49 英語見出しの型が2本続いていないか（A6 の機械化）: 2026-10-31 のお取り寄せ㉔の初稿が
# `There Is No Single Serving` で、直前の㉓が `There Is No Step for Taking Things Out` ＝
# **`There Is No` が2本続いていた**。A6（同パターンの英語要約2連続NG）そのものだが、
# **記事を1本だけ見ていると絶対に気づけない**（前の記事と並べないと判定できない）。
# R17 は日本語の文体の反復を見ているので、英語見出しの先頭は拾っていなかった。
# 判定＝日付順に並べて、隣り合う2本の `【English】` 見出しの**先頭3語が一致**したら BROKEN。
# 直近30本だけ見る（古い分を今から直す話ではなく、次の1本を止めるための検査）。
try:
    import glob as _g49
    _rows49 = []
    for _p49 in sorted(_g49.glob(os.path.join(ROOT, "CMO/outputs/*note記事*.md")))[-30:]:
        _t49 = open(_p49, encoding="utf-8").read()
        _m49 = re.search(r"【English】\s*(.+)", _t49)
        if not _m49:
            continue
        _w49 = re.findall(r"[A-Za-z']+", _m49.group(1).lower())
        if _w49:
            _rows49.append((os.path.basename(_p49), _w49[:3]))
    _dup49 = [(_rows49[_i - 1][0], _rows49[_i][0], " ".join(_rows49[_i][1]))
              for _i in range(1, len(_rows49))
              if len(_rows49[_i][1]) == 3 and _rows49[_i][1] == _rows49[_i - 1][1]]
    if not _rows49:
        add("R49 英語見出しの2連続", "STALE", "直近30本に `【English】` 見出しが見つからない")
    elif _dup49:
        add("R49 英語見出しの2連続", "BROKEN",
            f"**英語見出しの先頭3語が同じ記事が隣り合っている {len(_dup49)}組**（A6＝同パターン2連続NG）"
            f" 例: 「{_dup49[0][2]}」= {_dup49[0][0][:26]} と {_dup49[0][1][:26]}"
            " → 後ろの1本の見出しを別の構文に書き換える")
    else:
        add("R49 英語見出しの2連続", "OK",
            f"直近 {len(_rows49)}本の英語見出しは、隣り合うもので先頭3語が重なっていない")
except Exception as _e49:
    add("R49 英語見出しの2連続", "STALE", f"判定不能: {type(_e49).__name__} {str(_e49)[:60]}")


# R50 集客の枠を再訪で捨てていないか: 2026-11-19 の便は **14人試して 11人が already-following**
# ＝1便の上限14枠のうち11枠を、**すでにフォローしている人をもう一度訪ねる**のに使っていた。
# 原因は `_cowork_growth.py` の discover() が除外していたのが `TARGETS`（手書きの固定リスト）だけで、
# **過去に discover 経由でフォローした人がどこにも記録されていなかった**こと。
# R41 は結果（フォロワーの増え方）だけを見るので、**なぜ増えないのか**は分からなかった。
# → `ops/followed_handles.tsv` に残して除外するよう直した。この検査はその回帰防止。
#
# ★2026-11-20 作り直し: 初版は publish ログの `DONE ` 行を数えていたが、
#   **`ops/cowork_run.sh` は成功した便の出力を `tail -4` しか残さない**。
#   DONE 行が丸ごと残るのは「0人でした」の分岐に入った日だけなので、
#   **初版は失敗した日の古いログしか見られず、直った翌日も BROKEN のままだった**（実際そうなった）。
#   → **`ops/follower_log.tsv` を見る**。1日1行で `new_follows`（実際にフォローできた人数）と
#     `tried`（試した人数）が入っている＝この検査が知りたいことそのもの。
try:
    _rows50 = []
    _f50 = os.path.join(ROOT, "ops", "follower_log.tsv")
    for _ln in (open(_f50, encoding="utf-8").read().splitlines() if os.path.exists(_f50) else []):
        if not _ln.strip() or _ln.startswith("#"):
            continue
        _c50 = _ln.split("\t")
        if len(_c50) < 4 or _c50[0] == "date":
            continue
        try:
            _rows50.append((_c50[0], int(_c50[2]), int(_c50[3])))
        except ValueError:
            continue
    if not _rows50:
        add("R50 集客の枠を再訪で捨てていないか", "STALE",
            "ops/follower_log.tsv に読める行が無い＝**集客の便が走っていない**か、記録の形が変わった")
    else:
        _d50, _got50, _try50 = _rows50[-1]
        _age50 = (datetime.date.today() - datetime.date.fromisoformat(_d50)).days
        if _age50 > 2:
            add("R50 集客の枠を再訪で捨てていないか", "STALE",
                f"最後の記録が **{_d50}（{_age50}日前）**＝集客の便が走っていない")
        elif _try50 >= 5 and _got50 * 4 < _try50:
            add("R50 集客の枠を再訪で捨てていないか", "BROKEN",
                f"**{_d50}: 試した {_try50}人のうち、実際にフォローできたのは {_got50}人**"
                "（枠が足りないのではなく**枠を捨てている**）→ "
                "`ops/followed_handles.tsv` に触った相手が追記されているか確認する"
                "（追記されていれば discover が次便で除外する）")
        else:
            add("R50 集客の枠を再訪で捨てていないか", "OK",
                f"{_d50}: 試した {_try50}人のうち {_got50}人に実際にフォローできた"
                "＝枠は新しい相手に使えている")
except Exception as _e50:
    add("R50 集客の枠を再訪で捨てていないか", "STALE", f"判定不能: {type(_e50).__name__} {str(_e50)[:60]}")
# R51 note のログインが切れていないか: 2026-11-24、オーナーが Mac で `publish_today.sh` を回したら
# **「✗ note にログインしていない状態です」で公開0件**だった。記事はキューに残った（ガードは効いた）。
# ★問題は**気づくのが遅れる形**だったこと＝11-21〜23 は**キューが空**だったので公開を試みておらず、
#   ログインが切れていても**ログに何も出なかった**。「公開0件」が
#   「キューが空だった」のか「ログインが切れていた」のか、**報告からは区別がつかない。**
# ★`ops/cowork_run.sh` は検知して報告の先頭に警告を出す作りになっている（login_fail）。
#   この検査は、その警告と publish ログを**恒常的に見張る**ぶん。
# 直し方（オーナーの Mac で1回）: `cd ~/agent-team-run && bash ops/publish_today.sh --login`
try:
    import glob as _g51
    _MARK51 = ("ログインしていない", "初回ログインがまだ", "noteログイン切れ")
    _logs51 = sorted(_g51.glob(os.path.join(ROOT, "ops/logs/publish_*.log")))
    _hit51 = None
    for _f51 in reversed(_logs51):          # 新しいほうから、公開を試みた便を1つ探す
        _t51 = open(_f51, encoding="utf-8", errors="replace").read()
        if "公開:" not in _t51 and "公開 " not in _t51:
            continue
        _hit51 = (os.path.basename(_f51), any(_m in _t51 for _m in _MARK51))
        break
    # cowork の報告（outbox / processed）にも警告が残る
    _rep51 = []
    for _d51 in ("ops/outbox", "ops/processed"):
        _rep51 += _g51.glob(os.path.join(ROOT, _d51, "*_cowork_code.yaml"))
    _rep_hit51 = None
    for _f51 in sorted(_rep51)[::-1][:6]:   # 直近6通だけ見る
        _t51 = open(_f51, encoding="utf-8", errors="replace").read()
        if any(_m in _t51 for _m in _MARK51):
            _rep_hit51 = os.path.basename(_f51)
            break
    if _hit51 is None and _rep_hit51 is None:
        add("R51 noteログインの生存", "STALE",
            "**公開を試みた便が見つからない**＝キューが空の日が続いている。"
            "ログインが切れていても分からない状態（ログには何も出ない）")
    elif (_hit51 and _hit51[1]) or _rep_hit51:
        _who = _rep_hit51 or _hit51[0]
        add("R51 noteログインの生存", "BROKEN",
            f"**note のログインが切れている**（{_who}）→ 公開は0件のまま進まない。"
            "オーナーの Mac で `cd ~/agent-team-run && bash ops/publish_today.sh --login` を1回。"
            "**記事はキューに残るので失われない**")
    else:
        add("R51 noteログインの生存", "OK",
            f"直近に公開を試みた便（{_hit51[0]}）にログイン切れの警告は出ていない")
except Exception as _e51:
    add("R51 noteログインの生存", "STALE", f"判定不能: {type(_e51).__name__} {str(_e51)[:60]}")



# R52 本文の記号:
# 2026-11-29 にオーナーから「記事の文章が読みづらい／修正して欲しい」と指摘されて作った。
# 数えたら **11月の記事は本文の行の49%（最新は78%）が `★` で始まり、84%が太字**だった。
# **5月〜10月26日の410本は 0%**＝元のスタイルではなく、**2026-10-27 から code が持ち込んだ癖**。
# `★` `★★` `★★★` は**検証ノートで使う自分用の強調の段階**で、**読者には意味が伝わらない。**
# ★★★**これは語数のような曖昧な指標ではない**＝**本文ブロックの `★` は、常に誤り。**
#   （同じ日に「検索語が4語以上なら警告」という検査を作って**取り下げた**。
#     あちらは `薬缶` のような正しい語まで鳴ったが、こちらは誤検知しようがない）
# 直す道具: `python3 ops/clean_body_markup.py --go`（md）
#           `bash ops/fix_body_markup.sh --all`（公開済みの note 側）
try:
    _bad52 = []
    for _f52 in sorted(glob.glob(os.path.join(ROOT, "CMO/outputs/*note記事*.md"))):
        try:
            _s52 = open(_f52, encoding="utf-8").read()
        except OSError:
            continue
        _m52 = re.search(r"##\s*本文\s*\n+```\s*\n(.*?)\n```", _s52, re.S)
        if _m52 and "★" in _m52.group(1):
            _bad52.append(os.path.basename(_f52)[:-3])
    if _bad52:
        add("R52 本文の記号", "BROKEN",
            f"**本文ブロックに `★` が入っている記事が {len(_bad52)}本**（例: {_bad52[0][:34]}…）"
            " → `★` は検証ノート用の自分用の記号で、**読者には意味が伝わらない**。"
            "`python3 ops/clean_body_markup.py --go` で外す。"
            "**公開済みなら note 側も**＝`bash ops/fix_body_markup.sh --all`")
    else:
        add("R52 本文の記号", "OK",
            f"記事 {len(glob.glob(os.path.join(ROOT, 'CMO/outputs/*note記事*.md')))}本の本文に "
            "`★` の混入なし（読者に見えるのは文章だけ）")
except Exception as _e52:
    add("R52 本文の記号", "STALE", f"判定不能: {type(_e52).__name__} {str(_e52)[:60]}")



# R53 サムネ検索語の重複キー: JP_QUERY に**同じ題材キーが2回**書いてあると、
# 先に当たったほうだけが使われ、**あとから足したほうは一度も動かない**。
# 2026-12-03 に実際にやった: `醤油` のキーが 533行目に既にあり、その1語目が英語の `soy sauce`
# だった。それに気づかず表の末尾に `("醤油", ["醤油", "醤油差し", …])` を足したので、
# 足した語は一度も使われず、**東南アジアの食堂の卓上**（人物・品書き板・業者名つき）が来た。
# ★質が悪いのは、**取得そのものは成功して見える**こと。jpg は落ちてくるし、ログも ✗ を出さない。
#   検品で画像を開くまで、語が効いていないと分からない＝「通ってしまう失敗」。
# 判定: JP_QUERY のキーに重複があれば BROKEN（どちらが勝つかは行の順で決まり、書いた本人は気づけない）。
# ★2026-12-04 に R53 自身の穴を直した。**この検査は自分が見ていない範囲で落ちていた。**
#   元の実装は `^\s*\("([^"]+)",` ＝**行頭のエントリだけ**を数えていた。ところが表の前半は
#   `("火を使わない", "そうめん"), ("そうめん", "そうめん"),` のように**1行に2件**書いてあり、
#   **2件目が一度も数えられていなかった**＝452件のうち94件が検査の外。
#   そしてその見えない側に、実際の重複が3件あった（そうめん／銀杏／甘酒）。
#   いずれも「前半の単文字列エントリ」と「後半の豊かなリスト」の重複で、同じ長さなら先が勝つため
#   **後半のリストが一度も動いていなかった**＝R53 が捕まえるはずだった 2026-12-03 `醤油` と同じ型。
#   ★正規表現で表の構造を数えるのをやめ、**ast で実際の値を読む**（行の並べ方に依存しない）。
try:
    import ast as _ast53, collections as _c53
    _src53 = open(os.path.join(
        ROOT, "CDO/outputs/note_publisher/fetch_thumbnails_wikimedia.py"), encoding="utf-8").read()
    _keys53 = []
    for _n53 in _ast53.parse(_src53).body:
        if isinstance(_n53, _ast53.Assign) and any(
                isinstance(_t53, _ast53.Name) and _t53.id == "JP_QUERY" for _t53 in _n53.targets):
            for _e53x in _ast53.literal_eval(_n53.value):
                _keys53.append(_e53x[0])
    if not _keys53:
        raise RuntimeError("JP_QUERY が読めなかった")
    _dup53 = {k: c for k, c in _c53.Counter(_keys53).items() if c > 1}
    if _dup53:
        _ex53 = ", ".join(f"`{k}`×{c}" for k, c in sorted(_dup53.items(), key=lambda x: -x[1])[:5])
        add("R53 サムネ検索語の重複キー", "BROKEN",
            f"**JP_QUERY に同じキーが2回あるものが {len(_dup53)}種**: {_ex53} → "
            "**先に書いてあるほうだけが使われ、あとのほうは一度も動かない**。"
            "取得は成功して見えるので検品まで気づけない（2026-12-03 の `醤油` がこれ）。"
            "後ろの行を消して、**前の行を直す**")
    else:
        add("R53 サムネ検索語の重複キー", "OK",
            f"JP_QUERY のキー {len(_keys53)}件に重複なし（あとから足した語が死なない）")
except Exception as _e53:
    add("R53 サムネ検索語の重複キー", "STALE", f"判定不能: {type(_e53).__name__} {str(_e53)[:60]}")


# R54 採用サムネが git に入っているか: `thumbnails/` は **.gitignore で丸ごと除外**されていて、
# 普段は GitHub Actions の bot が `git add -f` 相当で入れている。
# そのため **code が手で置いたオーナー実写は `git add -A` では入らない**。
# 2026-12-04 に実害: 白子の昆布焼き（オーナー実写）を置いて `_verified.txt` に載せ、R32 も OK だったが、
# **jpg だけが commit されず**、オーナーの Mac には画像が無かった。
# publisher は「自動サムネ候補: なし」「_verified.txt 未掲載 or _no_auto」と出して
# **note 既定サムネのまま公開**した（`n95346e814311`）。
# ★R32 は「_verified に載っているか」と「ディスクにあるか」しか見ていない＝**この穴を通る**。
#   ディスクにあるのは code のコンテナの中だけで、オーナーの clone には無い。
# 判定: `_verified.txt` に載っている stem のうち、jpg がディスクにあるのに **git の管理下に無い**ものがあれば BROKEN。
try:
    import subprocess as _sp54
    _d54 = os.path.join(ROOT, "CDO/outputs/note_publisher/thumbnails")
    _ver54 = [_l.strip() for _l in open(os.path.join(_d54, "_verified.txt"), encoding="utf-8")
              if _l.strip() and not _l.startswith("#")]
    _tracked54 = set()
    _out54 = _sp54.run(["git", "ls-files", "-z", "CDO/outputs/note_publisher/thumbnails"],
                       cwd=ROOT, capture_output=True, text=True, timeout=30)
    for _f in _out54.stdout.split("\0"):
        if _f.endswith(".jpg"):
            _tracked54.add(os.path.basename(_f)[:-4])
    _miss54 = [_st for _st in _ver54
               if os.path.exists(os.path.join(_d54, _st + ".jpg")) and _st not in _tracked54]
    if _miss54:
        add("R54 採用サムネが git に入っているか", "BROKEN",
            f"**採用済みなのに git に入っていない画像が {len(_miss54)}本**: {_miss54[0][:40]}… → "
            "`thumbnails/` は .gitignore で丸ごと除外されているので、**手で置いた画像は "
            "`git add -f <path>` が要る**。入れずに push すると、オーナーの clone に画像が無く、"
            "**note 既定サムネのまま公開される**（2026-12-04 の白子で実際に起きた）")
    else:
        add("R54 採用サムネが git に入っているか", "OK",
            f"_verified の {len(_ver54)}本のうち、手元にある画像はすべて git の管理下にある")
except Exception as _e54:
    add("R54 採用サムネが git に入っているか", "STALE", f"判定不能: {type(_e54).__name__} {str(_e54)[:60]}")


# R55 公開済みの記事がキューに残っていないか: publisher は重複ゲートに当たると
# **その場で run 全体を中断する**（2026-06-12 の重複事故以来の fail-closed）。
# そのため、公開済みの記事が1本キューに残っているだけで、**後ろに並んだ記事が全部出ない**。
# 2026-12-04 に実害: 白子を手動で公開したあと、キューのコピーが残ったまま次を実行したら
# 「✗ 重複ゲート(台帳): このタイトルは既に公開済みです」で止まり、**後続5本が1本も出なかった**。
# ★owner 側では「公開が0件だった」としか見えない＝気づくまで毎回ここで止まる。
# 判定: キューの記事のタイトルが published_registry.json にあれば BROKEN（キューから外せば直る）。
try:
    import json as _j55
    _reg55 = _j55.load(open(os.path.join(ROOT, "CDO/outputs/note_publisher/published_registry.json"),
                            encoding="utf-8"))
    _nm55 = lambda _x: re.sub(r"[^\w]", "", _x or "")
    _pub55 = {_nm55(_e.get("title")) for _e in _reg55 if not _e.get("unpublished")}
    _blocked55 = []
    for _q in sorted(glob.glob(os.path.join(ROOT, "drafts/queue/*.md"))):
        _t55 = open(_q, encoding="utf-8").read()
        _m55 = re.search(r"##\s*タイトル\s*\n```\n(.+?)\n```", _t55)
        if _m55 and _nm55(_m55.group(1)) in _pub55:
            _blocked55.append(os.path.basename(_q)[:-3])
    if _blocked55:
        add("R55 公開済みがキューに残っている", "BROKEN",
            f"**公開済みなのにキューにある記事が {len(_blocked55)}本**: {_blocked55[0][:38]}… → "
            "publisher は重複ゲートで**run 全体を中断**するので、**後ろに並んだ記事が全部出ない**。"
            "キューから外す（本体は CMO/outputs に残る）")
    else:
        add("R55 公開済みがキューに残っている", "OK",
            f"キュー {len(glob.glob(os.path.join(ROOT, 'drafts/queue/*.md')))}本に公開済みのものは無い")
except Exception as _e55:
    add("R55 公開済みがキューに残っている", "STALE", f"判定不能: {type(_e55).__name__} {str(_e55)[:60]}")

# 出力
order = {"BROKEN": 0, "STALE": 1, "BLOCKED": 2, "OK": 3}
# R56 重複で出さないと決めた記事が、キューに入っていないか。
# 2026-12-05 に「未公開が49本ある」を数えたら、**4本は既に公開済みの記事と同じ題材**だった
# （岩牡蠣↔岩ガキ／かき氷／枝豆／蚊取り線香）。サムネも付いていて検査も通るのに8月から止まっていて、
# **なぜ止まっているのか誰も分かっていなかった**。「季節が合わないのだろう」と推測していたが違った。
# ★★**公開ゲート（topic_conflict）はこれを全部は止めない。** 実測:
#   ・枝豆「茹でたてを、塩でつまむ」＝**すり抜ける**（公開済み2本のどちらともタイトルが重ならない）
#   ・岩牡蠣＝止まるが、理由は岩ガキとの重複ではなく**別記事の「夏の富山湾」に当たっただけ**で偶然。
#     `岩牡蠣` と `岩ガキ` は表記が違うのでゲートは同じ題材と見ていない。
# ★だから記録（ops/retired_duplicates.tsv）だけでは足りない。**キューに入った時点で止める。**
#   ⚠️これは「鳴っている警報を黙らせる例外リスト」ではない。逆で、
#   **ゲートが見落とす重複を、人が調べて確定させたものを登録して、二度と通さないための列**。
try:
    _rd = os.path.join(ROOT, "ops/retired_duplicates.tsv")
    if not os.path.exists(_rd):
        add("R56 重複で出さない記事", "OK", "ops/retired_duplicates.tsv は無い（登録0件）")
    else:
        _ret = {}
        for _l in open(_rd, encoding="utf-8"):
            _l = _l.rstrip("\n")
            if not _l.strip() or _l.startswith("#"):
                continue
            _c = _l.split("\t")
            _ret[_c[0].strip()] = (_c[1].strip() if len(_c) > 1 else "", _c[2].strip() if len(_c) > 2 else "")
        _inq = [s for s in _ret if os.path.exists(os.path.join(ROOT, "drafts/queue", s + ".md"))]
        # 登録したものが CMO/outputs に実在するかも見る（stem を書き間違えると検査が素通りする）
        _ghost = [s for s in _ret if not os.path.exists(os.path.join(ROOT, "CMO/outputs", s + ".md"))]
        if _inq:
            add("R56 重複で出さない記事", "BROKEN",
                f"**重複と確定した記事が {len(_inq)}本キューに入っている**: "
                + ", ".join(x.split("note記事_")[-1][:18] for x in _inq)
                + " → すでに同じ題材が公開済み。`drafts/queue/` から外す"
                + f"（理由は ops/retired_duplicates.tsv）")
        elif _ghost:
            add("R56 重複で出さない記事", "BROKEN",
                f"**retired_duplicates.tsv の {len(_ghost)}行が存在しない記事を指している**: "
                + ", ".join(x[:28] for x in _ghost)
                + " → stem の書き間違い。**このままだと検査が素通りする**")
        else:
            add("R56 重複で出さない記事", "OK",
                f"重複と確定した {len(_ret)}本はキューに入っていない"
                "（ゲートがすり抜ける分をここで止めている）")
except Exception as _e56:
    add("R56 重複で出さない記事", "STALE", f"判定不能: {type(_e56).__name__} {str(_e56)[:60]}")


results.sort(key=lambda r: order.get(r[1], 9))
icon = {"OK": "✅", "STALE": "⚠️", "BROKEN": "❌", "BLOCKED": "⛔"}
nonok = [r for r in results if r[1] != "OK"]
print(f"=== 恒常要件チェック {datetime.date.today()} ===")
for i, st, d in results:
    print(f"{icon.get(st,'?')} [{st:<7}] {i} — {d}")
print(f"\n非OK: {len(nonok)}件 / 全{len(results)}件")
if nonok:
    print("→ 対応が要る:", ", ".join(f"{i}({st})" for i, st, d in nonok))
sys.exit(1 if nonok else 0)
