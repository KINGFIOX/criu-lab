# Iterative migration（迭代预拷贝）

`criu.org` HOWTO「Iterative migration」的复现：多轮 pre-dump（进程持续跑，只搬 soft-dirty 脏页）→ 最后一轮真 dump（才冻结）→ rsync 整条增量链 → restore。

对比 `workload/live-migration/` 的单次大 dump：迭代预拷贝把停机窗口压到只剩最后一轮 final dump 的那一小口。

## 跑法

```sh
cd workload/iterative-migration
bash iterative-migrate.sh [轮数，默认 3]
```

环境变量可覆盖 `SRC`/`DST`/`CRIU`/`MPC`/`WORKERS`/`IMGDIR`/`STATUS`。

## 流程

1. 起 mpc，拿初始状态
2. N 轮 `pre-dump`（`--prev-images-dir` 指上一轮）——**进程全程不冻结**
3. 最后一轮 `dump --prev-images-dir` —— 这时才真正冻结
4. rsync 整条链（多轮目录 + final）
5. restore + 验证

## 实测观察（重要）

用 mpc（2 worker × 64 MiB，每 tick 50 次随机写，每秒约 5000 页）跑 3 轮：

```
轮 1: pages = 67346432 bytes, parent=无
轮 2: pages = 67260416 bytes, parent=../1   (少 21 页 ≈ 86 KB)
轮 3: pages = 67260416 bytes, parent=../2   (少 21 页 ≈ 86 KB)
```

**增量机制在工作**（pages 逐轮变小、parent 链正确建立、pre-dump 进程不停），但**省得很少**——因为 mpc 是「高速随机写」负载，pre-dump 间隔又短（1 秒），`rand_r` 大量重复命中同一批页，真正新脏的页很少。

**这正是「最坏增量场景」**：写密集 + 间隔短 = 增量收益低。要体现迭代预拷贝的停机收益，应该用「写少读多」的负载，或量化「final dump 的冻结窗口 vs 单次全量 dump」——后者的量化在 `ckptd bench` 的 `predump-splice-x3`（461ms vs dump 5247ms）里已经测过。

## 验证标准

restore 后：pid 不变、`verdict PASS`、generation 单调不减（从断点续跑）。
