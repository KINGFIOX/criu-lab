#!/bin/bash
# 演示：dump/restore 一条活跃的 ESTABLISHED TCP 连接，验证连接原样复活（非重连）。
# 关键判定：server 端 "New connection" 只出现 1 次 —— 若 restore 是重连，会再打印一次。
#
# 对应 criu.org HOWTO「Simple TCP pair」。注意：新版 criu 需显式 --tcp-established，
# 否则 dump 报「inet: Connected TCP socket, consider using --tcp-established option.」
set -u
cd "$(dirname "$0")"
CRIU=${CRIU:-/usr/sbin/criu}
PORT=${PORT:-5555}
LOG=${LOG:-/var/tmp/tcp-pair}
rm -rf "$LOG"; mkdir -p "$LOG"

gcc -Wall -Wextra -O2 -o tcp-howto tcp-howto.c || exit 1

setsid --fork ./tcp-howto "$PORT" </dev/null >"$LOG/srv.log" 2>&1 &
sleep 0.5
SRV=$(pgrep -o -f "./tcp-howto $PORT")

setsid --fork ./tcp-howto 127.0.0.1 "$PORT" </dev/null >"$LOG/cli.log" 2>&1 &
sleep 2
CLI=$(pgrep -o -f "./tcp-howto 127.0.0.1 $PORT")

echo "server=$SRV client=$CLI"
echo "--- 连接状态 ---"; ss -tn 2>/dev/null | grep ":$PORT" || netstat -tn 2>/dev/null | grep ":$PORT"
echo "--- dump 前 client 日志 ---"; cat "$LOG/cli.log"

sudo rm -rf "$LOG/img"; sudo mkdir -p "$LOG/img"
sudo "$CRIU" dump -t "$CLI" -D "$LOG/img" -v4 -o "$LOG/dump.log" --tcp-established \
  && echo ">>> dump OK"
ps -p "$CLI" >/dev/null 2>&1 && echo ">>> client 还在?" || echo ">>> client 已被 dump 收走"
L1=$(wc -l <"$LOG/cli.log"); sleep 2; L2=$(wc -l <"$LOG/cli.log")
echo ">>> 冻结窗口: client 日志 $L1 -> $L2 行"

sudo "$CRIU" restore -d -D "$LOG/img" -v4 -o "$LOG/restore.log" --tcp-established \
  && echo ">>> restore OK"
sleep 2

echo "--- client 日志(应接着递增) ---"; cat "$LOG/cli.log"
echo "--- server 日志 ---"; cat "$LOG/srv.log"
NC=$(grep -c 'New connection' "$LOG/srv.log")
echo ">>> New connection 次数 = $NC  (1 = 原样复活, >1 = 重连)"
echo "--- 连接状态 ---"; ss -tn 2>/dev/null | grep ":$PORT" || netstat -tn 2>/dev/null | grep ":$PORT"

sudo pkill -f 'tcp-howto' 2>/dev/null
echo "cleaned"
