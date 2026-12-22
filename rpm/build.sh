#!/bin/bash
# Build openEuler RPMs as a non-root user. See README.md for prerequisites.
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
        echo "==> Archiving CRIU sources ($srcname)"
        git -C "$CRIU_SRC" archive --format=tar.gz --prefix="$srcname/" \
            HEAD -o "$SOURCES_DIR/$srcname.tar.gz"
    else
        local version
        version=$(grep -m1 '^version' "$CKPTD_SRC/pyproject.toml" | sed 's/.*= *"\(.*\)".*/\1/')
        local srcname="ckptd-$version"
        echo "==> Archiving ckptd sources ($srcname)"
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

echo "==> Built packages:"
find "$TOPDIR" -name '*.rpm' -type f 2>/dev/null
