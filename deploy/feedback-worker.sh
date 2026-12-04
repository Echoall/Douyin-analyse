#!/usr/bin/env bash
# 每小时由 dya-feedback.timer 触发：有待处理的反馈工单才启动无人值守的 Manager（Claude Code）。
set -euo pipefail
umask 077
APP="$HOME/apps/dya"
REPO="${DYA_DEV_REPO:-$HOME/apps/dya-agent}"   # 无人值守专用克隆，避免和交互开发互相干扰
LOGDIR="$HOME/.local/share/dya/feedback-agent"
mkdir -p "$LOGDIR"
export PATH="$HOME/.local/bin:$PATH"

pending=$("$APP/.venv/bin/python" -m dya.tickets pending --count)
if [[ "$pending" == "0" ]]; then
    exit 0
fi

exec 9>"$LOGDIR/.lock"
flock -n 9 || { echo "上一次处理还没结束"; exit 0; }

log="$LOGDIR/$(date +%Y%m%d-%H%M).log"
echo "pending=$pending start=$(date -Is)" >"$log"
cd "$REPO"
git pull -q origin main || true
timeout 50m claude -p "$(cat docs/ops/FEEDBACK-AGENT.md)

现在有 $pending 张待处理工单。按手册逐张处理，最后输出一行总结。" \
    --permission-mode bypassPermissions --output-format text >>"$log" 2>&1 || echo "exit=$? $(date -Is)" >>"$log"
echo "end=$(date -Is)" >>"$log"
# 只保留最近 200 份日志
ls -1t "$LOGDIR"/*.log 2>/dev/null | tail -n +201 | xargs -r rm -f
