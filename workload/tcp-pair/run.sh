#!/bin/bash
# Restore an established TCP client. The server should accept only once,
# and the client log should resume growing after restore.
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
echo "--- Connection state ---"; ss -tn 2>/dev/null | grep ":$PORT" || netstat -tn 2>/dev/null | grep ":$PORT"
echo "--- Client log before dump ---"; cat "$LOG/cli.log"

sudo rm -rf "$LOG/img"; sudo mkdir -p "$LOG/img"
sudo "$CRIU" dump -t "$CLI" -D "$LOG/img" -v4 -o "$LOG/dump.log" --tcp-established \
  && echo ">>> dump OK"
ps -p "$CLI" >/dev/null 2>&1 && echo ">>> Client PID still present" || echo ">>> Client exited after dump"
L1=$(wc -l <"$LOG/cli.log"); sleep 2; L2=$(wc -l <"$LOG/cli.log")
echo ">>> Client log during downtime: $L1 -> $L2 lines"

sudo "$CRIU" restore -d -D "$LOG/img" -v4 -o "$LOG/restore.log" --tcp-established \
  && echo ">>> restore OK"
sleep 2

echo "--- Client log (sequence should continue) ---"; cat "$LOG/cli.log"
echo "--- Server log ---"; cat "$LOG/srv.log"
NC=$(grep -c 'New connection' "$LOG/srv.log")
echo ">>> New connection count = $NC  (1 = restored, >1 = reconnected)"
echo "--- Connection state ---"; ss -tn 2>/dev/null | grep ":$PORT" || netstat -tn 2>/dev/null | grep ":$PORT"

sudo pkill -f 'tcp-howto' 2>/dev/null
echo "cleaned"
