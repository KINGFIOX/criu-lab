#!/bin/sh
set -eu

KATA=${KATA:-/opt/kata}
VERSION=${VERSION:-6.18.62}
WORK=${WORK:-$PWD/kata-kernel}
JOBS=${JOBS:-$(nproc)}
ASSETS=$KATA/share/kata-containers
SHIPPED_CONFIG=${SHIPPED_CONFIG:-$ASSETS/config-$VERSION-211}
OVERRIDE=/etc/kata-containers/runtime-rs/configuration.toml
TEMPLATE=$KATA/share/defaults/kata-containers/runtime-rs/configuration-qemu-runtime-rs.toml
[ ! -f "$OVERRIDE" ] || TEMPLATE=$OVERRIDE
[ -r "$SHIPPED_CONFIG" ] && [ -r "$TEMPLATE" ] || {
    printf 'Missing kernel config or runtime template: %s, %s\n' "$SHIPPED_CONFIG" "$TEMPLATE" >&2
    exit 1
}

mkdir -p "$WORK"
cd "$WORK"
archive=linux-$VERSION.tar.xz
if [ ! -d "linux-$VERSION" ]; then
    if [ ! -f "$archive" ]; then
        curl -fSL --retry 3 --connect-timeout 15 -C - -o "$archive.part" \
            "https://cdn.kernel.org/pub/linux/kernel/v${VERSION%%.*}.x/$archive"
        mv "$archive.part" "$archive"
    fi
    tar -xf "$archive"
fi
cd "linux-$VERSION"
cp "$SHIPPED_CONFIG" .config
required='CHECKPOINT_RESTORE MEM_SOFT_DIRTY PROC_CHILDREN KCMP CROSS_MEMORY_ATTACH
USERFAULTFD TRANSPARENT_HUGEPAGE UNIX_DIAG INET_DIAG INET_TCP_DIAG INET_UDP_DIAG NETLINK_DIAG'
scripts/config --set-str LOCALVERSION '-criu-cma' -d LOCALVERSION_AUTO
for option in $required; do
    scripts/config -e "$option"
done
make -s olddefconfig
for option in $required; do
    grep -qx "CONFIG_$option=y" .config || {
        printf 'Required kernel feature missing: CONFIG_%s\n' "$option" >&2
        exit 1
    }
done
make -s -j"$JOBS" vmlinux
release=$(make -s kernelrelease)
kernel=$ASSETS/vmlinux-$release
printf 'Installing %s\n' "$kernel"
config=$(mktemp)
trap 'rm -f "$config"' EXIT
awk -v kernel="$kernel" '
    /^[[:space:]]*kernel[[:space:]]*=/ { $0 = "kernel = \"" kernel "\""; count++ }
    { print }
    END { if (count != 1) exit 1 }
' "$TEMPLATE" > "$config"
sudo install -m 0644 vmlinux "$kernel.new"
sudo mv -f "$kernel.new" "$kernel"
sudo install -m 0644 .config "$ASSETS/config-$release"
sudo mkdir -p "$(dirname "$OVERRIDE")"
sudo install -m 0644 "$config" "$OVERRIDE.new"
sudo mv -f "$OVERRIDE.new" "$OVERRIDE"
grep -Fx "kernel = \"$kernel\"" "$OVERRIDE"
