#!/bin/bash
# Redirect the restored writer to a new file. Open FD 7 inside the elevated
# shell because sudo normally closes descriptors above standard error.
set -u
CRIU=${CRIU:-/usr/sbin/criu}
W=/var/tmp/inherit-demo
OLD=${OLD:-/tmp/inherit-old}
NEW=${NEW:-/tmp/inherit-new}

rm -f "$OLD" "$NEW"; sudo rm -rf "$W"; mkdir -p "$W/img"

cat > "$W/writer.sh" <<'EOF'
#!/bin/sh
i=0
while :; do
  echo "line $i  $(date +%H:%M:%S)"
  i=$((i+1))
  sleep 1
done
EOF
chmod +x "$W/writer.sh"

echo "===== 1. Start writer: stdout -> $OLD ====="
setsid --fork sh -c "cd / && exec $W/writer.sh" </dev/null >"$OLD" 2>&1 &
sleep 3
PID=$(pgrep -o -f "$W/writer.sh")
echo "writer PID=$PID"

echo ""
echo "===== 2. dump ====="
sudo "$CRIU" dump -t "$PID" -D "$W/img" -o "$W/dump.log" -v4 && echo ">>> dump OK"
ps -p "$PID" >/dev/null 2>&1 && echo ">>> Writer PID still present" || echo ">>> Writer exited after dump"
L1=$(wc -l <"$OLD"); sleep 2; L2=$(wc -l <"$OLD")
echo ">>> Old file line count: $L1 -> $L2 (should be unchanged)"

echo ""
echo "===== 3. Restore with --inherit-fd ====="
sudo sh -c "$CRIU restore -d -D $W/img -o $W/restore.log -v4 --inherit-fd 'fd[7]:tmp/inherit-old' 7>$NEW" \
  && echo ">>> restore OK"
sleep 3

echo ""
echo "===== 4. Check output redirection ====="
echo "--- $OLD (should stop at $L2 lines)---"; tail -3 "$OLD"
echo "--- $NEW (output after restore)---"; cat "$NEW"
echo ""
if [ -s "$NEW" ] && [ "$(wc -l <"$OLD")" -eq "$L2" ]; then
  echo ">>> PASS: old file stopped growing; new file received output"
else
  echo ">>> FAIL: unexpected file contents"
fi

echo ""
sudo pkill -f "$W/writer.sh" 2>/dev/null; rm -f "$OLD"; sudo rm -f "$NEW"; echo "Cleanup complete"
