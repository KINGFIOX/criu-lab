#!/bin/sh
# Rebuild the Kata guest kernel with the options CRIU needs, starting from the
# config Kata ships with, and point the runtime-rs QEMU config at it.
set -eu
KATA=${KATA:-/opt/kata}
VERSION=${VERSION:-6.18.62}
WORK=${WORK:-$PWD/kata-kernel}
SHIPPED_CONFIG=$KATA/share/kata-containers/config-$VERSION-211
KERNEL=$KATA/share/kata-containers/vmlinux-$VERSION-criu
OVERRIDE=/etc/kata-containers/runtime-rs/configuration.toml

mkdir -p "$WORK"
cd "$WORK"
[ -f "linux-$VERSION.tar.xz" ] || curl -fL -o "linux-$VERSION.tar.xz" \
  "https://cdn.kernel.org/pub/linux/kernel/v${VERSION%%.*}.x/linux-$VERSION.tar.xz"
[ -d "linux-$VERSION" ] || tar -xf "linux-$VERSION.tar.xz"
cd "linux-$VERSION"
cp "$SHIPPED_CONFIG" .config
scripts/config \
  -e CHECKPOINT_RESTORE -e MEM_SOFT_DIRTY -e PROC_CHILDREN -e KCMP \
  -e USERFAULTFD -e TRANSPARENT_HUGEPAGE \
  -e UNIX_DIAG -e INET_DIAG -e INET_TCP_DIAG -e INET_UDP_DIAG -e NETLINK_DIAG
make olddefconfig
make -j"$(nproc)" vmlinux

sudo install -m 0644 vmlinux "$KERNEL"
sudo install -m 0644 .config "$KATA/share/kata-containers/config-$VERSION-criu"
sudo mkdir -p "$(dirname "$OVERRIDE")"
sed "s#^kernel = .*#kernel = \"$KERNEL\"#" \
  "$KATA/share/defaults/kata-containers/runtime-rs/configuration-qemu-runtime-rs.toml" |
  sudo tee "$OVERRIDE" >/dev/null
grep '^kernel = ' "$OVERRIDE"
