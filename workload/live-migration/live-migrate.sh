#!/bin/bash
# Live migration（冷迁移）：oe-a 上的 mpc 进程树 → dump(--leave-stopped 冻结不杀)
# → rsync 镜像 → oe-b restore → 验证 pid 不变 + 内存自校验 PASS。
#
# 前提：oe-a/oe-b 已按仓库 vm/provision.sh 配好互信；两端 /opt/criu-lab/workload/mpc 二进制一致。
# 用法：bash live-migrate.sh
set -u
CRIU=${CRIU:-/opt/criu/criu/criu}
MPC=${MPC:-/opt/criu-lab/workload/mpc}
SRC=${SRC:-oe-a}
DST=${DST:-oe-b}
STATUS=${STATUS:-/var/tmp/mpc.status}
IMGDIR=${IMGDIR:-/var/tmp/mig}
WORKERS=${WORKERS:-2}

echo "===== 幕1: $SRC 起 mpc，拿初始状态 ====="
ssh "$SRC" "pkill -9 -x mpc 2>/dev/null; rm -f $STATUS; \
  setsid --fork $MPC $WORKERS 64 50 $STATUS </dev/null >/dev/null 2>&1"
sleep 2
PID=$(ssh "$SRC" "pgrep -o -x mpc")
echo "mpc pid=$PID"
ssh "$SRC" "kill -USR1 $PID; sleep 1; cat $STATUS"

echo ""
echo "===== 幕2: dump --leave-stopped (冻结不杀) ====="
ssh "$SRC" "rm -rf $IMGDIR; mkdir -p $IMGDIR; \
  $CRIU dump -t $PID -D $IMGDIR -o dump.log -v4 --leave-stopped && echo 'dump OK'"
ssh "$SRC" "kill -0 $PID 2>/dev/null && echo '源进程仍存在(冻结中)' || echo '源进程已消失'"
echo "镜像文件数: $(ssh "$SRC" "ls $IMGDIR | wc -l")"

echo ""
echo "===== 幕3: rsync 镜像 $SRC -> $DST ====="
ssh "$DST" "rm -rf $IMGDIR; mkdir -p $IMGDIR"
ssh "$SRC" "rsync -a $IMGDIR/ $DST:$IMGDIR/" && echo "rsync OK"
echo "$DST 镜像文件数: $(ssh "$DST" "ls $IMGDIR | wc -l")"

echo ""
echo "===== 幕4: $DST restore + 验证 ====="
ssh "$DST" "$CRIU restore -d -D $IMGDIR -o restore.log -v4 && echo 'restore OK'"
sleep 2
RPID=$(ssh "$DST" "pgrep -o -x mpc")
echo "恢复后的 mpc pid=$RPID (应等于 $PID)"
ssh "$DST" "kill -USR1 $RPID; sleep 1; cat $STATUS"

echo ""
echo "===== 清理 ====="
ssh "$SRC" "kill -9 $PID 2>/dev/null; rm -f $STATUS; rm -rf $IMGDIR; echo '源端清理完'"
ssh "$DST" "kill -9 $RPID 2>/dev/null; rm -f $STATUS; rm -rf $IMGDIR; echo '目标端清理完'"
