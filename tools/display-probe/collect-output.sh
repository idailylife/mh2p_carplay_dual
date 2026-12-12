#!/bin/sh
# Run as the remote SSH command, with the ARM probe on stdin.
PATH=/proc/boot:/bin:/usr/bin:/mnt/app/armle/bin:/mnt/app/armle/usr/bin
export PATH
umask 077

screen=/dev/screen
mode=${mode:-main}
case "$mode" in
    main) display=1; option=--main-display ;;
    registration) display=2; option=--register-62 ;;
    composition)
        display=2
        option=--pattern-62
        duration=5
        if [ "${film:-0}" = 1 ]; then
            option=--film-62
            duration=30
        fi
        ;;
    *) exit 2 ;;
esac
name=${probe_name:-pdiag$$}
case "$name" in ''|*[!a-zA-Z0-9]*) exit 2 ;; pdiag*) ;; *) exit 2 ;; esac
file=/dev/shmem/$name
if [ "$mode" = composition ]; then
    [ -x "$file" ] && [ -t 1 ] || exit 1
else
    set -C
    : > "$file" || exit 1
    set +C
fi
trap 'rm -f "$file"' EXIT
trap 'exit 1' HUP INT TERM
if [ "$mode" != composition ]; then
    cat > "$file" && chmod 700 "$file" || exit 1
fi

display_snapshot() {
    printf '\n=== DISPLAY %s ===\n' "$1"
    cat "$screen/0/dpy-$display"
    printf '[display_exit=%s]\n' "$?"
}

window_snapshot() {
    printf '\n=== WINDOW %s %s ===\n' "$1" "$2"
    node=$2
    if [ -d "$node" ]; then
        node=$node/${node##*/}
    fi
    cat "$node"
    printf '[window_exit=%s]\n' "$?"
}

instrument_image() {
    [ "${capture_images:-0}" = 1 ] || return 0
    image=/dev/shmem/$name-$1.png
    /eso/bin/apps/dmdt ts 4 "$image"
    printf '[screenshot_%s_exit=%s]\n' "$1" "$?"
}

screen_instance() {
    entry=$(ls -ld "$screen/$1") || return 1
    instance=${entry##* -> }
    case "$instance" in
        ''|*[!0-9]*) return 1 ;;
    esac
    printf '%s\n' "$instance"
}

if [ "$mode" != main ]; then
    seen=0
    for window in "$screen"/[0-9]*/win-*; do
        [ -e "$window" ] || continue
        node=$window
        [ ! -d "$node" ] || node=$node/${node##*/}
        metadata=$(cat "$node") || exit 3
        printf '%s\n' "$metadata" | grep -q '^id string =' || exit 3
        if printf '%s\n' "$metadata" | grep -q '^id string =[[:space:]]*62[[:space:]]*$'; then
            printf 'Displayable 62 already has a window: %s\n' "$window"
            exit 3
        fi
        seen=$((seen + 1))
    done
    [ "$seen" -gt 0 ] || exit 3
    printf 'Preflight: no ID 62 among %s readable windows\n' "$seen"
fi

if [ "$mode" = composition ]; then
    IPL_CONFIG_DIR=/etc/eso/production
    LD_LIBRARY_PATH=/lib:/eso/lib:/mnt/app/usr/lib:/mnt/app/armle/lib:/mnt/app/armle/lib/dll:/mnt/app/armle/usr/lib
    export IPL_CONFIG_DIR LD_LIBRARY_PATH
    printf '\n=== ORIGINAL COMBINATION ===\n'
    /eso/bin/apps/dmdt gs || exit 1
    instrument_image before
fi

display_snapshot before
if instance=$(screen_instance displaymanager); then
    for window in "$screen/$instance"/win-*; do
        [ -e "$window" ] && window_snapshot stock "$window"
    done
fi

if [ "$mode" = composition ] && [ "${replace_map:-0}" = 1 ]; then
    "$file" 1920 600 "$option" &
else
    "$file" 320 128 "$option" &
fi
probe=$!
if [ "$mode" = composition ]; then
    sleep 1
    if ! kill -0 "$probe" || ! screen_instance "$name"; then
        wait "$probe"
        exit 1
    fi
    # This mode is for the verified stock map composition on display 4.
    # Start restoration before requesting the extra layer.
    (
        trap '' HUP INT TERM
        sleep "$duration"
        /eso/bin/apps/dmdt sd 4 41 33
        printf '[restore_exit=%s]\n' "$?"
    ) &
    restore=$!
    if [ "${replace_map:-0}" = 1 ]; then
        printf '\n=== REQUEST 4 41 62 ===\n'
        /eso/bin/apps/dmdt sd 4 41 62
    else
        printf '\n=== REQUEST 4 41 33 62 ===\n'
        /eso/bin/apps/dmdt sd 4 41 33 62
    fi
    printf '[request_exit=%s]\n' "$?"
    /eso/bin/apps/dmdt gs
    instrument_image during
fi
for sample in early late; do
    sleep 2
    display_snapshot "$sample"
    if instance=$(screen_instance "$name"); then
        for window in "$screen/$instance"/win-*; do
            [ -e "$window" ] && window_snapshot "$sample" "$window"
        done
    else
        printf '[probe_screen_instance_unavailable]\n'
    fi
done
wait "$probe"
result=$?
if [ "$mode" = composition ]; then
    wait "$restore"
    printf '\n=== RESTORED COMBINATION ===\n'
    /eso/bin/apps/dmdt gs
    instrument_image after
fi
display_snapshot after
if [ "$mode" != main ]; then
    if instance=$(screen_instance "$name" 2>/dev/null); then
        printf 'Probe Screen instance remains after exit: %s\n' "$instance"
        result=1
    else
        printf 'Probe Screen instance absent after exit\n'
    fi
fi
printf '\nprobe_exit=%s\n' "$result"
exit "$result"
