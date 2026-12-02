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
          const t = rawt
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
          row: (rawt || '').trim().slice(0, 200),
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
        _period_set = False
        for label in ("全期間", "過去365日間"):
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
            _m = re.search(r"(過去\d+日間|全期間|今月|先月|カスタム)", _head)
            print(f"PERIOD_NOW: 画面に出ている期間らしき語 = {_m.group(1) if _m else '読めない'}")
            _m2 = re.search(r"(20\d{2}/\d{1,2}/\d{1,2}\s*[〜~-]\s*20\d{2}/\d{1,2}/\d{1,2})", _head)
            if _m2:
                print(f"PERIOD_RANGE: {_m2.group(1)}")
        except Exception:
            pass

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

        # 無限スクロール: 行数が増えなくなるまで下げる
        limit = 400 if ALL else 60
        rows, last = [], -1
        for i in range(limit):
            rows = _rows_from_page(page)
            if len(rows) == last:
                break
            last = len(rows)
            page.mouse.wheel(0, 4000)
            page.wait_for_timeout(900)
        print(f"ROWS: {len(rows)} 行を読んだ（スクロール {i + 1} 回）")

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
        def _cols(raw: str):
            t = re.sub(r"\d{4}\s*[/年-]\s*\d{1,2}\s*[/月-]\s*\d{1,2}\s*日?", " ", raw or "")
            t = re.sub(r"\b20\d{2}\b", " ", t)
            toks = re.findall(r"(?:\d[\d,]*(?:\.\d+)?万?|[-—–ー])", t)
            # 末尾から5つが インプレ/PV/スキ/コメント/売上。足りなければ None で埋める
            tail = toks[-5:] if len(toks) >= 5 else toks
            vals = [_num(x) for x in tail]
            while len(vals) < 5:
                vals.insert(0, None)
            return vals  # [imp, pv, like, comment, sales]

        recs = []
        for r in rows:
            imp, pv, like, cmt, sales = _cols(r.get("row") or "")
            ns = [_num(x) for x in r["nums"]]
            ns = [n for n in ns if n is not None]
            # note のダッシュボードは「ビュー / コメント / スキ」の順で並ぶことが多いが、
            # 並びは画面で変わる。**先頭の数をビューとしてだけ使い、残りは生のまま残す**
            # （解釈を固定して間違えるより、生データを持っておくほうが直せる）。
            recs.append({
                "id": r["id"],
                "title": r["title"],
                "imp": imp, "pv": pv, "like": like, "comment": cmt,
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
            f.write("#     like=スキ / comment=コメント\n")
            f.write("# ★空欄は 0 ではなく『画面に - と出ていた＝まだ数が出ていない』。0 と混ぜない\n")
            f.write("# ★2026-12-03 以前の版は imp を view と書いていた＝表示回数を閲覧数と誤っていた\n")
            f.write("note_id\timp\tpv\tlike\tcomment\tnums\ttitle\n")
            _e = lambda v: ("" if v is None else str(v))
            for x in sorted(recs, key=lambda y: -(y["imp"] or -1)):
                f.write(f"{x['id']}\t{_e(x['imp'])}\t{_e(x['pv'])}\t{_e(x['like'])}"
                        f"\t{_e(x['comment'])}\t{x['nums']}\t{x['title']}\n")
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
