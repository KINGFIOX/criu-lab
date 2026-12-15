# 自包含的 parasite 最小示例（不依赖 CRIU 的 compel 库）

`target.c` 是"被 parasite 的进程"：注册 `on_usr1`，打印函数地址后停在 `pause()`。
`parasite.c` 是一段 freestanding、位置无关的代码，被塞进 `target` 的地址空间，
以 `target` 的身份查它自己的 `SIGUSR1` handler 和 PID，把结果写进共享内存后 `int3` 停住。
`mini_compel.c` + `mini_compel.h` 是裁剪版的 compel（约 200 行），只保留这条链路：
冻结目标、在目标进程里跑一条 syscall、共享一块 memfd 内存、放 payload、撤出并恢复。
`demo.c` 启动 target、读它打印的地址、注入、核对、恢复，再真的发 `SIGUSR1` 验证原 handler。

没有任何文件依赖 `../../criu/`；编译产物在 `.build/`，且不会以源码形式出现在上层。

## 运行

```sh
make run RUNNER=sudo
```

`parasite` 作为普通子进程即可，但 `PTRACE_*` 需要对目标进程的权限，所以用 `sudo` 跑 demo。

## 文件与职责

- `target.c` —— 被注入的进程
- `parasite.c` / `parasite.h` —— 注入到目标里的 payload
- `mini_compel.c` / `mini_compel.h` —— 裁剪版注入引擎
- `demo.c` —— 协调者
- `Makefile` —— 把 `parasite.c` 编译成原始二进制，再经 `objcopy` 转成 `demo` 里能链接的 blob

## 对照真实 CRIU

| 本示例 | CRIU |
|---|---|
| `mc_stop_task` | `compel_stop_task` |
| `mc_prepare` | `compel_prepare` |
| `mc_syscall`（在目标代码段借 3 字节，用完写回） | `compel_syscall` / `compel_execute_syscall` |
| `mc_infect`（memfd 双映射，写 blob） | `compel_infect` / `parasite_memfd_exchange` |
| `mc_call` | `compel_rpc_call_sync` |
| `mc_read_args` | `compel_parasite_args` |
| `mc_cure` | `compel_cure` + `compel_resume_task` |

真实 CRIU 还做但本示例省略：parasite 常驻 daemon（用 socket 多次往返命令，本示例只跑一次）、
`rt_sigreturn` 恢复（本示例直接 `SETREGS` 恢复）、信号屏蔽、重定位/GOT、以及跨 32/64 位兼容。
