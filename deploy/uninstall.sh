#!/usr/bin/env bash
# One-click lossless uninstall of P2873 Dual-Screen CarPlay back to 100% stock.
set -euo pipefail

SSH_KEY="${SSH_KEY:-$HOME/.ssh/mh2p-dev-p2873}"
SSH_HOST="${SSH_HOST:-root@172.16.250.248}"
SSH_PORT="${SSH_PORT:-2012}"
STOCK_DIO_SHA="ee612ef89d3fe6f92127aa52cfbdd62edb3dd4b0079390a8782b2b6798f2ab23"

ssh -i "$SSH_KEY" -p "$SSH_PORT" "$SSH_HOST" '
set -e
slay -s TERM p2873_cluster_player 2>/dev/null || true
sleep 1
mount -uw /mnt/app
mount -uw /mnt/ota 2>/dev/null || true

if [ -f /mnt/app/eso/bin/apps/dio_manager.real ]; then
    mv -f /mnt/app/eso/bin/apps/dio_manager.real /mnt/app/eso/bin/apps/dio_manager
fi
rm -f /mnt/app/eso/hmi/lsd/jars/P2873DualCluster.jar \
      /mnt/app/eso/bin/apps/p2873_observer.so \
      /mnt/app/eso/bin/apps/p2873_cluster_player \
      /tmp/p2873-cap-apply \
      /tmp/p2873_cluster_active \
      /dev/shmem/cluster_h264_shm \
      /dev/shmem/p2873-*.log
rm -rf /mnt/ota/modkit/Mods/00P2873DualCluster
sync
mount -ur /mnt/app 2>/dev/null || true
ls -la /mnt/app/eso/bin/apps/dio_manager*
'

ACTUAL_SHA="$(ssh -i "$SSH_KEY" -p "$SSH_PORT" "$SSH_HOST" 'cat /mnt/app/eso/bin/apps/dio_manager' | sha256sum | awk '{print $1}')"
if [ "$ACTUAL_SHA" != "$STOCK_DIO_SHA" ]; then
    echo "ERROR: restored dio_manager SHA-256 mismatch: $ACTUAL_SHA" >&2
    exit 1
fi
echo "OK: 100% stock restored (dio_manager SHA-256=$ACTUAL_SHA). Reboot MMI to unload JAR from J9."
