# Inheriting FDs on restore

`criu.org` HOWTO「Inheriting FDs on restore」的复现：restore 时用 `--inherit-fd` 把进程的输出文件换成新文件。

- `run.sh`：一键跑完整流程（起进程 → dump → restore 换输出 → 验证）

## 跑法

```sh
cd workload/inherit-fd
sudo bash run.sh          # 需要 root 跑 criu；OLD/NEW 环境变量可覆盖输出路径
```

## 机制

`--inherit-fd 'fd[N]:<相对路径>'` 告诉 criu「镜像里那个 `<路径>` 文件，用 criu 自己的 fd N 来充当」；shell 的 `N>新文件` 把 criu 的 fd N 打开到新文件。结果：恢复后的进程继续写，但写到新文件。

路径参数是**相对进程 root** 的（demo 里进程 cwd 是 `/`，所以写 `tmp/inherit-old` 不带前导斜杠）。

## 验证标准

restore 后：旧文件停在 dump 那一刻（不再增长）、新文件有恢复后写入的内容 = 输出成功切换。

## 关键坑

**sudo 会关闭 0/1/2 以外的所有 fd**。`sudo criu ... 7>new` 里的 `7>` 绑在 sudo 进程上，sudo 一执行 criu 就关掉 fd 7，报 `Can't fstat inherit fd 7: Bad file descriptor`。

解法：把重定向放进 sudo 之后的 shell 内部：

```bash
sudo sh -c "criu restore ... --inherit-fd 'fd[7]:tmp/old' 7>/tmp/new"
```

wiki 原文（2020 年写）的 `sudo criu ... 7> /tmp/new` 在新版 sudo 上已失效。
