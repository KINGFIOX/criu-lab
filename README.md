# criu-lab

基于 CRIU 的周期性检查点与多机迁移框架，以及上游贡献 `crit merge`。

## 组成

- `criu/`：fork 自 `checkpoint-restore/criu` 的 git submodule，分支 `criu-lab`（= `criu-dev` + `crit-merge`）。
- `workload/mpc/`：自校验的多进程内存负载（supervisor + N 个 worker，管道、MAP_SHARED 计数页、私有脏页）。
- `workload/tcp-pair/`：活跃 TCP 连接 C/R 演示（Simple TCP pair）。
- `workload/live-migration/`：两台 Kata Containers 虚拟机之间的 page-server 预拷贝迁移。
- [workload/usage-scenarios/](workload/usage-scenarios/)：Kata 中的故障回滚、预热克隆、跨重启恢复、卡死复现和升级演练。
- `ckptd/`：检查点框架（标准库 Python，分 store / policy / daemon / remote / migrate / bench 六层）。


## 构建与测试

```bash
# 编译上游 criu
cd criu && sudo contrib/dependencies/apt-packages.sh && make -j12

# 编译负载
cd ../workload/mpc && make

# 单次 C/R 冒烟
setsid --fork ./mpc 4 64 50 /var/tmp/mpc.status </dev/null >/dev/null 2>&1
P=$(pgrep -o -x mpc)
sudo ../../../criu/criu/criu dump -t "$P" -D /var/tmp/mpc-img -o dump.log -v4
sudo ../../../criu/criu/criu restore -D /var/tmp/mpc-img -d -o restore.log -v4
kill -USR1 "$P"; sleep 1; cat /var/tmp/mpc.status   # verdict PASS

# 周期性检查点（含合并）
cd ../../../ckptd
sudo python3 -m ckptd run --criu-src ../criu --root /var/tmp/ckptd-store --pid "$P" \
  --interval 3 --keep-last 2 --max-depth 3 --rounds 6
sudo python3 -m ckptd list --root /var/tmp/ckptd-store
kill -TERM "$P"
sudo python3 -m ckptd restore --criu-src ../criu --root /var/tmp/ckptd-store
```

## crit merge

```bash
# 单元测试
cd criu/test/others/crit
PYTHONPATH=../../../lib:../../../crit /usr/bin/python3 crit_merge_tests.py   # PASS: crit merge

# 端到端（3 次快照 → 合并 → 删链 → 恢复）
cd ../mem-snap && sudo ./run-snap-merge.sh                                  # Test PASSED
```

## 测试

```bash
cd ckptd && python3 -m unittest discover -s tests -v   # Ran 19 tests ... OK
```
