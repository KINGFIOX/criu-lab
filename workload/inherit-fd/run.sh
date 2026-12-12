#!/bin/bash
# Inheriting FDs on restore：dump 一个持续写日志的进程，restore 时用 --inherit-fd
# 把它的 stdout 从 /tmp/inherit-old 换成 /tmp/inherit-new。
#
# 关键坑：sudo 会关闭 0/1/2 以外的 fd。所以 7> 重定向必须发生在 sudo 之后的
# shell 内部（sudo sh -c '... 7>new'），不能放在 sudo 外面，否则报
# "Can't fstat inherit fd 7: Bad file descriptor"。
#
# 对应 criu.org HOWTO「Inheriting FDs on restore」的 Regular files 例子。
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

echo "===== 幕1: 起进程，stdout -> $OLD ====="
setsid --fork sh -c "cd / && exec $W/writer.sh" </dev/null >"$OLD" 2>&1 &
sleep 3
PID=$(pgrep -o -f "$W/writer.sh")
echo "writer PID=$PID"

echo ""
echo "===== 幕2: dump ====="
sudo "$CRIU" dump -t "$PID" -D "$W/img" -o "$W/dump.log" -v4 && echo ">>> dump OK"
ps -p "$PID" >/dev/null 2>&1 && echo ">>> 进程还在?" || echo ">>> 进程已被 dump 收走"
L1=$(wc -l <"$OLD"); sleep 2; L2=$(wc -l <"$OLD")
echo ">>> old 行数 $L1 -> $L2（冻结确认）"

echo ""
echo "===== 幕3: restore + --inherit-fd 换输出 ====="
sudo sh -c "$CRIU restore -d -D $W/img -o $W/restore.log -v4 --inherit-fd 'fd[7]:tmp/inherit-old' 7>$NEW" \
  && echo ">>> restore OK"
sleep 3

echo ""
echo "===== 幕4: 验证输出切换 ====="
echo "--- $OLD 内容（应停在 dump 那一刻，共 $L2 行）---"; tail -3 "$OLD"
echo "--- $NEW 内容（恢复后继续写）---"; cat "$NEW"
echo ""
if [ -s "$NEW" ] && [ "$(wc -l <"$OLD")" -eq "$L2" ]; then
  echo ">>> 判定：old 不再增长、new 有内容 = 输出成功切换到新文件 ✅"
else
  echo ">>> 判定：异常 ❌"
fi

echo ""
sudo pkill -f "$W/writer.sh" 2>/dev/null; rm -f "$OLD"; sudo rm -f "$NEW"; echo "清理完"
