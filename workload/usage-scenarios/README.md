# 在 Kata 中验证 CRIU 的五种用途

```bash
cd workload/usage-scenarios
python3 run.py          # 依次执行全部场景
python3 run.py clone    # 单独执行；也可选 rollback、reboot、hang、upgrade
```

需要 x86-64、Docker、KVM 和支持 CRIU 的 Kata guest 内核，配置见 [live-migration](../live-migration/README.md)。复用该目录的 `KATA_RUN_FLAGS`、`KataNode` 和 openEuler 镜像构建逻辑。仅用于隔离实验：guest 内放宽了权限，使用 `--network none`，不挂载宿主目录。脚本按容器 ID 清理自己创建的实例。

**保存的是 guest 里的进程，不是 QEMU 的整机快照。** `run.py` 在宿主编排；`worker.py` 由 `python3 -c` 在 guest 内执行，启动时生成随机标记、建立平方表并取第 10 项作为初始值。控制器用文件发命令，取走应答后删除它。worker 不从磁盘读回计数或标记。输出依次是容器 ID 前缀、操作、PID、启动标记和当前值。下列数字来自一次完整运行，标记和 inode 每次不同。

## 1. rollback：进程崩溃，能恢复到哪一步？

在值为 100 时 `criu dump --leave-running`。让原进程再加一次，收到 101 后发 `SIGKILL`，确认 `/proc/<pid>` 消失，再从检查点恢复。

```text
4d20dc08 reply 1002 96ead1841d95a7b2 100
4d20dc08 add 1002 96ead1841d95a7b2 101
4d20dc08 get 1002 96ead1841d95a7b2 100
4d20dc08 add 1002 96ead1841d95a7b2 101
```

已应答的那次加法丢了。进程恢复不会撤销外部客户端收到的应答，也不会回滚数据库。

## 2. clone：初始化一次，恢复出两个副本

`dump` 后复制镜像，在两个不同 `boot_id` 的 guest 中各 `restore` 一次。先只改 A，再读 B。

```text
61fb2829 add 1002 54fe9e7d86672c8d 101
4187a515 get 1002 54fe9e7d86672c8d 100
61fb2829 add 1002 54fe9e7d86672c8d 102
4187a515 add 1002 54fe9e7d86672c8d 101
```

两个副本继承相同的启动标记，但写入互不影响。真实服务若要求实例 ID 唯一，要在恢复后重新分配。这里只验证初始化状态复用，不测启动加速比。

## 3. reboot：先销毁源 VM，再启动新 VM

值到 101 后，控制器把镜像目录打包到宿主进程内存，删除源容器，随后才创建目标容器。两个 guest 没有同时存活。

```text
d4c1fc83 add 1002 22bc158f7fb004a2 101
source removed, checkpoint bytes: 9134080
b485a58f get 1002 22bc158f7fb004a2 101
b485a58f add 1002 22bc158f7fb004a2 102
```

新 guest 提供相同用户态文件。这是 guest 重建，不是宿主重启；宿主若也要重启，归档需另行持久化。

## 4. hang：恢复卡死现场，再解除阻塞

worker 自己持有匿名管道两端，没人写，读端也等不到 EOF。控制器在 dump 前和 restore 后都检查 `/proc/<pid>/syscall` 中的 x86-64 `read` 参数，并核对两个 fd 指向同一管道。

```text
pid=1002 read(3, ..., 1) blocked on pipe:[1164], writer=4
pid=1002 read(3, ..., 1) blocked on pipe:[1642], writer=4
```

管道 inode 变了，阻塞关系仍在。控制器向 `/proc/1002/fd/4` 写一个字节，原请求返回 100，下一次 `add` 得到 101。恢复本身没有解决卡死。

## 5. upgrade：在另一台 VM 上试恢复

源进程加载私有的 `libm.so.6` 副本 `math.so`，执行 `dump --leave-running`。只在试验 VM 给副本追加一个字节，要求恢复失败且错误指向该库的大小。换回原文件后再次恢复，调用 `sqrt`。

```text
File var/tmp/demo/math.so has bad size 899457 (expect 899456)
66df9a6d sqrt 1002 fa260c2c3fd2d68c 10
2eeacd0b get 1002 fa260c2c3fd2d68c 100
```

这演示的是文件大小不匹配，不是实际升级系统包，也不能证明同大小的替换库兼容。源进程始终保留原状态。
