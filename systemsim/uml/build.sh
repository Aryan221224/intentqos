#!/bin/sh
# build.sh KERNEL.tar.xz: build the test kernel (user-mode Linux) next to this script. Takes about ten minutes on two CPUs.
# Get the source yourself, e.g. https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.18.71.tar.xz (the OpenWrt 25.12 and
# newer routers run 6.12 to 6.18). Needs gcc, make, flex, bison, bc, libelf-dev.
set -e
D=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$D/src" && tar xJf "$1" -C "$D/src" --strip-components=1
cd "$D/src"
make ARCH=um defconfig > /dev/null
./scripts/kconfig/merge_config.sh -m .config "$D/kernel.config" > /dev/null
make ARCH=um olddefconfig > /dev/null
make ARCH=um -j"$(nproc)" linux 2>&1 | tail -3
ls -la "$D/src/linux"
