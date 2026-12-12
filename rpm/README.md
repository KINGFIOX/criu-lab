# RPM 打包（criu + ckptd）

把 criu 4.2.1 和 ckptd 检查点框架打成 openEuler RPM。

```
rpm/
├── build.sh          # 一键打包（criu / ckptd / 全部）
├── criu/criu.spec    # criu 4.2.1（改造自 openEuler 官方 3.19 spec）
└── ckptd/ckptd.spec  # ckptd 框架（纯 Python，noarch）
```

## 用法

```sh
cd rpm
bash build.sh            # 两个都打
bash build.sh criu       # 只打 criu
bash build.sh ckptd      # 只打 ckptd
```

产物在 `rpm/rpmbuild/RPMS/<arch>/` 与 `rpm/rpmbuild/SRPMS/`。

## 前置

- `rpmbuild`、`rpmdevtools`
- 两个 spec 各自的 `BuildRequires`（criu 需要 protobuf-c/libnl3/libcap-ng 等编译依赖；ckptd 只需 python3-devel/setuptools/pip/wheel）

## 源包

- criu：从仓库 `criu/` 子模块打 tar（排除 .git 与编译产物）
- ckptd：从 `ckptd/` 打 tar（`pyproject.toml` 定义包结构与入口 `ckptd` 命令）
