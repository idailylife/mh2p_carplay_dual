#!/bin/ksh
# Read-only discovery. Run through SSH stdin; redirect output on the computer.
# Lists Screen directory entries only; never opens request/pixel/debug nodes.
# No tracing activation, signal, mount, pc adaptation or vehicle file writes.
PATH=/proc/boot:/bin:/usr/bin:/usr/sbin:/sbin:/mnt/app/armle/bin:/mnt/app/armle/usr/bin:/mnt/app/armle/usr/sbin
export PATH

stage=${1:-UNLABELLED}
case "$stage" in
    A0|A1|A2|A3|A4|A5|A6|A7|A8|UNLABELLED) ;;
    *) echo 'Use a stage label A0 through A8.' >&2; exit 2 ;;
esac

show() {
    printf '\n=== %s ===\n' "$1"
    shift
    "$@"
    command_status=$?
    printf '[command_exit=%s]\n' "$command_status"
    if [ "$command_status" -ne 0 ]; then
        failures=$((failures + 1))
    fi
}

failures=0
printf 'P2873_DISPLAY_DISCOVERY_V2 stage=%s\n' "$stage"
show TIME_BEGIN date
show SYSTEM uname -a
show VERSION cat /mnt/app/version_info.txt /mnt/app/img_ver.txt
show PROCESSES pidin ar
show SCREEN_ROOT ls -la /dev/screen
show SCREEN_GLOBAL_ENTRIES ls -la /dev/screen/0
show SCREEN_HMI_ENTRIES ls -la /dev/screen/j9/
show SCREEN_NAV_ENTRIES ls -la /dev/screen/navigation/
show SCREEN_DM_ENTRIES ls -la /dev/screen/displaymanager/
show LOADER_FILES ls -l /proc/boot/libc.so.3 /usr/lib/ldqnx.so.2
show SLOG sloginfo
show TIME_END date
printf '\nP2873_DISPLAY_DISCOVERY_END stage=%s failed_commands=%s\n' "$stage" "$failures"
if [ "$failures" -ne 0 ]; then
    exit 1
fi
