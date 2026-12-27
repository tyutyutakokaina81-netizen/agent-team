#!/usr/bin/env python3
"""note のダッシュボードから **記事ごとの閲覧数** を取って TSV に落とす（cowork 側で実行）。

なぜ作ったか（2026-10-06）:
  237本公開して、**閲覧数を一度も見ていなかった**。
  だから「フォロワーがつく記事」を毎回**仮説のまま**書いていた。
  オーナーに「もうすこしフォロワーつきそうな記事書けないの？」と言われて、
  それに答えるための数字が社内に1件も無いことに気づいた。
  `CAO/outputs/2026-06-29_note施策_効果検証シート.md` は枠だけあって**データが入ったことがない**。

設計:
  - **読み取りのみ**。note 側を一切変更しない（公開・下書き・スキ・フォローに触らない）。
  - 取れた分だけ `ops/note_stats.tsv` に書く。取れなかったら**画面の実物を dump** する
    （A1 で code から DOM を見られないため。pin_article.py と同じ型）。
  - 期間は note 側の既定（全期間）を使う。並び替えもしない＝画面に出た順で取る。
  - 1回の実行で**スクロールして最後まで**読む（note は無限スクロール）。

使い方:
  python3 fetch_note_stats.py            # DRY: 取れた件数と上位20本を表示するだけ
  python3 fetch_note_stats.py --go       # ops/note_stats.tsv に書き出す
  python3 fetch_note_stats.py --go --all # ページ送りを打ち切らず最後まで（既定は60回スクロール上限）
"""

from __future__ import annotations  # macOS 既定の Python 3.9 では `str | None` が
                                    # TypeError になる。日次ログで実際に落ちていた
                                    # （2026-10-08 check_public_all / 2026-10-09 これ）。
import sys, re, json, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish_to_note as P
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "ops" / "note_stats.tsv"
DUMP = ROOT / "ops" / "logs" / "note_stats_dump.json"
GO = "--go" in sys.argv
ALL = "--all" in sys.argv
STATS_URLS = [
    "https://note.com/sitesettings/stats",
    "https://note.com/dashboard/stats",
]


def _num(s: str) -> int | None:
    """「1,234」「1.2万」「—」から数を作る。読めなければ None（0 と区別する）。"""
    s = (s or "").strip().replace(",", "").replace("，", "")
    if not s or s in {"-", "—", "–", "ー"}:
        return None
    m = re.match(r"^(\d+(?:\.\d+)?)\s*万$", s)
    if m:
        return int(float(m.group(1)) * 10000)
    m = re.match(r"^(\d+)$", s)
    return int(m.group(1)) if m else None


def _dump(page, why: str):
    """掴めなかった画面の実物を残す。次の実行でセレクタを直すための唯一の材料。"""
    try:
        DUMP.parent.mkdir(parents=True, exist_ok=True)
        info = {
            "why": why,
            "url": page.url,
            "title": page.title(),
            "text_head": (page.inner_text("body") or "")[:4000],
            "rows_probe": page.eval_on_selector_all(
                "[class*='stats'], [class*='Stats'], table tr, li",
                """els => els.slice(0, 40).map(e => ({
                     tag: e.tagName.toLowerCase(),
                     cls: (e.getAttribute('class') || '').slice(0, 80),
                     txt: (e.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 120)
                   }))"""),
        }
        DUMP.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"DUMP: 画面の実物を {DUMP} に保存した（これを読んでセレクタを直す）")
    except Exception as e:  # dump 自体で落ちても本体の失敗理由を消さない
        print(f"DUMP_FAILED: {type(e).__name__} {e}")


def _rows_from_page(page) -> list[dict]:
    """ダッシュボードの行から (note_id, title, view, like, comment) を拾う。

    note の DOM は変わるので、**クラス名に依存しない**で取る:
      行の中に /n/nXXXXXXXX へのリンクが1つあり、同じ行のテキストに数が並ぶ、という形だけを使う。
    """
    return page.evaluate(r"""() => {
      const out = [];
      const seen = new Set();
      for (const a of document.querySelectorAll("a[href*='/n/n']")) {
        const m = (a.getAttribute('href') || '').match(/\/n\/(n[0-9a-f]{12})/);
        if (!m) continue;
        const id = m[1];
        if (seen.has(id)) continue;
        // 数が載っている一番近い祖先まで登る（最大6段）
        let row = a, nums = [], rawt = '';
        for (let i = 0; i < 6 && row; i++) {
          row = row.parentElement;
          if (!row) break;
          rawt = (row.innerText || '').replace(/\s+/g, ' ');
          // ★2026-12-03: **日付を先に取り除く。**
          //   直さずに動かしたら、20本すべての「閲覧数」が 2026 になった
          //   ＝行の先頭にある公開日「2026/12/2」の年を拾っていた。
          //   日付・年・月日・時刻を落としてから数を取る。
          // ★2026-12-28: **題名の中の数字で止まっていた。**『2027年3〜6月』『1月』『1日で回る』のような
          //   題名だと、題名だけの段で数が2つ揃って登るのをやめ、数のセルまで届かなかった
          //   （有料の第4回以降が空欄になった原因）。題名の文字を消してから数える。
          const ttl = (a.innerText || '').replace(/\s+/g, ' ').trim();
          const t = (ttl ? rawt.split(ttl).join(' ') : rawt)
            .replace(/\d{4}\s*[\/年-]\s*\d{1,2}\s*[\/月-]\s*\d{1,2}\s*日?/g, ' ')
            .replace(/\b20\d{2}\b/g, ' ')
            .replace(/\d{1,2}:\d{2}/g, ' ');
          nums = t.match(/(?:\d[\d,]*(?:\.\d+)?万?)/g) || [];
          if (nums.length >= 2) break;
        }
        seen.add(id);
        out.push({
          id,
          title: (a.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 120),
          nums: nums.slice(0, 6),
          row: (rawt || '').trim().slice(0, 800),  // ★2026-12-28: 200 では長い題名で数のセルが切れていた
        });
      }
      return out;
    }""")


def main() -> int:
    with sync_playwright() as pw:
        ctx = P.load_context(pw)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        opened = None
        for u in STATS_URLS:
            try:
                page.goto(u, wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(2500)
                if "/n/n" in (page.content() or "") or "ビュー" in (page.inner_text("body") or ""):
                    opened = u
                    break
            except Exception as e:
                print(f"OPEN_FAILED {u}: {type(e).__name__} {e}")
        if not opened:
            _dump(page, "ダッシュボードを開けなかった（URL が変わった／ログインが切れている）")
            print("NG: ダッシュボードが開けない。`python3 publish_to_note.py --login` を先に実行する")
            return 1
        print(f"OPEN: {opened}")

        # ★2026-10-08: **描画される前に読み取っていた。**
        #   保存した画面（ops/logs/note_stats_dump.json）を見ると、
        #   インプレッション・ページビューが全部「-」のまま、記事の表も0行だった。
        #   拾えた2行は「あなたへの提案」カードの『くわしくみる』で、記事ではない。
        #   数字が入るまで待ってから読む。
        for _ in range(30):
            body = page.inner_text("body")
            if re.search(r"ページビュー\s*\n\s*[\d,]", body):
                break
            page.wait_for_timeout(1000)
        else:
            print("WARN: 数字が入らないまま先へ進みます（ログインや集計の遅れの可能性）")

        # ★期間を「全期間」にする。既定は過去28日で、記事どうしを比べるには短い。
        # ★2026-12-03: **切り替わったかどうかが分からないまま進んでいた。**
        #   12-03 の実行ログに `PERIOD:` の行が1行も出ていない＝押せていない。
        #   押せたかどうかと、**いま何の期間を見ているのか**を必ず出す。
        #   どの期間の数字かを知らずに記事を比べると、古い記事が不利になる。
        # ★2026-12-03(2回目): **押せていなかったのは、選択肢が畳まれているから。**
        #   12-03 の実行では `PERIOD: 切り替えられなかった` と出た。そのうえ
        #   `PERIOD_NOW` は「過去7日間」と報告したのに `PERIOD_RANGE` は 2026/11/6〜12/3＝28日。
        #   ★★**つまり PERIOD_NOW は、畳まれた選択肢リストの先頭の語を拾っていた＝嘘だった。**
        #   前の「全部 2026」と同じ型＝**通ってしまう失敗**で、こちらのほうが質が悪い。
        #   直し方は二つ:
        #     ⒈ まず**期間のボタンを押して開く**（開かないと「全期間」は画面に無い）
        #     ⒉ 期間の判定は**語をやめて、日付の範囲から日数を計算する**（範囲は画面の事実）
        _period_set = False
        for opener in ("過去28日間", "過去7日間", "過去90日間", "期間"):
            try:
                el = page.get_by_text(opener, exact=True).first
                if el and el.is_visible():
                    el.click()
                    page.wait_for_timeout(1500)
                    print(f"PERIOD_OPEN: 「{opener}」を押して選択肢を開いた")
                    break
            except Exception:
                continue
        for label in ("全期間", "過去365日間", "過去90日間"):
            try:
                el = page.get_by_text(label, exact=True).first
                if el and el.is_visible():
                    el.click()
                    page.wait_for_timeout(3500)
                    print(f"PERIOD: 「{label}」を押した")
                    _period_set = True
                    break
            except Exception as e:
                print(f"PERIOD_SKIP 「{label}」: {type(e).__name__}")
        if not _period_set:
            print("PERIOD: 切り替えられなかった（既定の期間のまま読む）")
        try:
            _head = (page.inner_text("body") or "")[:600]
            _m2 = re.search(r"(20\d{2})/(\d{1,2})/(\d{1,2})\s*[〜~-]\s*(20\d{2})/(\d{1,2})/(\d{1,2})", _head)
            if _m2:
                import datetime as _dt
                _a = _dt.date(*(int(_m2.group(i)) for i in (1, 2, 3)))
                _b = _dt.date(*(int(_m2.group(i)) for i in (4, 5, 6)))
                print(f"PERIOD_RANGE: {_a}〜{_b}（{(_b - _a).days + 1} 日ぶんの数字）")
            else:
                print("PERIOD_RANGE: 画面に期間の範囲が出ていない（何日ぶんか不明のまま読む）")
        except Exception as e:
            print(f"PERIOD_RANGE_FAILED: {type(e).__name__}")

        # ★2026-12-12: **アカウント全体の売上（画面上部の合計）を毎朝残す。**
        #   記事ごとの売上の列は数のセルが欠けると読めない（12-12 に題名の数字を売上として読んだ）。
        #   上部の合計は『売上 / - / 円』『売上 / 300 / 円』の形で確実に出ている（dump で確認）。
        #   『-』は 0 円（まだ売上が無い）。期間は PERIOD_RANGE と同じ画面の期間。
        try:
            _bd2 = page.inner_text("body") or ""
            _ms = re.search(r"売上\s*\n\s*([\d,]+|-)\s*\n\s*円", _bd2)
            _mr = re.search(r"(20\d{2}/\d{1,2}/\d{1,2})\s*[〜~-]\s*(20\d{2}/\d{1,2}/\d{1,2})", _bd2[:800])
            _yen = None if not _ms else (0 if _ms.group(1) == "-" else int(_ms.group(1).replace(",", "")))
            print(f"SALES_TOTAL: {_yen if _yen is not None else '読めない'} 円（{_mr.group(1) + '〜' + _mr.group(2) if _mr else '期間不明'}）")
            if GO and _yen is not None:
                import datetime as _dt3
                _sf = ROOT / "ops" / "note_sales_total.tsv"
                _new = not _sf.exists()
                with _sf.open("a", encoding="utf-8") as _f:
                    if _new:
                        _f.write("date\tperiod\tsales_yen\n")
                    _f.write(f"{_dt3.date.today()}\t{_mr.group(1) + '〜' + _mr.group(2) if _mr else ''}\t{_yen}\n")
        except Exception as e:
            print(f"SALES_TOTAL_FAILED: {type(e).__name__}")

        # ★2026-12-11: 流入元（検索／SNS／note内など）を**そのまま写す**（解釈はしない）。
        #   CAO 調査＝2026-09-08 の改修で流入元が画面に出るようになったが、一度も記録していなかった。
        #   画面の形を確かめていないので、まず「流入元」の見出しの後ろの文字を生のまま残し、
        #   形が分かってから数字に分解する（0件を「流入なし」と読まない＝見出しが無ければ NOT_FOUND）。
        try:
            _bd = page.inner_text("body") or ""
            _i = -1
            for _kw in ("流入元", "アクセス元", "参照元"):
                _i = _bd.find(_kw)
                if _i >= 0:
                    break
            _snip = _bd[_i:_i + 800] if _i >= 0 else ""
            print("REFERRER: " + ("見出しあり・生の文字を保存" if _snip else "NOT_FOUND（画面に流入元の見出しが無い）"))
            if GO:
                import datetime as _dt2
                _rf = ROOT / "ops" / "note_referrer_raw.tsv"
                with _rf.open("a", encoding="utf-8") as _f:
                    _f.write(f"{_dt2.date.today()}\t{'FOUND' if _snip else 'NOT_FOUND'}\t"
                             + _snip.replace("\t", " ").replace("\n", " | ") + "\n")
        except Exception as e:
            print(f"REFERRER_FAILED: {type(e).__name__}")

        # ★2026-12-03: **記事の表が一度も取れていなかった原因に手を入れる。**
        #   保存した画面（ops/logs/note_stats_dump.json・11-13）を読むと、
        #   ①概要の数字が全部「-」のまま ②「記事／メンバーシップ／マガジン」の見出しと
        #   並び替えタブ（インプレッション順・ページビュー順…）までは出ているのに
        #   **その下の行が1行も無い**、という状態だった。
        #   つまり**記事一覧そのものが描画されていない**。待つだけでは出ない。
        #   そこで、**タブを明示的に押して一覧を呼び出す**。
        #     ⒈「記事」タブ（メンバーシップ／マガジンではなく記事の一覧にする）
        #     ⒉「ページビュー順」（並び替えを押すと一覧の取得が走る）
        #   押せなくても止めない＝押せた分だけ先へ進む。
        for label in ("記事", "ページビュー順"):
            try:
                el = page.get_by_text(label, exact=True).first
                if el and el.is_visible():
                    el.click()
                    page.wait_for_timeout(2500)
                    print(f"TAB: 「{label}」を押した")
            except Exception as e:
                print(f"TAB_SKIP 「{label}」: {type(e).__name__}")

        # 記事ごとの表は下のほうにあるので、そこまで送ってから読む
        for _ in range(6):
            page.mouse.wheel(0, 2500)
            page.wait_for_timeout(800)

        # ★一覧が出たかを、**数の入った記事行があるか**で確かめる。
        #   「あなたへの提案」カードも /n/n のリンクを持つので、件数だけ見ても判定にならない。
        for _ in range(20):
            probe = _rows_from_page(page)
            real = [r for r in probe
                    if not any(w in ((r.get("row") or "") + (r.get("title") or ""))
                               for w in ("くわしくみる", "あなたへの提案"))
                    and r.get("nums")]
            if len(real) >= 3:
                print(f"LIST: 数の入った記事行を {len(real)} 行みつけた")
                break
            page.mouse.wheel(0, 2000)
            page.wait_for_timeout(1200)
        else:
            _dump(page, "並び替えタブまでは出るのに、数の入った記事行が3行も出ない")
            print("NG: 記事一覧が描画されていない。画面を ops/logs/note_stats_dump.json に保存した")
            print("    （期間を変える・ダッシュボードを一度手で開いてから再実行する、で直ることがある）")
            return 1

        # ★2026-12-03(2回目): **`--all` を付けても 20 行で止まっていた。**
        #   339本公開してあるのに `ROWS: 20 行（スクロール 2 回）`＝
        #   「行数が増えなくなったら終わり」で、**1回の停滞で抜けていた**。
        #   note の記事一覧は**続きを押して読み込む**形なので、送るだけでは最初の20件で終わる。
        #   ⒈ 停滞しても**すぐ抜けない**（続けて3回増えなかったときだけ終わる）
        #   ⒉ 停滞したら**「もっとみる」系のボタンを探して押す**
        #   ⒊ `--all` なのに 20 行のままなら、**画面を保存して名前を調べ直す**
        limit = 400 if ALL else 60
        rows, last, stalls, clicks = [], -1, 0, 0
        for i in range(limit):
            rows = _rows_from_page(page)
            if len(rows) == last:
                stalls += 1
                pushed = False
                for label in ("もっとみる", "もっと見る", "さらに読み込む", "続きを読む", "次へ"):
                    try:
                        el = page.get_by_text(label, exact=True).first
                        if el and el.is_visible():
                            el.click()
                            page.wait_for_timeout(2200)
                            clicks += 1
                            pushed = True
                            print(f"MORE: 「{label}」を押した（{clicks} 回目・いま {len(rows)} 行）")
                            break
                    except Exception:
                        continue
                if pushed:
                    stalls = 0
                elif stalls >= 3:
                    break
            else:
                stalls = 0
                last = len(rows)
            page.mouse.wheel(0, 4000)
            page.wait_for_timeout(900)
        print(f"ROWS: {len(rows)} 行を読んだ（スクロール {i + 1} 回・続きを {clicks} 回押した）")
        if ALL and len(rows) <= 20:
            print("⚠️ --all なのに 20 行で止まっている＝続きのボタンの名前が合っていない。")
            print("   `--go` を外して実行し、ops/logs/note_stats_dump.json を貼ってほしい")
            _dump(page, "--all なのに 20 行しか取れない（続きのボタンの名前が分からない）")

        if not rows:
            _dump(page, "行が1件も取れなかった（DOM が変わった）")
            return 1

        # ★2026-10-08: 「あなたへの提案」カードも /n/n へのリンクを持つので、記事と混ざる。
        #   数が1つも無い行・案内文だけの行は落とす。**0件を記事0件と読み違えない**ため。
        _before = len(rows)
        # ★2026-12-03: **title 側も見る**。10-08 の TSV には title が「くわしくみる」の行が
        #   2本残っていた＝row だけ見ていて落としきれなかった。
        rows = [r for r in rows
                if not any(w in ((r.get("row") or "") + (r.get("title") or ""))
                           for w in ("くわしくみる", "あなたへの提案", "メンバーシップに加入"))]
        if len(rows) != _before:
            print(f"SKIP: 記事でない行を {_before - len(rows)} 行外した（提案カード）")

        # ★2026-12-03: **列の名前が分かった。**
        #   生の行を出したら、こう並んでいた:
        #     「土鍋：… 公開中 2026年12月2日 69 - 4 - -」
        #     「麺が、麺ではない。… 公開中 2026年12月2日 87 3 1 - -」
        #   note のダッシュボードの列は
        #     **インプレッション / ページビュー / スキ / コメント / 売上** の5つ。
        #   ★★★**これまで「閲覧数」として先頭の数を使っていたのは、インプレッション
        #     （表示された回数）であって、開かれた回数ではない。**
        #   `-` は 0 とは違う（まだ数が出ていない）ので、**None のまま残す**。
        #   日付を落としたあとの行を、`-` も含めて**位置どおり**に読む。
        # ★2026-12-03(2回目): **公開日を捨てていた。**
        #   行には「公開中 2026年12月2日」と出ているのに、数を読むために消していた。
        #   ★★だが**インプレッションは公開からの経過日数でほぼ決まる**（新しい記事は少ない）。
        #   日付が無いと表示回数どうしを比べられない＝分析の側がいちばん欲しい列だった。
        def _pubdate(raw: str) -> str:
            m = re.search(r"(20\d{2})\s*[/年-]\s*(\d{1,2})\s*[/月-]\s*(\d{1,2})", raw or "")
            if not m:
                return ""
            return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"

        # ★2026-12-12: **題名の中の数字を、売上として読んでいた。**
        #   12-12 朝の表＝『標高…3000mの避暑地図』の売上が 3000、『¥100 saved guide』が 100、
        #   『3泊4日』の記事が 4。行の文字に題名が含まれていて、数のセルが欠けた行では
        #   末尾5つに題名の数字が混ざる。→ ①題名を行から消してから数える
        #   ②数のセルが5つ揃わない行は**全部 None**（推測で埋めない＝0 とも書かない）。
        def _cols(raw: str, title: str = ""):
            raw = (raw or "").replace(title or "\0", " ") if title else (raw or "")
            t = re.sub(r"\d{4}\s*[/年-]\s*\d{1,2}\s*[/月-]\s*\d{1,2}\s*日?", " ", raw or "")
            t = re.sub(r"\b20\d{2}\b", " ", t)
            toks = re.findall(r"(?:\d[\d,]*(?:\.\d+)?万?|[-—–ー])", t)
            # 末尾から5つが インプレ/PV/スキ/コメント/売上。足りなければ None で埋める
            if len(toks) < 5:
                return [None] * 5
            vals = [_num(x) for x in toks[-5:]]
            return vals  # [imp, pv, like, comment, sales]

        recs = []
        for r in rows:
            imp, pv, like, cmt, sales = _cols(r.get("row") or "", r.get("title") or "")
            ns = [_num(x) for x in r["nums"]]
            ns = [n for n in ns if n is not None]
            # note のダッシュボードは「ビュー / コメント / スキ」の順で並ぶことが多いが、
            # 並びは画面で変わる。**先頭の数をビューとしてだけ使い、残りは生のまま残す**
            # （解釈を固定して間違えるより、生データを持っておくほうが直せる）。
            recs.append({
                "id": r["id"],
                "title": r["title"],
                "date": _pubdate(r.get("row") or ""),
                "imp": imp, "pv": pv, "like": like, "comment": cmt, "sales": sales,
                "nums": ",".join(str(n) for n in ns),
                "raw": r["row"],
            })

        got = [x for x in recs if x["imp"] is not None]
        pv_got = [x for x in recs if x["pv"] is not None]
        print(f"OK: {len(got)} / {len(recs)} 本でインプレッションが読めた"
              f"（ページビューが入っているのは {len(pv_got)} 本）")
        print("   ※ `-` は 0 ではなく『まだ数が出ていない』。0 と混ぜない")
        print(f"   {'表示':>6} {'開かれ':>6} {'スキ':>4}  記事")
        for x in sorted(got, key=lambda y: -(y["imp"] or 0))[:20]:
            f = lambda v: ("-" if v is None else str(v))
            print(f"   {f(x['imp']):>6} {f(x['pv']):>6} {f(x['like']):>4}  {x['title'][:42]}")

        if not GO:
            # ★2026-12-03: **生の行を出す。**
            #   どの列がインプレッションで、どれがページビューなのかを code は知らない。
            #   12-03 に「全部 2026」で出したのは、確かめずに先頭の数を使ったせい。
            #   並びが分かるまでは、生のまま見せて人が確かめる。
            print("\n--- 生の行（上3本・列の並びを確かめる用） ---")
            for x in recs[:3]:
                print(f"  {x['id']}  imp={x['imp']} pv={x['pv']} like={x['like']} comment={x['comment']}")
                print(f"    raw: {x['raw'][:180]}")
            print("\nDRY: 書き出していない。`--go` を付けると ops/note_stats.tsv に保存する")
            print("     ⚠️ 上の raw を Claude に貼ると、どの数がページビューかを確定できる")
            return 0

        OUT.parent.mkdir(parents=True, exist_ok=True)
        with OUT.open("w", encoding="utf-8") as f:
            f.write("# note 記事ごとの数字（fetch_note_stats.py が書く・読み取りのみ）\n")
            f.write(f"# 取得: {time.strftime('%Y-%m-%d %H:%M')}  元ページ: {opened}\n")
            f.write("# 列: imp=インプレッション(表示された回数) / pv=ページビュー(開かれた回数)\n")
            f.write("#     like=スキ / comment=コメント / sales=売上（有料記事の売上。無料記事は空欄）\n")
            f.write("# ★2026-12-11: sales 列を足した（それまで読み取っていたのに書き出していなかった）\n")
            f.write("# ★空欄は 0 ではなく『画面に - と出ていた＝まだ数が出ていない』。0 と混ぜない\n")
            f.write("# ★2026-12-03 以前の版は imp を view と書いていた＝表示回数を閲覧数と誤っていた\n")
            f.write("# ★date=note の画面に出ている公開日。表示回数は公開からの日数でほぼ決まるので、\n")
            f.write("#   日付が無いと記事どうしを比べられない（2026-12-03 まで捨てていた）\n")
            f.write("note_id\tdate\timp\tpv\tlike\tcomment\tsales\tnums\ttitle\n")
            _e = lambda v: ("" if v is None else str(v))
            for x in sorted(recs, key=lambda y: -(y["imp"] or -1)):
                f.write(f"{x['id']}\t{x['date']}\t{_e(x['imp'])}\t{_e(x['pv'])}\t{_e(x['like'])}"
                        f"\t{_e(x['comment'])}\t{_e(x.get('sales'))}\t{x['nums']}\t{x['title']}\n")
        print(f"WROTE: {OUT}（{len(recs)} 行）")
        if len(got) < len(recs):
            _dump(page, f"数が読めない行が {len(recs) - len(got)} 本あった")
        return 0


if __name__ == "__main__":
    try:
        P._require_playwright()
    except Exception:
        pass
    raise SystemExit(main())
