#!/bin/ksh
# Invoked by the existing ModKit failsafe hook before this boot's Persist.
# Reads vehicle state; writes only to the invoking removable medium.
PATH=${PATH:-/proc/boot:/bin:/usr/bin:/usr/sbin:/sbin}:/mnt/app/armle/bin:/mnt/app/armle/usr/bin:/mnt/app/armle/usr/sbin
export PATH
media=${0%/*}
case "$media" in
    /fs/usb0_0|/fs/sda0|/fs/sdb0) ;;
    *) echo 'DIAGNOSTIC: unexpected media path'; exit 1 ;;
esac
for tool in mkdir cp; do
    command -v "$tool" >/dev/null 2>&1 || { echo "DIAGNOSTIC: missing $tool"; exit 1; }
done
base="$media/SSH-Diagnostics"
mkdir -p "$base" || exit 1
out=
for slot in 01 02 03 04 05 06 07 08 09; do
    if [ ! -e "$base/$slot" ]; then
        mkdir "$base/$slot" || exit 1
        out="$base/$slot"
        break
    fi
done
[ -n "$out" ] || { echo 'DIAGNOSTIC: all snapshot slots used'; exit 1; }
echo 'DIAGNOSTIC: collecting previous boot logs and current pre-Persist state'
(
    echo 'BUILD: p2873-ssh-diagnostic-r01'
    echo 'TIMING: before current boot Persist; copied logs describe the previous boot'
    echo '=== SYSTEM ==='
    uname -a
    id
    printf 'PATH=%s\n' "$PATH"
    echo '=== TOOLS ==='
    for tool in awk cp chmod mkdir mv sync sleep ifconfig netstat pidin; do
        command -v "$tool" || echo "missing: $tool"
    done
    echo '=== STATE METADATA (no key contents) ==='
    state=/mnt/app/root/.ssh/mh2p-dev
    ls -ld /mnt/app/root/.ssh "$state"
    for name in module-owned installed-key authorized_keys authorized_keys.new enabled disabled; do
        ls -l "$state/$name"
    done
    if [ -f "$state/enabled" ]; then
        IFS= read -r version < "$state/enabled"
        printf 'enabled version: %s\n' "$version"
    fi
    if [ -s "$state/installed-key" ] && [ -s "$state/authorized_keys" ]; then
        if awk 'NR==FNR {a=a $0 "\n";next} {b=b $0 "\n"} END {exit(a!=b)}' "$state/installed-key" "$state/authorized_keys"; then
            echo 'key comparison: MATCH'
        else
            echo 'key comparison: FAILED'
        fi
    fi
    echo '=== NETWORK ==='
    ifconfig -a
    netstat -an
    echo '=== PROCESSES ==='
    pidin ar
    echo '=== FRAMEWORK FILES ==='
    ls -l /mnt/app/eso/bin/servicemgrmibhigh /mnt/app/eso/bin/servicemgrmibhigh0 /mnt/ota/modkit/modkit_persist.sh
    echo '=== MODULE FILES ==='
    ls -l /mnt/ota/modkit/Mods/MH2pDevSSH/Persist
    echo '=== CONFIG TEST (does not launch sshd) ==='
    /usr/sbin/sshd -t -f /mnt/ota/modkit/Mods/MH2pDevSSH/Persist/sshd_config
    printf 'sshd config test exit: %s\n' "$?"
) > "$out/state.txt" 2>&1
copy_failed=0
for file in /mnt/ota/modkit/Logs/MH2pDevSSH-Persist.log /mnt/ota/modkit/Logs/_ModKit_Persist.log /mnt/ota/modkit/Mods/MH2pDevSSH/Persist/install.sh /mnt/ota/modkit/Mods/MH2pDevSSH/Persist/sshd_config; do
    if [ -f "$file" ]; then
        cp "$file" "$out/${file##*/}" || copy_failed=1
    else
        printf 'missing: %s\n' "$file" >> "$out/state.txt"
    fi
done
printf 'BUILD=p2873-ssh-diagnostic-r01\ncopy_failed=%s\n' "$copy_failed" > "$out/complete.txt"
if command -v sync >/dev/null 2>&1; then sync; fi
echo "DIAGNOSTIC: saved $out (copy_failed=$copy_failed)"
exit "$copy_failed"
