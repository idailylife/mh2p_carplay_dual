#!/bin/ksh
# Boot persistence hook for Audi A8 (D5) MH2p P2873 Dual-Screen CarPlay.
# Installed at: /mnt/ota/modkit/Mods/00P2873DualCluster/Persist/install.sh
# Named 00P2873DualCluster so ModKit runs it BEFORE MH2pDevSSH (which waits up to
# 180s for en0 when driving without Ethernet).

if [ "${RELEASE_VERSION:-MH2p_AS_AUG35_P2873}" != "MH2p_AS_AUG35_P2873" ]; then
    echo "P2873DualCluster: unexpected firmware ${RELEASE_VERSION:-unknown}, skipping"
    exit 0
fi

if [ -f /tmp/p2873-disable ]; then
    echo "P2873DualCluster: disabled via /tmp/p2873-disable"
    exit 0
fi

PLAYER=/mnt/app/eso/bin/apps/p2873_cluster_player
if [ ! -x "$PLAYER" ]; then
    echo "P2873DualCluster: missing player binary $PLAYER"
    exit 1
fi

touch /tmp/p2873-cap-apply 2>/dev/null

if pidin ar 2>/dev/null | grep "p2873_cluster_player" | grep -v grep >/dev/null 2>&1; then
    echo "P2873DualCluster: player already running"
    exit 0
fi

(
    trap "" HUP
    IPL_CONFIG_DIR=/etc/eso/production
    LD_LIBRARY_PATH=/lib:/eso/lib:/mnt/app/usr/lib:/mnt/app/armle/lib:/mnt/app/armle/lib/dll:/mnt/app/armle/usr/lib
    export IPL_CONFIG_DIR LD_LIBRARY_PATH
    "$PLAYER" --shm --daemon --width 1920 --height 720 --mode native \
        </dev/null >/dev/shmem/p2873-cluster-player.log 2>&1 &
)

echo "P2873DualCluster: player daemon launched (1920x720 native)"
exit 0
