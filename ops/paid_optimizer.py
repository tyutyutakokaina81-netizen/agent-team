#!/usr/bin/env python3
"""有料テストを、人の判断なしで毎朝自分で調整する（オーナー指示 2026-12-11「最適化できるコード書いて」）。

毎朝 cowork_run.sh が「閲覧数と売上の取得」のあとに `python3 ops/paid_optimizer.py --go` を実行する。
note には触らない（読むのはリポジトリ内のファイルだけ）。変えるのは次の3つのファイルだけ。

  1. 台帳 CAO/research/2026-12-11_有料記事テスト台帳.tsv
     → 公開済みの回に note_id・PV・売上・経過日数を書き写す。
  2. 案内の登録 CDO/outputs/note_footer/paid_footer_manifest.json
     → 有料記事の案内を、**実際に読まれている無料記事**へ優先して配る。
        1日の枠（既定10本＝差し込み工程の上限）を、有料記事ごとの『売れやすさ』で配分する
        （売れた記事に多く、まだ分からない記事にも最低1本＝探索と活用の両立）。
  3. 次の回の計画 ops/paid_next_plan.json
     → 題材の型ごとの成績（売上・PV）から次に書く型を選び、よく読まれている無料記事の語から
        題材の候補とキーワードを出す。毎晩の執筆（自動タスク）はこれに従う。
  4. 一覧 CAO/outputs/paid_dashboard.md（人が見る用）

使い方:
  python3 ops/paid_optimizer.py        # 何をするかを表示するだけ
  python3 ops/paid_optimizer.py --go   # ファイルに書く
"""
from __future__ import annotations

import json
import random
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / "CAO" / "research" / "2026-12-11_有料記事テスト台帳.tsv"
STATS = ROOT / "ops" / "note_stats.tsv"
PUBLOG = ROOT / "ops" / "paid_published_log.tsv"
STATUS = ROOT / "ops" / "public_status.tsv"
MANIFEST = ROOT / "CDO" / "outputs" / "note_footer" / "paid_footer_manifest.json"
PLAN = ROOT / "ops" / "paid_next_plan.json"
DASH = ROOT / "CAO" / "outputs" / "paid_dashboard.md"
OUTDIR = ROOT / "CMO" / "outputs"
AUTHOR = "safe_canna441"

DAILY_SLOTS = 10          # 差し込み工程の1日の上限（cowork_run.sh の FOOTER_LIMIT と合わせる）
LIVE_DAYS = 60            # 公開からこの日数までの有料記事に案内を配る
MAX_PER_PAID = 30         # 1本の有料記事の案内を入れる無料記事の上限（全記事が広告だらけにならないように）
PAID_HINTS = ("有料", "保存版", "¥")
# 題材の型（手順書 L5）。台帳の「題材の型」列の先頭語で集計する。
TYPES = ["時期の決まった事実の一覧", "英語の旅行者向けの実用リスト", "地元の人の決め方", "毎月更新の保存版"]
GO = "--go" in sys.argv
random.seed(int(date.today().strftime("%Y%m%d")))   # 同じ日に何度回しても同じ配分


# ---------- 読み込み ----------
PRICE_YEN = 100   # 売上(円)→購入数の換算（¥100 基準。¥300 混在後は sales_yen を見る）

def read_tsv(path: Path) -> tuple[list[str], list[list[str]], list[str]]:
    """(header, rows, comment_lines)。# で始まる行は comment として保持する。"""
    if not path.exists():
        return [], [], []
    head, rows, com = [], [], []
    for ln in path.read_text(encoding="utf-8").splitlines():
        if ln.startswith("#"):
            com.append(ln); continue
        if not ln.strip():
            continue
        p = ln.split("\t")
        if not head:
            head = p
        else:
            rows.append(p + [""] * (len(head) - len(p)))
    return head, rows, com


def stats() -> dict[str, dict]:
    head, rows, _ = read_tsv(STATS)
    out = {}
    for r in rows:
        d = dict(zip(head, r))
        def n(k):
            v = (d.get(k) or "").replace(",", "")
            return int(v) if v.isdigit() else None
        # ★2026-12-12: ダッシュボードの『売上』は**円**。購入数に直す（¥300固定＝300円で1冊）。
        #   円のまま使うと、1冊売れただけで『300冊』として配分が壊れる。
        yen = n("sales")
        cnt = (yen // PRICE_YEN) if yen is not None else None
        out[d.get("note_id", "")] = {"pv": n("pv"), "imp": n("imp"), "sales": cnt, "sales_yen": yen,
                                     "title": d.get("title", "")}
    return out


def published_paid() -> dict[str, str]:
    """記事ファイル名 → note_id（ops/paid_published_log.tsv は cowork_run.sh が書く）。"""
    out = {}
    if PUBLOG.exists():
        for ln in PUBLOG.read_text(encoding="utf-8").splitlines():
            p = ln.split("\t")
            if len(p) >= 3 and p[0] == "PAID_PUBLISHED_RECORD":
                out[p[2].strip()] = p[1].strip()
    return out


def public_free() -> list[tuple[str, str]]:
    out = []
    if STATUS.exists():
        for ln in STATUS.read_text(encoding="utf-8").splitlines():
            p = ln.split("\t")
            if len(p) >= 4 and p[1] == "PUBLIC" and not any(h in p[3] for h in PAID_HINTS):
                out.append((p[0], p[3]))
    return out


def promo_of(md: Path) -> tuple[str, str, int, list[str], str]:
    s = md.read_text(encoding="utf-8")
    t = re.search(r"##\s*タイトル\s*\n```\n(.+?)\n```", s)
    pr = re.search(r"PAYWALL[^>]*price\s*=\s*(\d+)", s)
    pm = re.search(r"<!--\s*PROMO\s+keywords=(.+?)\s+pitch=(.+?)\s*-->", s)
    kws = [k.strip() for k in (pm.group(1) if pm else "").split(",") if k.strip()]
    return ((t.group(1).strip() if t else md.stem), (pm.group(2) if pm else ""),
            int(pr.group(1)) if pr else 300, kws, md.name)


def _published_date(nid: str) -> str:
    """note_id → 公開日（YYYY-MM-DD）。registry の recorded_at、無ければ毎朝の公開確認ログから。無ければ空。"""
    reg = ROOT / "CDO" / "outputs" / "note_publisher" / "published_registry.json"
    try:
        for d in json.loads(reg.read_text(encoding="utf-8")):
            if str(d.get("url", "")).rstrip("/").endswith(nid):
                v = str(d.get("recorded_at", ""))[:10]
                date.fromisoformat(v)
                return v
    except Exception:
        pass
    # 有料記事は registry に載らない → 毎朝の公開確認（ops/logs/verify_new_<日付>.tsv：日付\tnote_id\t判定\t記事）から。
    for f in sorted((ROOT / "ops" / "logs").glob("verify_new_*.tsv")):
        try:
            for ln in f.read_text(encoding="utf-8").splitlines():
                p = ln.split("\t")
                if len(p) >= 2 and p[1].strip() == nid:
                    date.fromisoformat(p[0].strip())
                    return p[0].strip()
        except Exception:
            continue
    return ""


# ---------- 1. 台帳 ----------
def update_ledger(st: dict, pub: dict) -> list[dict]:
    head, rows, com = read_tsv(LEDGER)
    if not head:
        return []
    ix = {h: i for i, h in enumerate(head)}
    files = {p.name: p for p in OUTDIR.glob("*有料note*.md") if p.name[:10] >= "2026-12-11"}
    live = []
    today = date.today()
    for r in rows:
        title = r[ix["タイトル"]]
        md = next((p for p in files.values() if title and title[:12] in p.read_text(encoding="utf-8")), None)
        nid = pub.get(md.name, "") if md else ""
        if nid:
            r[ix["note_id"]] = nid
            # 2026-12-30: 書いた夜は『(公開待ち)』のまま台帳に入り、公開後も日付に直す処理が無かった
            #   → 経過日数が0のまま＝型の集計（n/PV）にも 7日PV にも永久に入らなかった（第14〜17回）。
            #   公開の記録（published_registry.json の recorded_at）から実際の公開日を書き戻す。
            try:
                date.fromisoformat(r[ix["公開予定日"]])
            except ValueError:
                pd = _published_date(nid)
                if pd:
                    r[ix["公開予定日"]] = pd
            s = st.get(nid, {})
            try:
                age = (today - date.fromisoformat(r[ix["公開予定日"]])).days
            except ValueError:
                age = 0
            if age >= 7 and s.get("pv") is not None:
                r[ix["7日PV"]] = r[ix["7日PV"]] or str(s["pv"])
                r[ix["7日購入"]] = r[ix["7日購入"]] or str(s.get("sales") or 0)
            if age >= 30 and s.get("sales") is not None:
                r[ix["30日購入"]] = r[ix["30日購入"]] or str(s["sales"])
            if age <= LIVE_DAYS and md:
                live.append({"nid": nid, "md": md, "type": r[ix["題材の型"]],
                             "pv": s.get("pv") or 0, "sales": s.get("sales") or 0, "age": age})
    if GO:
        LEDGER.write_text("\n".join(com + ["\t".join(head)] + ["\t".join(r) for r in rows]) + "\n",
                          encoding="utf-8")
    return live


# ---------- 2. 案内の配分 ----------
# 2027-01-02: 期限の過ぎた有料記事を無料記事の案内に足し続けていた（12/31締め切りのふるさと納税を 1/2 にも登録）。
#   中身が『その日まで』の記事は、期限の翌日から案内しない。新しい記事は PROMO 行に until=YYYY-MM-DD を書けばよい。
PROMO_UNTIL = {
    "有料note_富山の魚のふるさと納税": "2026-12-31",
    "有料note_高岡氷見の年越し": "2027-01-01",
    "有料note_富山高岡氷見の1月何がいつあるか": "2027-01-31",
    "有料note_富山の1月雪と寒さはどのくらいか": "2027-01-31",
    "有料note_富山で1月に食べるもの": "2027-01-31",
    "有料note_高岡なべ祭り": "2027-01-17",
    "有料note_富山の2月何がいつあるか": "2027-02-28",
    "有料note_富山で2月に食べるもの": "2027-02-28",
    "有料note_五箇山を1日で回る": "2027-02-21",
    "有料note_この冬の富山高岡氷見": "2027-03-31",
    "有料note_ひみ寒ぶり今季は": "2027-03-31",
    "有料note_富山のカニこの冬どれを買うか": "2027-03-20",
}


def promo_until(md: Path) -> str:
    m = re.search(r"<!-- PROMO [^>]*until=(\d{4}-\d{2}-\d{2})", md.read_text(encoding="utf-8"))
    if m:
        return m.group(1)
    return next((d for k, d in PROMO_UNTIL.items() if k in md.name), "")


def allocate(live: list[dict], st: dict) -> list[str]:
    log = []
    today = date.today().isoformat()
    expired = [x for x in live if (promo_until(x["md"]) or "9999") < today]
    for x in expired:
        log.append(f"案内しない（期限 {promo_until(x['md'])} を過ぎた）: {x['md'].name[:40]}")
    live = [x for x in live if x not in expired]
    if not live:
        return ["案内: 公開済みの有料テストがまだ無い（公開されたら翌朝から配る）"]
    free = public_free()
    items = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else []
    have = {i.get("key") or i["note_id"] for i in items}
    # 売れやすさ＝ベータ分布からの1回の引き（購入+1, 購入なしの閲覧+1）。売れた記事が多く引かれる。
    for x in live:
        x["score"] = random.betavariate(x["sales"] + 1, max(x["pv"] - x["sales"], 0) + 1)
    total = sum(x["score"] for x in live) or 1
    slots_left = DAILY_SLOTS
    for x in sorted(live, key=lambda y: -y["score"]):
        n = max(1, round(DAILY_SLOTS * x["score"] / total))
        already = sum(1 for k in have if k.endswith(f"|{x['nid']}"))
        n = min(n, slots_left, max(MAX_PER_PAID - already, 0))
        if n <= 0:
            break
        title, pitch, price, kws, _ = promo_of(x["md"])
        # 候補＝キーワード一致の無料記事。読まれている（PVが多い）順。一致が足りなければ PV 上位の記事で埋める。
        def pv(nid):
            return (st.get(nid, {}).get("pv") or 0)
        matched = sorted([f for f in free if any(k in f[1] for k in kws)], key=lambda f: -pv(f[0]))
        popular = sorted(free, key=lambda f: -pv(f[0]))[:40]
        picked = []
        for nid, t in matched + popular:
            key = f"{nid}|{x['nid']}"
            if key in have or nid == x["nid"] or any(p[0] == nid for p in picked):
                continue
            picked.append((nid, t, key))
            if len(picked) >= n:
                break
        url = f"https://note.com/{AUTHOR}/n/{x['nid']}"
        footer = (f"\n---\n\n📘 {pitch or title}を、日付つきでまとめました（有料・¥{price}）。\n"
                  f"・{title}\n{url}\n\n"
                  "🌍 For overseas readers: the paid part includes a full English version (PayPal accepted).")
        for nid, t, key in picked:
            items.append({"note_id": nid, "key": key, "title": t, "stem": "", "footer": footer})
            have.add(key)
        slots_left -= len(picked)
        log.append(f"案内: {title[:24]}… 売上{x['sales']}・PV{x['pv']}・重み{x['score']:.2f} → {len(picked)}本に登録")
    if GO:
        MANIFEST.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    return log


# ---------- 2b. 価格（2026-12-13 オーナー「深く分析して適正化」） ----------
# 実測（ダッシュボード 11/16〜12/13）：有料2本は表示171回・開かれた5回・売上0円。
# 無料記事も新しいものは1本あたり平均4.2回しか開かれていない（表示→開封 3.7%）。
# **有料記事が開かれる回数は無料と大差なく、桁が足りない**＝5回開かれて0円は、価格の良し悪しを語れない。
# 目標は「初売上」（CLAUDE.md）。開かれる回数が少ないうちは、1回あたり買われる確率を上げる側に振る＝¥100。
# 売れ始めたら ¥300 の回を混ぜて比べる（売上が出るまでは比べる材料が無い）。
PRICES = [100, 300]
SALES_TOTAL = ROOT / "ops" / "note_sales_total.tsv"


def latest_sales_yen():
    if not SALES_TOTAL.exists():
        return None
    rows = [l.split("\t") for l in SALES_TOTAL.read_text(encoding="utf-8").splitlines()[1:] if l.strip()]
    try:
        return int(rows[-1][2].replace(",", "")) if rows else None
    except (ValueError, IndexError):
        return None


def plan_price(live: list[dict]) -> tuple[int, str, dict]:
    pv = {}
    for x in live:
        pr = promo_of(x["md"])[2]
        pv.setdefault(pr, {"本数": 0, "PV": 0})
        pv[pr]["本数"] += 1
        pv[pr]["PV"] += x["pv"] or 0
    yen = latest_sales_yen()
    if yen:
        n100 = pv.get(100, {}).get("本数", 0)
        n300 = pv.get(300, {}).get("本数", 0)
        pick = 300 if n300 < n100 else 100
        return pick, f"売上が出た（直近28日 {yen}円）。¥100 と ¥300 を交互に出して比べる（いま ¥100={n100}本・¥300={n300}本）", pv
    return 100, ("まだ売上0円。有料記事は1本あたり数回しか開かれない＝開いた人が買う確率を上げる側に振る"
                 "（初売上が先。売れ始めたら ¥300 と比べる）"), pv


# ---------- 3. 次の回の計画 ----------
def plan_next(live_all: list[dict], st: dict) -> dict:
    head, rows, _ = read_tsv(LEDGER)
    ix = {h: i for i, h in enumerate(head)} if head else {}
    perf = {t: {"n": 0, "pv": 0, "sales": 0} for t in TYPES}
    for r in rows:
        t = next((t for t in TYPES if r[ix["題材の型"]].startswith(t[:6])), None) if ix else None
        if not t:
            continue
        # 2026-12-25 改修：7日PV が埋まるのは公開7日後なので、それまでの回は PV 0・n だけ数えられ、
        #   『まだ誰も開いていない型』が高く引かれて同じ型（毎月更新の保存版）が6回続いた。
        #   → 7日PV が無い回は、公開2日以上たっていれば今の PV（ダッシュボード）で数える。2日未満は数えない。
        pv7, sl7 = (r[ix["7日PV"]] or ""), (r[ix["7日購入"]] or "")
        if pv7.isdigit():
            pv_n, sale_n = int(pv7), int(sl7) if sl7.isdigit() else 0
        else:
            nid = r[ix["note_id"]] if "note_id" in ix else ""
            try:
                age = (date.today() - date.fromisoformat(r[ix["公開予定日"]])).days
            except Exception:
                age = 0
            if not nid or nid not in st or age < 2:
                continue
            # 2026-12-28: ダッシュボードの数が空欄（読み取れなかった）回は 0 として数えない。
            #   第4回以降の空欄を 0 と数えて『毎月更新の保存版は開かれない（5本で PV 0）』と判定していたが、
            #   画面の実物では 7・4・2・9・2 回開かれていた（fetch_note_stats.py の題名の数字の不具合）。
            if st[nid].get("pv") is None:
                continue
            pv_n, sale_n = int(st[nid].get("pv") or 0), int(st[nid].get("sales") or 0)
        perf[t]["n"] += 1
        perf[t]["pv"] += pv_n
        perf[t]["sales"] += sale_n
    # 型の選び方：売上→PV の順で、ベータ分布の引きが最大の型。まだ2回未満の型は優先して試す。
    untried = [t for t in TYPES if perf[t]["n"] < 2]
    if untried:
        pick = untried[0]
        why = f"まだ{perf[pick]['n']}回しか試していない型を先に試す（各型2回ずつ）"
    else:
        # 2026-12-25 改修：旧式は『開いた人が買う率』だけを引いていたので、売上0のあいだは
        #   開かれない型ほど（PV が少ないほど）率が高く見えて選ばれていた。
        #   → 1本あたりの期待売上＝『1本あたり開かれる数』（ガンマ＝ポアソンの事後）×『開いた人が買う率』（ベータ）で引く。
        draws = {t: random.gammavariate(p["pv"] + 1, 1.0 / (p["n"] + 1))
                    * random.betavariate(p["sales"] + 1, max(p["pv"] - p["sales"], 0) + 1)
                 for t, p in perf.items()}
        pick = max(draws, key=draws.get)
        why = "各型の『1本あたり開かれる数×開いた人が買う率』の引きが最も高かった型"
    # 題材の候補：よく読まれている無料記事のタイトル（PV 上位）＝読者が来ている題材の近くで書く
    top = sorted(((v.get("pv") or 0, v.get("title", "")) for v in st.values() if v.get("pv")), reverse=True)[:12]
    price, price_why, arms = plan_price(live_all)
    plan = {
        "date": date.today().isoformat(),
        "type": pick, "why": why, "price": price, "price_why": price_why, "price_arms": arms,
        "type_performance": perf,
        "readers_come_for": [t for _, t in top],
        "note": "題材は readers_come_for の近く（同じ食材・同じ季節・同じ土地）で、今年・今月の事実を WebSearch で調べて一覧にする。",
    }
    if GO:
        PLAN.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    return plan


# ---------- 4. 一覧 ----------
def funnel_lines(live: list[dict]) -> list[str]:
    """2027-01-02 追加（オーナー『改善して、何が不足してたのか分析すること』）。
    有料の壁を3段に分けて毎朝数える：①表示（届いているか）②表示→開かれた率（無料との差）③開かれた→購入。
    ④題名の【英語版つき】の有無で開かれた率を分けて出す（1/2 から括弧なしを試すため）。
    数字は ops/note_stats.tsv（ダッシュボードの実物）から。重複公開の分も画面に出ている数なので含める。"""
    head, rows, _ = read_tsv(STATS)
    def n(v):
        v = (v or "").replace(",", "")
        return int(v) if v.isdigit() else None
    paid_ids = {x["nid"] for x in live}
    P = {"imp": 0, "pv": 0}; F = {"imp": 0, "pv": 0}
    br = {"あり": [0, 0], "なし": [0, 0]}
    for r in rows:
        d = dict(zip(head, r))
        i, v = n(d.get("imp")), n(d.get("pv"))
        if i is None or v is None:
            continue
        t = d.get("title", "")
        if d.get("note_id") in paid_ids:
            P["imp"] += i; P["pv"] += v
            k = "あり" if "英語版つき" in t else "なし"
            br[k][0] += i; br[k][1] += v
        elif (d.get("date") or "") >= "2026-12-11":
            F["imp"] += i; F["pv"] += v
    def pct(a, b): return f"{a / b * 100:.1f}%" if b else "-"
    sales = sum(x["sales"] for x in live)
    # 2027-01-02: 毎朝の値を1行ずつ残す（オーナー『日々分析して改善するように』）。同じ日は上書き。
    if GO:
        log_p = ROOT / "ops" / "logs" / "paid_funnel_daily.tsv"
        hdr = "date\tpaid_n\tpaid_imp\tpaid_pv\tpaid_ctr\tfree_imp\tfree_pv\tfree_ctr\tsales\tbracket_ctr\tnobracket_ctr\tnobracket_imp"
        old = log_p.read_text(encoding="utf-8").splitlines()[1:] if log_p.exists() else []
        today = date.today().isoformat()
        row = "\t".join([today, str(len(live)), str(P["imp"]), str(P["pv"]), pct(P["pv"], P["imp"]),
                         str(F["imp"]), str(F["pv"]), pct(F["pv"], F["imp"]), str(sales),
                         pct(br["あり"][1], br["あり"][0]), pct(br["なし"][1], br["なし"][0]), str(br["なし"][0])])
        rows = [r for r in old if not r.startswith(today)] + [row]
        log_p.write_text(hdr + "\n" + "\n".join(sorted(rows)) + "\n", encoding="utf-8")
    out = ["", "## 三段の壁（毎朝の実測）",
           f"- ① 表示：有料 {P['imp']}回（1本あたり {P['imp'] // max(len(live), 1)}回）",
           f"- ② 表示→開かれた率：有料 {pct(P['pv'], P['imp'])} ／ 同じ時期の無料 {pct(F['pv'], F['imp'])}",
           f"- ③ 開かれた→購入：{sales}冊 ／ 開かれた {P['pv']}回（判断線＝150回で無料部分の見せ方を変える・300回で毎日やめる案）",
           f"- ④ 題名の【英語版つき】：あり {pct(br['あり'][1], br['あり'][0])}（表示{br['あり'][0]}）／なし {pct(br['なし'][1], br['なし'][0])}（表示{br['なし'][0]}）"]
    return out


def dashboard(live: list[dict], plan: dict, log: list[str]) -> str:
    total_sales = sum(x["sales"] for x in live)
    lines = [f"# 有料テスト ダッシュボード（{date.today().isoformat()}・paid_optimizer.py が毎朝書く）", "",
             f"- 公開中の有料テスト: {len(live)}本／売上の合計（画面の数字）: {total_sales}",
             f"- 次に書く型: **{plan['type']}**（{plan['why']}）",
             f"- 次の価格: **¥{plan['price']}**（{plan['price_why']}）", "", "## 今朝の配分"]
    lines += [f"- {l}" for l in log] or ["- なし"]
    lines += funnel_lines(live)
    lines += ["", "## 各回", "| 記事 | 経過日数 | PV | 売上 |", "|---|---|---|---|"]
    lines += [f"| {x['md'].name[:40]} | {x['age']} | {x['pv']} | {x['sales']} |" for x in live] or ["| まだ無い | | | |"]
    lines += ["", "## 読者が来ている題材（PV上位・次の題材の近く）"]
    lines += [f"- {t}" for t in plan["readers_come_for"][:8]]
    txt = "\n".join(lines) + "\n"
    if GO:
        DASH.write_text(txt, encoding="utf-8")
    return txt


def main() -> None:
    st = stats()
    pub = published_paid()
    live = update_ledger(st, pub)
    log = allocate(live, st)
    plan = plan_next(live, st)
    print(dashboard(live, plan, log))
    print("（書き込み済み）" if GO else "（表示だけ。書くには --go）")


if __name__ == "__main__":
    main()
