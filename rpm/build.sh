#!/bin/bash
# 打包 criu 与 ckptd 为 openEuler RPM（本地模式）。
# 在 openEuler 环境内直接跑 rpmbuild，供 GitHub Actions 容器或手动在 VM 内使用。
#
# 用法：bash build.sh [criu|ckptd|all]
#   不传参 = 两个都打；传 criu / ckptd = 只打对应包。
#
# 前置：
#   - 在 openEuler 环境内跑（容器或 VM），已装 rpmbuild/rpmdevtools 与各 spec 的 BuildRequires
#   - 源码树里有 criu/.git（git archive 依赖）
# 产物：rpm/rpmbuild/RPMS/<arch>/ 与 rpm/rpmbuild/SRPMS/
set -euo pipefail
cd "$(dirname "$0")"

REPO_ROOT=$(cd .. && pwd)
CRIU_SRC="$REPO_ROOT/criu"
CKPTD_SRC="$REPO_ROOT/ckptd"

TOPDIR=$(pwd)/rpmbuild
mkdir -p "$TOPDIR/BUILD" "$TOPDIR/SOURCES" "$TOPDIR/SRPMS" "$TOPDIR/RPMS"
SOURCES_DIR="$TOPDIR/SOURCES"

pack_sources() {
    local what="$1"
    if [ "$what" = criu ]; then
        local version
        version=$(grep -m1 '^Version:' criu/criu.spec | awk '{print $2}')
        local srcname="criu-$version"
        echo "==> 打 criu 源 tar ($srcname)"
        git -C "$CRIU_SRC" archive --format=tar.gz --prefix="$srcname/" \
            HEAD -o "$SOURCES_DIR/$srcname.tar.gz"
    else
        local version
        version=$(grep -m1 '^version' "$CKPTD_SRC/pyproject.toml" | sed 's/.*= *"\(.*\)".*/\1/')
        local srcname="ckptd-$version"
        echo "==> 打 ckptd 源 tar ($srcname)"
        tar czf "$SOURCES_DIR/$srcname.tar.gz" \
            -C "$CKPTD_SRC" \
            --exclude='__pycache__' \
            --exclude='.pytest_cache' \
            --transform "s,^,$srcname/," \
            .
    fi
}

case "${1:-all}" in
    criu)
        pack_sources criu
        rpmbuild --define "_topdir $TOPDIR" -ba criu/criu.spec
        ;;
    ckptd)
        pack_sources ckptd
        rpmbuild --define "_topdir $TOPDIR" -ba ckptd/ckptd.spec
        ;;
    all)
        pack_sources criu
        rpmbuild --define "_topdir $TOPDIR" -ba criu/criu.spec
        pack_sources ckptd
        rpmbuild --define "_topdir $TOPDIR" -ba ckptd/ckptd.spec
        ;;
    *)
        echo "usage: $0 [criu|ckptd|all]" >&2
        exit 1
        ;;
esac

echo "==> 完成。产物："
find "$TOPDIR" -name '*.rpm' -type f 2>/dev/null
