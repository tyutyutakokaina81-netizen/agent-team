#!/bin/bash
# Mac の claude ワーカー（docs/run_worker.sh）を止める。2026-12-11 オーナー指示「Macのワーカーは止めて」。
#
# 止めるもの（ワーカーを起動する入口の3つ）:
#   - com.agentteam.daily       … 毎朝 7:17 に run_worker.sh を起動する LaunchAgent
#   - com.agentteam.dispatcher  … 5分ごとに ops/run_requests/ を見て run_worker.sh を起動する LaunchAgent
#   - crontab の worker_dispatcher.sh の行 … 上と同じ役目の古い登録
# 止めないもの:
#   - com.agentteam.publish（毎朝 8:00 の公開 = ops/cowork_run.sh。claude を使わない）
#   - com.agentteam.awake（スリープ防止）
#
# 消さずに止める＝元に戻せる。plist は .disabled を付けて残し、crontab は控えを残す。
# 戻すとき: bash ops/stop_mac_worker.sh --undo
set -u
REPO="$HOME/agent-team-run"
LA="$HOME/Library/LaunchAgents"
BK="$HOME/.agent-team-dispatch"
mkdir -p "$BK"
TS=$(date +%Y-%m-%d_%H%M%S)
cd "$REPO" 2>/dev/null || { echo "✗ $REPO が見つかりません"; exit 1; }
LOG="ops/logs/stop_mac_worker_${TS}.log"
mkdir -p ops/logs

{
if [ "${1:-}" = "--undo" ]; then
  echo "=== 元に戻す ==="
  for L in com.agentteam.daily com.agentteam.dispatcher com.agentteam.daily-workflow com.agentteam.dashboard; do
    if [ -f "$LA/${L}.plist.disabled" ]; then
      mv "$LA/${L}.plist.disabled" "$LA/${L}.plist" && launchctl load "$LA/${L}.plist" 2>/dev/null
      echo "  戻した: $L"
    fi
  done
  last="$(ls -t "$BK"/crontab_before_stop_*.txt 2>/dev/null | head -1)"
  [ -n "$last" ] && crontab "$last" && echo "  crontab を戻した: $last"
else
  echo "=== Mac の claude ワーカーを止める ==="
  for L in com.agentteam.daily com.agentteam.dispatcher; do
    if [ -f "$LA/${L}.plist" ]; then
      launchctl unload "$LA/${L}.plist" 2>/dev/null
      mv "$LA/${L}.plist" "$LA/${L}.plist.disabled"
      echo "  止めた: ${L}（$LA/${L}.plist.disabled として残した）"
    elif [ -f "$LA/${L}.plist.disabled" ]; then
      launchctl unload "$LA/${L}.plist.disabled" 2>/dev/null
      echo "  停止済み: ${L}（前回止めた）"
    else
      echo "  無し: ${L}（登録されていない）"
    fi
  done
  if crontab -l 2>/dev/null | grep -q worker_dispatcher.sh; then
    crontab -l > "$BK/crontab_before_stop_${TS}.txt"
    crontab -l | grep -v worker_dispatcher.sh | crontab -
    echo "  crontab から worker_dispatcher.sh の行を外した（控え: $BK/crontab_before_stop_${TS}.txt）"
  else
    echo "  crontab に worker_dispatcher.sh の行は無い"
  fi
  # ★2026-12-11(2回目の実行で判明): crontab に**もう1本、7:17 に claude -p を直接呼ぶ行**が残っていた
  #   （run_worker.sh を通らない古い登録）。worker-prompt.txt を claude に渡す行も外す。
  if crontab -l 2>/dev/null | grep -q "worker-prompt.txt"; then
    crontab -l > "$BK/crontab_before_stop2_${TS}.txt"
    crontab -l | grep -v "worker-prompt.txt" | crontab -
    echo "  crontab から claude -p（worker-prompt.txt）の行を外した（控え: $BK/crontab_before_stop2_${TS}.txt）"
  fi
  # ★--legacy: 2026-06 の旧構成の残り（リポジトリから scripts/ ごと削除済み・旧クローン ~/agent-team を見ている）
  #   daily-workflow は本体が無く毎回 127 で失敗、dashboard は旧クローンの古いスクリプトを回している。
  if [ "${1:-}" = "--legacy" ]; then
    for L in com.agentteam.daily-workflow com.agentteam.dashboard; do
      if [ -f "$LA/${L}.plist" ]; then
        launchctl unload "$LA/${L}.plist" 2>/dev/null
        mv "$LA/${L}.plist" "$LA/${L}.plist.disabled"
        echo "  止めた: ${L}（旧構成の残り。.disabled として残した）"
      fi
    done
  fi
  # 中身の分からない agentteam の LaunchAgent は止めずに、何を動かしているかだけ出す（判断は code）
  for L in com.agentteam.daily-workflow com.agentteam.dashboard; do
    if [ -f "$LA/${L}.plist" ]; then
      echo "  --- ${L} が動かしているもの ---"
      plutil -extract ProgramArguments json -o - "$LA/${L}.plist" 2>/dev/null || grep -A6 ProgramArguments "$LA/${L}.plist"
      echo
    fi
  done
  # 走っている最中のワーカーがあれば止める（run_worker.sh が起動した claude -p だけ）
  pkill -f "docs/run_worker.sh" 2>/dev/null && echo "  実行中の run_worker.sh を止めた" || true
fi
echo
echo "=== いまの状態 ==="
launchctl list 2>/dev/null | grep -i agentteam || echo "  （agentteam の LaunchAgent は読み込まれていない）"
echo "--- crontab ---"
crontab -l 2>/dev/null | grep -i "agent" || echo "  （agent 関係の行なし）"
echo
echo "※ com.agentteam.publish（毎朝8:00の公開）が上の一覧にあれば、公開はこれまでどおり動きます。"
echo "STOP_COMPLETED"
} 2>&1 | tee "$LOG"

git add "$LOG" 2>/dev/null && git commit -q -m "owner: Mac ワーカー停止の結果 ${TS}" 2>/dev/null
for i in 1 2 3; do git push -q origin HEAD:main 2>/dev/null && break; git pull -q --rebase --autostash origin main 2>/dev/null; done
echo "（結果を code に送りました）"
