## Kata 环境

### 前提

- 宿主机有 `/dev/kvm`；Docker 23+（用 `--runtime io.containerd.kata.v2` 直接指名 shim v2，不用改 `daemon.json`、不用重启 dockerd）
- Kata 4.4.0 静态包解压到 `/opt/kata`，并 `ln -s /opt/kata/runtime-rs/bin/containerd-shim-kata-v2 /usr/local/bin/`
- 运行一次 `sh kata-kernel.sh`

### 为什么要重编 guest 内核

Kata 自带的 guest 内核（`config-6.18.62-211`）为小体积裁掉了 CRIU 依赖的选项，原样跑 `criu dump` 报 `Can't open 4/task/4/children`，`criu check` 报 `Dirty tracking is OFF`、`UFFD is not supported`。`kata-kernel.sh` 以 Kata 的 config 为底，只打开下面这些，再把 `/etc/kata-containers/runtime-rs/configuration.toml` 的 `kernel` 指向新内核（Kata 先读 `/etc`，`/opt/kata` 下的默认配置和自带内核不动）：

| 选项 | CRIU 里谁用 |
|---|---|
| `CHECKPOINT_RESTORE` | `ns_last_pid` 写指定 pid、`/proc/*/map_files`、`PR_SET_MM` |
| `PROC_CHILDREN` | `/proc/<pid>/task/<tid>/children` 遍历进程树 |
| `MEM_SOFT_DIRTY` | `--track-mem` 增量 pre-dump |
| `KCMP` | 判断两进程是否共享 fd / mm |
| `UNIX_DIAG` `INET_DIAG` `INET_TCP_DIAG` `INET_UDP_DIAG` `NETLINK_DIAG` | sock_diag 收集 socket 状态 |
| `USERFAULTFD` | lazy-pages（本实验不用） |
| `TRANSPARENT_HUGEPAGE` | 和常规发行版内核一致（THP=always），负载里再用 `PR_SET_THP_DISABLE` 关掉 |

### 容器参数

`--init --cap-add ALL --security-opt seccomp=unconfined --security-opt apparmor=unconfined --security-opt systempaths=unconfined`

- `--init`：PID 1 换成 docker-init。PID 1 是 `sleep` 时不回收孤儿，restore 失败留下的僵尸会占住原 pid，下次报 `Can't fork for <pid>: File exists`。
- `systempaths=unconfined`：默认 `/proc/sys` 只读，CRIU 写不了 `ns_last_pid`。
- 不用 `--privileged`：Kata 下 `--privileged` 会把宿主设备透传进 VM，shim 找不到对应 host path 直接失败。

### 两个和 runc 容器不同的地方

- Kata guest 里解析不了 Docker 内置 DNS（127.0.0.11 靠宿主机 netns 的 iptables 转发），所以 page-server 地址用 IP。
- `docker cp` 拒绝镜像目录里的 `parent -> ../1` 相对软链，所以改用两端 `tar` 管道，并排除 `parent`（DST 的 page-server 已经建好了它）。

