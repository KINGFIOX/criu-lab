# Live migration（冷迁移）

`criu.org` HOWTO「Live migration」的复现：跨机 dump/restore 一个多进程负载，验证状态完整迁移。

- `live-migrate.sh`：一键跑完整四步（起负载 → dump --leave-stopped → rsync → restore + 验证）

## 前提

- oe-a / oe-b 已按 `vm/provision.sh` 配好 SSH 互信（在仓库 `vm/` 目录）
- 两端 `/opt/criu-lab/workload/mpc` 二进制一致（`workload/mpc/` 编译后 rsync 到两台机）
- 两端 criu 版本一致（openEuler 上是自编译的 4.2.1）

## 跑法

```sh
cd workload/live-migration
bash live-migrate.sh
```

可用环境变量覆盖默认值：`SRC`/`DST`/`CRIU`/`MPC`/`WORKERS`/`IMGDIR`/`STATUS`。

## 验证标准

restore 后三个硬证据：

1. **pid 不变**：目标端 `pgrep -x mpc` 的 pid 等于源端 dump 时的 pid
2. **verdict PASS**：mpc 自校验通过（私有页内容 + 共享计数一致）
3. **generation 单调不减**：恢复后 generation ≥ dump 时的值（从断点续跑，不回退不重来）

## 关键点

- `--leave-stopped`：dump 后冻结不杀，源端进程等目标端确认活了再杀
- 镜像靠 rsync 搬运（32 个 `*.img` 文件，多进程树按资源分门别类）
