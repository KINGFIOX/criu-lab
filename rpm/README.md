# RPM 打包（criu + ckptd）

把 criu 4.2.1 和 ckptd 检查点框架打成 openEuler RPM。构建在 openEuler 环境内进行（GitHub Actions 的 `container: openeuler/openeuler` 或手动在 openEuler VM 内跑）。

```
rpm/
├── build.sh          # 一键打包（本地模式，在 openEuler 环境内跑 rpmbuild）
├── criu/criu.spec    # criu 4.2.1（改造自 openEuler 官方 3.19 spec）
└── ckptd/ckptd.spec  # ckptd 框架（纯 Python，noarch）
```

## 用法

```sh
cd rpm
bash build.sh              # 两个都打
bash build.sh criu         # 只打 criu
bash build.sh ckptd        # 只打 ckptd
```

产物在 `rpm/rpmbuild/`：
- `RPMS/x86_64/`：criu 主包 + crit + python3-criu + criu-devel + criu-help + criu-ns + debuginfo/debugsource
- `RPMS/noarch/`：ckptd
- `SRPMS/`：两个 src.rpm

## CI 打包

GitHub Actions 自动在 openEuler 容器里打包，见 `.github/workflows/build-rpm.yml`。

## 前置

- 在 openEuler 环境内跑（容器或 VM），已装 `rpmbuild`/`rpmdevtools` 与各 spec 的 BuildRequires
- 源码树有 `criu/.git`（`git archive` 依赖，Actions checkout 的 submodule 自带）
- 用**普通用户**跑 rpmbuild（openEuler 的 rpmbuild 拒绝 root）

## 源包怎么来的

- **criu**：`git archive` 只导出 git 跟踪的文件，天然排除编译产物和 arch 相关的编译期 symlink（`include/common/asm`、`compel/include/asm`）——这是关键：直接 `tar czf` 会把本机 aarch64 的 symlink 带进去，目标机 x86_64 编译时撞 "File exists"
- **ckptd**：`tar czf` 打包 `ckptd/`（排除 `__pycache__`）

## 两个踩过的坑

1. **root 构建被拒**：openEuler 的 rpmbuild 报 "You should not be building RPMS as superuser"，必须用普通用户跑
2. **arch symlink 污染源包**：本机 criu 树是编译过的 aarch64 工作树，`tar czf` 会把 `include/common/asm`、`compel/include/asm` 等指向 aarch64 的 symlink 打进去 → 目标机 x86_64 编译时 `ln -s` 撞 "File exists"。解法是改用 `git archive`（只导出 git 跟踪的文件）
