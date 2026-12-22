# Live migration（page-server 预拷贝）

`criu.org` HOWTO「Live migration」的复现：现起两台 Kata Containers 虚拟机 `oe-a-kata` / `oe-b-kata`（openEuler 24.03-LTS-SP2 用户态，各自一个 guest 内核），把 mpc 从前者迁到后者。内存页经目标机上 `criu page-server` 的 TCP socket 直接写进目标机的镜像目录，源机不落盘 `pages-*.img`。跑完删容器和网络，不留状态。

- `live_migrate.py`：起负载 → N 轮 pre-dump 推页（进程不停）→ final dump 推页（冻结）→ 拷非内存镜像 → 目标机 restore → 验证
- `Dockerfile`：openEuler 24.03-LTS-SP2 镜像，从 `criu/` 子模块编 CRIU，加 mpc；镜像缺失时 `live_migrate.py` 自动构建
- `kata-kernel.sh`：重编 Kata guest 内核，打开 CRIU 需要的选项

## 数据流

```
SRC                                            DST
criu pre-dump/dump --page-server ──TCP:PORT──► criu page-server -D IMGDIR/<轮>
  └─ 页：vmsplice → pipe → splice → socket      └─ 写 pagemap-*.img + pages-*.img
  └─ 非内存镜像（core/mm/pstree/fdinfo…）写本地 ──tar 管道──► IMGDIR/final
```

- 每轮一个 page-server 进程：`page-server -d` 绑定端口后才返回，返回即可连接；dump 结束发 `PS_IOV_CLOSE`，page-server 退出（`page-xfer.c` 的 `page_server_serve`）。
- 增量：每轮带 `--prev-images-dir ../<上一轮>`，两端各建一个 `parent` 软链。源端靠 soft-dirty 只发上一轮之后写过的页；目标端 page-server 打开 parent 的 pagemap 校验 hole（日志 `Checking ... hole` / `Found ...`），restore 时沿 `parent` 链找回旧页。
- page-server 只承载 pagemap/pages。其余镜像本来就小（本负载约 0.5 MB），在冻结窗口内拷贝。

## 跑法

```sh
cd workload/live-migration
python3 live_migrate.py      # 2 轮 pre-dump + final dump
python3 live_migrate.py 0    # 不预拷贝：一次 dump 直推 socket
```

环境变量：`SRC`/`DST`（容器名，默认 `oe-a-kata`/`oe-b-kata`）、`DST_ADDR`（默认取 `docker inspect` 的 DST IP）、`PORT`/`CRIU`/`MPC`/`WORKERS`/`TOUCHES`/`IMGDIR`/`STATUS`。

脚本在宿主机上跑，经 `docker exec <容器> sh -c <cmd>` 进两台 VM 执行命令；final 轮的非内存镜像用 `docker exec SRC tar -c` → `docker exec -i DST tar -x` 拷过去。

## 负载参数

mpc 每 worker 64 MiB，`TOUCHES`（默认 2）= 每 10 ms tick 随机写的页数。启动时经 `python3 -c` 对 mpc 设 `PR_SET_THP_DISABLE` 后 execv：系统 THP=always 时 64 MiB 匿名区全是 2 MiB 大页，写 1 字节就把整页 2 MiB 标脏，每轮 pre-dump 都会重发全部 128 MiB，增量失效。

## 实测（2 worker × 64 MiB，TOUCHES=2）

| 轮 | oe-b-kata 经 socket 收到 | oe-a-kata 本地 pages |
|---|---|---|
| pre-dump 1 | 4.3 MB | 0 |
| pre-dump 2 | 3.1 MB | 0 |
| final dump | 3.3 MB | 0 |

停机 = final dump 760 ms + 非内存镜像拷贝 271 ms（24 个文件，0.44 MB）+ restore 530 ms = 1561 ms。

两台 VM 的 `boot_id` 不同、内核是 Kata guest 的 6.18.62（宿主机是 7.0.0），restore 跨的是两个独立内核。未关 THP 时三轮各约 134 MB。

## 验证标准

脚本自动断言下面四条，全过打印 `PASS` 退出 0；任一不满足或任一容器内命令失败打印 `FAIL: …` 退出 1。两种情况都会删掉两个容器和 `criu-mig` 网络。

1. **pid 不变**：DST 上 `pgrep -x mpc` 等于 SRC dump 时的 pid
2. **verdict PASS**：mpc 自校验通过（私有页内容 + 共享计数一致）
3. **generation 续跑**：恢复后 generation 大于 dump 前的值
4. **页走 socket**：SRC 各轮目录里没有 `pages-*.img`，DST 各轮目录里有

## 日志里的预期 Error

final 轮 `page-server.log` 有一行 `No parent image found, though parent directory is set`。它对应 `pagemap-shmem-*.img`（mpc 的共享计数页）：pre-dump 不发 shmem 页，parent 里没有这个文件，page-server 打印后按无 parent 继续（`page-xfer.c` `open_page_local_xfer`）。restore 正常。
