#!/bin/bash
# 打包 criu 与 ckptd 为 openEuler RPM。
# 用法：bash build.sh [criu|ckptd]
#   不传参 = 两个都打；传 criu / ckptd = 只打对应包。
#
# 前置：rpmbuild 与各自 BuildRequires 已装（见两个 spec 的 BuildRequires）。
# 产物：rpmbuild/RPMS/<arch>/ 与 rpmbuild/SRPMS/
set -euo pipefail
cd "$(dirname "$0")"

REPO_ROOT=$(cd ../.. && pwd)
CRIU_SRC="$REPO_ROOT/criu"
CKPTD_SRC="$REPO_ROOT/ckptd"
TOPDIR=$(pwd)/rpmbuild
BUILD="$TOPDIR/BUILD"
SOURCES="$TOPDIR/SOURCES"
SRPMS="$TOPDIR/SRPMS"
RPMS="$TOPDIR/RPMS"

mkdir -p "$BUILD" "$SOURCES" "$SRPMS" "$RPMS"
rpmdev-wipetree "$TOPDIR" 2>/dev/null || true

build_criu() {
    local version
    version=$(grep -m1 '^Version:' criu/criu.spec | awk '{print $2}')
    local srcname="criu-$version"
    echo "==> 打包 criu $version"

    # 源 tar：排除 .git 与编译产物
    tar czf "$SOURCES/$srcname.tar.gz" \
        -C "$CRIU_SRC" \
        --exclude='.git' \
        --exclude='criu/criu/criu' \
        --exclude='*.o' \
        --exclude='*.d' \
        --transform "s,^,$srcname/," \
        .

    rpmbuild --define "_topdir $TOPDIR" -ba criu/criu.spec
}

build_ckptd() {
    local version
    version=$(grep -m1 '^version' "$CKPTD_SRC/pyproject.toml" | sed 's/.*= *"\(.*\)".*/\1/')
    local srcname="ckptd-$version"
    echo "==> 打包 ckptd $version"

    tar czf "$SOURCES/$srcname.tar.gz" \
        -C "$CKPTD_SRC" \
        --exclude='__pycache__' \
        --exclude='.pytest_cache' \
        --transform "s,^,$srcname/," \
        .

    rpmbuild --define "_topdir $TOPDIR" -ba ckptd/ckptd.spec
}

case "${1:-all}" in
    criu)  build_criu ;;
    ckptd) build_ckptd ;;
    all)
        build_criu
        build_ckptd
        ;;
    *)
        echo "usage: $0 [criu|ckptd|all]" >&2
        exit 1
        ;;
esac

echo "==> 完成。产物："
find "$RPMS" "$SRPMS" -name '*.rpm' -type f 2>/dev/null
