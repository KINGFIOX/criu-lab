# fd-passing：CRIU 传句柄的最小 demo

用 `sendmsg`/`recvmsg` + `SCM_RIGHTS` 把 pipe 写端从一个进程传给另一个进程。这是 CRIU `drain_fds` 传 fd 的底层机制，抽掉了 parasite/socket-RPC 等所有外围，只剩传句柄本身。

## 代码逻辑

1. 父进程 `pipe()` 建一条匿名管道，`socketpair(AF_UNIX, SOCK_SEQPACKET)` 建传 fd 的通道。
2. 父进程 `send_fd(sv[1], pipefd[1])` 把 **pipe 写端**经 socket 传给子进程。
3. 子进程 `recv_fd(sv[0])` 收到一个**新 fd 号**（指向同一个 pipe 内核对象），往里写 `"hello"`。
4. 父进程从自己留着的 pipe 读端（fd 3）读到同一份 `"hello"`。

## 运行

```sh
cc -Wall -Wextra -o fdpass fdpass.c && ./fdpass
```

输出（子进程收到 fd=7，父进程原 fd=4，**号不同、对象相同**）：

```text
[child] 收到 fd=7，往里写 "hello"
[parent] 我的 pipe 写端 fd=4，读端 fd=3
[parent] 经 socket 发送 fd=4
[parent] 从 fd=3 读到: "hello"
[parent] 结论：两个进程的 fd 号不同，但指向同一个 pipe 内核对象
```

## 两个核心函数

`send_fd`：把 `SCM_RIGHTS` 控制信息填进 `msghdr`，`CMSG_DATA` 放 fd 号，`sendmsg` 发出。内核把 fd 号翻译成 `struct file *` 并加引用。

`recv_fd`：`recvmsg` 收消息，从 `CMSG_DATA` 取出**新分配的 fd 号**。这个新 fd 号指向发送方那个 fd 背后的同一内核对象。

对照 CRIU 源码：`include/common/scm-code.c` 的 `send_fds`/`__recv_fds` 是同一套逻辑的完整版（多 fd、分批、带元数据、检查 `MSG_CTRUNC`）。本 demo 只传 1 个 fd、不带数据、不检查 `MSG_CTRUNC`，是为了把核心看清楚。
