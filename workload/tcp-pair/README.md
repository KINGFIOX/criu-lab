# tcp-pair

`criu.org` HOWTO「Simple TCP pair」的复现：dump / restore 一条活跃的 ESTABLISHED TCP
连接，验证连接是**原样复活**而非重连。

- `tcp-howto.c`：echo server + client（`./tcp-howto <port>` 起 server，`./tcp-howto <host> <port>` 起 client）
- `run.sh`：一键跑完整流程

## 跑法

```sh
cd workload/tcp-pair
make
sudo ./run.sh          # 需要 root 跑 criu；端口/日志目录可用 PORT= LOG= 覆盖
```

## 判定标准

server 日志里 `New connection` 出现次数：

- **= 1** → 连接原样复活（TCP repair 把 seq/ack + 收发缓冲区原样恢复）
- **\> 1** → 发生了重连（`accept()` 再次返回）

## 关键坑

新版 criu（4.x）dump 已建立连接**必须显式加 `--tcp-established`**，否则报：

```
Error (criu/sk-inet.c:200): inet: Connected TCP socket, consider using --tcp-established option.
```

wiki 原文是给老版本写的（当时默认支持），没有这个参数。这也是「文档滞后于新版行为」的一个实例。
