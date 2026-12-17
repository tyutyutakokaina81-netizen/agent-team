#!/usr/bin/env python3
"""全記事のコメント数を公開APIで読み、前回より増えた記事を返信の対象として書き出す。

GitHub Actions（ネットあり・ログインなし）で毎朝動く。読み取りのみ。
- 一覧: https://note.com/api/v2/creators/<urlname>/contents?kind=note&page=N
- 一覧にコメント数が無ければ、1本ずつ https://note.com/api/v3/notes/<key> を読む
出力:
- ops/comments/comment_counts.tsv   key <TAB> comment_count <TAB> title <TAB> 確認日
- ops/comments/new_comment_targets.tsv  key <TAB> 前回 <TAB> 今回 <TAB> title <TAB> 見つけた日 <TAB> 状態(OPEN/DONE)
  （Mac の朝の便が OPEN の記事だけ開いてコメントを取り、返信が済んだら DONE にする）
- ops/logs/comment_watch_last.txt   要約と、APIの形（キー名）の記録
"""
import json, time, datetime, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
URLNAME = "safe_canna441"
COUNTS = ROOT / "ops/comments/comment_counts.tsv"
TARGETS = ROOT / "ops/comments/new_comment_targets.tsv"
LOG = ROOT / "ops/logs/comment_watch_last.txt"
UA = {"User-Agent": "Mozilla/5.0"}
log = []


def get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode("utf-8"))


def count_of(item):
    for k in ("commentCount", "comment_count", "commentsCount", "comments_count"):
        if isinstance(item.get(k), int):
            return item[k]
    return None


def list_all():
    out, page = [], 1
    while page < 80:
        d = get(f"https://note.com/api/v2/creators/{URLNAME}/contents?kind=note&page={page}")
        data = d.get("data") or {}
        items = data.get("contents") or []
        if page == 1 and items:
            log.append("一覧の1件目のキー: " + ",".join(sorted(items[0].keys())))
        for it in items:
            out.append(it)
        if data.get("isLastPage") or not items:
            break
        page += 1
        time.sleep(0.6)
    return out


def main():
    today = datetime.date.today().isoformat()
    prev = {}
    if COUNTS.exists():
        for ln in COUNTS.read_text(encoding="utf-8").splitlines()[1:]:
            p = ln.split("\t")
            if len(p) >= 2 and p[1].isdigit():
                prev[p[0]] = int(p[1])
    items = list_all()
    rows, per_note = [], 0
    for it in items:
        key = it.get("key") or ""
        if not key:
            continue
        c = count_of(it)
        if c is None:   # 一覧に無ければ1本ずつ
            try:
                nd = get(f"https://note.com/api/v3/notes/{key}").get("data") or {}
                if per_note == 0:
                    log.append("v3 記事のキー(comment系): " + ",".join(k for k in nd.keys() if "comment" in k.lower()))
                c = count_of(nd)
                per_note += 1
                time.sleep(0.4)
            except Exception as e:
                c = None
        rows.append((key, c, (it.get("name") or "").replace("\t", " ")))
    # 書き出し
    COUNTS.parent.mkdir(parents=True, exist_ok=True)
    COUNTS.write_text("key\tcomment_count\ttitle\tchecked\n" + "".join(
        f"{k}\t{'' if c is None else c}\t{t}\t{today}\n" for k, c, t in rows), encoding="utf-8")
    have = TARGETS.read_text(encoding="utf-8") if TARGETS.exists() else "key\tprev\tnow\ttitle\tfound\tstate\n"
    first_run = not prev
    new = 0
    for k, c, t in rows:
        if c is None:
            continue
        p = prev.get(k, 0)
        # 初回は基準を作るだけ。ただしコメントがある記事は、返信済みか Mac 側で確かめるため一度だけ OPEN にする
        if (first_run and c > 0) or (not first_run and c > p):
            open_rows = [l.split("\t") for l in have.splitlines()
                         if l.startswith(k + "\t") and l.endswith("\tOPEN")]
            if any(r[2].isdigit() and int(r[2]) >= c for r in open_rows):
                continue   # 同じ数でもう対象に入っている
            have += f"{k}\t{p}\t{c}\t{t}\t{today}\tOPEN\n"
            new += 1
    TARGETS.write_text(have, encoding="utf-8")
    known = sum(1 for _, c, _ in rows if c is not None)
    withc = sum(1 for _, c, _ in rows if c)
    log.insert(0, f"{today} 記事 {len(rows)}本 / コメント数が読めた {known}本 / コメントのある記事 {withc}本 / 新しく対象にした {new}本"
               + ("（初回＝基準作り）" if first_run else ""))
    LOG.parent.mkdir(parents=True, exist_ok=True)
    LOG.write_text("\n".join(log) + "\n", encoding="utf-8")
    print("\n".join(log))


if __name__ == "__main__":
    main()
