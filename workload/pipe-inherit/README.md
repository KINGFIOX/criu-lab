# pipe-inherit

自校验的「半开管道 + `--inherit-fd` 重接」负载，dump/restore 走 CRIU 的 Python 绑定 pycriu（RPC）。对应 `criu.org` HOWTO「Inheriting FDs on restore」的 External unnamed pipes 例子。

- `writer.c`：只有几行的 C 子进程，往 stdout（管道写端）每 100 ms 写一个递增的 `uint64_t` counter
- `run_pycriu.py`：Python 编排器，起 writer → 读序号验证 → pycriu dump → restore 重接管道 → 读序号验证

## 编译与跑

前置：`/usr/sbin/criu` 可用（脚本里 `use_binary` 写死这个路径），仓库的 `criu/` 子模块已拉下——`import pycriu` 来自 `criu/lib/pycriu`，不是 pip 包。

```sh
cd workload/pipe-inherit
make                        # 编译 writer.c
sudo python3 run_pycriu.py  # 需要 root 跑 criu
```

镜像和日志落在 `/var/tmp/pipe-inherit-pycriu-img/`（`dump.log` / `restore.log`，log level 4）。

期望输出：

```
PASS initial flow (pre-dump)
old pipe inode = <inode>
PASS inherited flow (post-restore)
```

两个 PASS 都出现 = 成功；`sequence mismatch` 或退出码非 0 = 失败。脚本退出后 writer 因读端已关、写失败而自行退出，不用手动清理。

## 设计：Python 编排 + C 子进程

- **C 子进程**（`writer.c`）只做一件事：无限写递增 counter，简单到不需要任何编排逻辑
- **Python 编排器**（`run_pycriu.py`）做所有「麻烦事」：起子进程、`os.dup2` 固定 fd 3、填 pycriu 的 `CriuOpts`、调 `dump()`/`restore()`、断言序号连续性

这比纯 C 编排（fork + dup2 + 手拼 argv + waitpid）干净得多，也和 ckptd 项目「Python 封装 criu」的风格一致。

调 criu 不走 `subprocess` 调二进制，而是 `pycriu.criu().use_binary("/usr/sbin/criu")`：pycriu fork+exec 一个 `criu swrk` 子进程，之后的 `dump()` / `restore()` 都是通过 socketpair 收发 protobuf 请求/响应。

## 机制要点

1. dump 前：父进程（Python）握管道读端，writer（session leader）握写端——dump 只 dump writer，管道成 external 半截资源（`dump.log`：`Dumping pipe ... pipe_id ...`，不报错）
2. restore 时 Python 建新管道，`os.dup2(new_write, 3)` 把写端固定到 fd 3，再 `opts.inherit_fd.add(key="pipe:[<旧inode>]", fd=3)`。criu 拿 key 匹配镜像里记录的外部管道，把 writer 的 stdout 重接到 fd 3 指向的新管道（`restore.log`：`File pipe:[<旧inode>] will be restored from fd ...`）
3. fd 本体怎么到 criu 手里：`os.dup2` 出来的 fd 3 没设 `FD_CLOEXEC`，pycriu fork+exec `criu swrk` 时按普通 fd 继承带过去——与 CLI 的 `--inherit-fd 'fd[3]:...'` + `pass_fds=(3,)` 是同一条路，不是 SCM_RIGHTS
4. 自校验：restore 后从新管道读到的 counter 必须从 5 连续（不回退不重来），证明重接成功 + 子进程状态正确

## pycriu 写法与 CLI 参数的对应

| 概念 | CLI 写法 | pycriu 写法 |
|---|---|---|
| 镜像目录 | `-D <dir>` | `opts.images_dir_fd = os.open(dir, O_RDONLY \| O_DIRECTORY)` |
| 日志文件 | `--log-file <path>` | `opts.log_file = "dump.log"` |
| 继承 fd | `--inherit-fd 'fd[3]:pipe:[inode]'` + `pass_fds=(3,)` | `opts.inherit_fd.add(key="pipe:[inode]", fd=3)` + `os.dup2(new_write, 3)` |

两处和 CLI 直觉不同的：

- **镜像目录传 fd 不传字符串**：`images_dir_fd` 是 RPC 的 required 字段，criu 按 `/proc/<调用方 pid>/fd/<n>` 重新打开目录（`cr-service.c` 的 `resolve_images_dir_path`），与进程 cwd 无关；传字符串 `images_dir` 则由 `criu swrk` 子进程按自己的 cwd 解析
- **`log_file` 只能纯文件名**：带 `/` 被 `cr-service.c` 直接拒绝（`No subdirs are allowed in log_file name`），日志落在镜像目录里。pycriu 起 swrk 子进程时关了它的 stderr，所以这个错在 Python 侧只表现为笼统的 `Bad options`

## 与 tcp-pair 的区别

- `tcp-pair`：测「完整可 dump 的资源」（TCP 连接两端都在树内，soccr 原样冻结）
- `pipe-inherit`：测「半截资源」——管道一端在树外，必须 `--inherit-fd` 重接

这正是 CRIU 的两类边界：能完整 dump 的（内存/完整管道/完整 TCP）vs 需要 external 处理的（半开管道/半开 socket/换文件）。
