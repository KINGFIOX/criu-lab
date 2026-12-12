#!/bin/bash
# Iterative migration（迭代预拷贝）：多轮 pre-dump（进程持续跑，只搬脏页）
# → 最后一轮 dump（真正冻结）→ rsync 整条增量链 → 目标机 restore → 验证。
#
# 对比 live-migrate.sh 的单次大 dump：这里用 soft-dirty 增量把停机窗口压到只有
# 最后一轮 final dump 的那一小口。
#
# 前提：oe-a/oe-b 已按仓库 vm/provision.sh 配好互信；两端 /opt/criu-lab/workload/mpc 二进制一致。
# 用法：bash iterative-migrate.sh [轮数，默认 3]
set -u
CRIU=${CRIU:-/opt/criu/criu/criu}
MPC=${MPC:-/opt/criu-lab/workload/mpc}
SRC=${SRC:-oe-a}
DST=${DST:-oe-b}
STATUS=${STATUS:-/var/tmp/mpc.status}
IMGDIR=${IMGDIR:-/var/tmp/iter}
WORKERS=${WORKERS:-2}
ROUNDS=${1:-3}

echo "===== 幕1: $SRC 起 mpc，拿初始状态 ====="
ssh "$SRC" "pkill -9 -x mpc 2>/dev/null; rm -f $STATUS; rm -rf $IMGDIR; \
  setsid --fork $MPC $WORKERS 64 50 $STATUS </dev/null >/dev/null 2>&1"
sleep 2
PID=$(ssh "$SRC" "pgrep -o -x mpc")
echo "mpc pid=$PID"
ssh "$SRC" "kill -USR1 $PID; sleep 1; cat $STATUS" | sed 's/^/  /'

echo ""
echo "===== 幕2: $ROUNDS 轮 pre-dump（进程持续跑，只搬脏页）====="
for i in $(seq 1 "$ROUNDS"); do
  ssh "$SRC" "mkdir -p $IMGDIR/$i"
  if [ "$i" -eq 1 ]; then
    PREV=""
  else
    PREV="--prev-images-dir=../$((i-1))"
  fi
  ssh "$SRC" "$CRIU pre-dump -t $PID -D $IMGDIR/$i $PREV -o dump.log -v4" \
    && echo "  pre-dump $i OK"
  ssh "$SRC" "kill -0 $PID 2>/dev/null && echo '  进程仍在跑(未冻结)'"
  ssh "$SRC" "kill -USR1 $PID; sleep 0.5; cat $STATUS" | grep -E "generation|verdict" | sed 's/^/  /'
  sleep 1
done

echo ""
echo "===== 幕3: 最后一轮 dump --prev-images-dir（真正冻结）====="
ssh "$SRC" "mkdir -p $IMGDIR/final; \
  $CRIU dump -t $PID -D $IMGDIR/final --prev-images-dir=../$ROUNDS -o dump.log -v4 --leave-stopped" \
  && echo "final dump OK"
ssh "$SRC" "kill -0 $PID 2>/dev/null && echo '源进程仍存在(冻结中)' || echo '源进程已消失'"
echo "各轮镜像大小:"
ssh "$SRC" "for d in $IMGDIR/*/; do echo \"  \$d: \$(du -sm \$d | cut -f1) MB\"; done"

echo ""
echo "===== 幕4: rsync 整条链 $SRC -> $DST ====="
ssh "$DST" "rm -rf $IMGDIR; mkdir -p $IMGDIR"
ssh "$SRC" "rsync -a $IMGDIR/ $DST:$IMGDIR/" && echo "rsync OK"
echo "$DST 镜像目录数: $(ssh "$DST" "ls -d $IMGDIR/*/ | wc -l")"

echo ""
echo "===== 幕5: $DST restore + 验证 ====="
ssh "$DST" "$CRIU restore -d -D $IMGDIR/final -o restore.log -v4 && echo 'restore OK'"
sleep 2
RPID=$(ssh "$DST" "pgrep -o -x mpc")
echo "恢复后的 mpc pid=$RPID (应等于 $PID)"
ssh "$DST" "kill -USR1 $RPID; sleep 1; cat $STATUS" | sed 's/^/  /'

echo ""
echo "===== 清理 ====="
ssh "$SRC" "kill -9 $PID 2>/dev/null; rm -f $STATUS; rm -rf $IMGDIR; echo '源端清理完'"
ssh "$DST" "kill -9 $RPID 2>/dev/null; rm -f $STATUS; rm -rf $IMGDIR; echo '目标端清理完'"
