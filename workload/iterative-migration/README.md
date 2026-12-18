# Iterative migration（迭代预拷贝）

`criu.org` HOWTO「Iterative migration」的复现：现起两台 Kata Containers 虚拟机 `oe-a-kata` / `oe-b-kata`，多轮 pre-dump（进程持续跑，只搬 soft-dirty 脏页）→ 最后一轮 dump（才冻结）→ restore。镜像先落在源 VM 本地盘，每轮写完就拷到目标 VM；冻结窗口里只需拷 final 一个目录。

和 `workload/live-migration/` 的区别：那边页经目标机 `criu page-server` 的 socket 直接写进目标机，源机不落盘；这边走「源机落盘 → 拷贝」，是 HOWTO 原本的做法。两边共用 `live-migration/` 里的 Kata 环境（`Dockerfile`、`kata-kernel.sh`、`live_migrate.py` 的 `kata_lab`/`KataNode`），前提见那边的 README。

## 跑法

```sh
cd workload/iterative-migration
python3 iterative_migrate.py      # 3 轮 pre-dump + final dump
python3 iterative_migrate.py 5    # 5 轮
```

环境变量：`SRC`/`DST`（容器名）、`CRIU`/`MPC`/`WORKERS`/`TOUCHES`/`IMGDIR`/`STATUS`。

## 流程

1. 在 `oe-a-kata` 起 mpc，拿初始状态
2. N 轮 `pre-dump --track-mem --prev-images-dir ../<上一轮>`，写源 VM 本地盘；每轮写完 `tar` 管道拷到 `oe-b-kata`。**进程全程不冻结**
3. `dump --leave-stopped --prev-images-dir ../<最后一轮>`：这时才冻结
4. 只拷 `final` 目录到 `oe-b-kata`，核对两端每轮 `pages-*.img` 字节数一致、`parent` 链完整
5. `oe-b-kata` 上 `restore -D final`，沿 `final → N → … → 1` 找回旧页
6. 验证

## 实测（2 worker × 64 MiB，TOUCHES=2，3 轮）

每轮用 `--display-stats` 取 CRIU 自己的页统计：

```
pre-dump 1: scanned 1828，skipped from parent    0，written 981 页，parent=无
pre-dump 2: scanned 3151，skipped from parent  879，written 793 页，parent=1
pre-dump 3: scanned 4474，skipped from parent 1556，written 812 页，parent=2
final dump: scanned 5887，skipped from parent 2243，written 903 页，parent=3

oe-b-kata 上的链：1 -> (无)  2 -> ../1  3 -> ../2  final -> ../3
```

- `skipped from parent`：本轮扫描到、但上一轮之后没被写过（soft-dirty 位为 0）的页。CRIU 只在 pagemap 里记一个指向 parent 的洞，不写页内容（`criu/mem.c` `generate_iovs` 里 `page_in_parent()` → `page_pipe_add_hole(PP_HOLE_PARENT)`）。
- `written`：本轮真正写进 `pages-*.img` 的页，约等于「写速率 × 轮间隔」，每轮 800–980 页（3.2–4.0 MB）。
- `skipped + written` 是进程当前的驻留页数，逐轮增长（981 → 1672 → 2368 → 3146），因为 mpc 不断写到新页。

final dump 冻结时只写了 903 页；同一时刻做一次全量 dump 要写 3146 页，冻结窗口里少搬 71%。驻留集越大、写得越稀疏，这个比例越高。

停机 = final dump 449 ms + 拷 final 目录 662 ms + restore 1251 ms = 2362 ms；预拷贝阶段 5961 ms 进程一直在跑。

早先 VM 版里「每轮只少 21 页」的现象，根因是系统 THP=always：64 MiB 匿名区全落在 2 MiB 大页上，写 1 字节就把整页标脏，每轮都重发全部 128 MiB。现在启动 mpc 前先 `prctl(PR_SET_THP_DISABLE)`，脏页按 4 KiB 计。

## 验证标准

脚本自动断言，全过打印 `PASS` 退出 0，否则打印 `FAIL: …` 退出 1；两种情况都删掉两个容器和 `criu-mig` 网络。

1. **pid 不变**
2. **verdict PASS**：mpc 自校验通过
3. **generation 续跑**：恢复后大于 final dump 前的值
4. **链完整**：两端每轮 `pages-*.img` 字节数一致，`parent` 软链逐级指向上一轮
