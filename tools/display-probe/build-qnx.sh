#!/bin/sh
set -eu
export LC_ALL=C

source_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if ! command -v qcc >/dev/null 2>&1; then
    printf '%s\n' 'qcc is missing. Install QNX SDP 6.6 and source qnx660-env.sh.' >&2
    exit 1
fi
: "${QNX_HOST:?Source the QNX SDP environment first}"
: "${QNX_TARGET:?Source the QNX SDP environment first}"
if [ ! -r "$QNX_TARGET/usr/include/screen/screen.h" ]; then
    printf '%s\n' 'Screen headers are missing from QNX_TARGET. Install the matching QNX graphics development package.' >&2
    exit 1
fi

output=${1:-./display-probe}
work_dir=$(mktemp -d "${TMPDIR:-/tmp}/p2873-sdk.XXXXXX")
trap 'rm -rf -- "$work_dir"' EXIT
tmp_binary="$work_dir/display-probe"
qcc -Vgcc_ntoarmv7le -std=gnu99 -O2 -Wc,-Wall,-Wextra,-Werror \
    "$source_dir/probe.c" -lscreen -o "$tmp_binary"

readelf -h -l -d "$tmp_binary" > "$work_dir/elf.txt"
for pattern in 'Class:.*ELF32' 'Data:.*little endian' 'Machine:.*ARM' \
    'Requesting program interpreter: /usr/lib/ldqnx.so.2]' \
    'Shared library: \[libscreen.so.1\]' 'Shared library: \[libc.so.3\]'
do
    if ! grep -q "$pattern" "$work_dir/elf.txt"; then
        printf 'Unexpected ELF metadata, expected %s\n' "$pattern" >&2
        cat "$work_dir/elf.txt" >&2
        exit 1
    fi
done
mv -- "$tmp_binary" "$output"
sha256sum -- "$output"
