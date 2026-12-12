#!/usr/bin/env bash
# Deploy Audi A8 (D5) MH2p P2873 Dual-Screen CarPlay (persistent across reboots).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DIR="$ROOT/deploy"
SSH_KEY="${SSH_KEY:-$HOME/.ssh/mh2p-dev-p2873}"
SSH_HOST="${SSH_HOST:-root@172.16.250.248}"
SSH_PORT="${SSH_PORT:-2012}"
STOCK_DIO_SHA="ee612ef89d3fe6f92127aa52cfbdd62edb3dd4b0079390a8782b2b6798f2ab23"

echo "=== 1. Rebuild & verify all artifacts ==="
python3 "$ROOT/src/airplay-hook/test_observer.py"
PYTHONPATH="$ROOT/data/tools/python" python3 "$ROOT/src/airplay-hook/build.py"
PYTHONPATH="$ROOT/data/tools/python" python3 "$ROOT/src/airplay-hook/verify_elf.py" \
    "$ROOT/src/airplay-hook/build/libp2873_observer.so"
python3 "$ROOT/src/cluster-player/build.py"
python3 "$ROOT/src/java-patch/test_patch.py"

echo "=== 2. Upload artifacts to vehicle /dev/shmem ==="
scp -i "$SSH_KEY" -P "$SSH_PORT" \
    "$ROOT/src/java-patch/build/P2873DualCluster.jar" \
    "$ROOT/src/airplay-hook/build/libp2873_observer.so" \
    "$ROOT/src/cluster-player/build/p2873_cluster_player" \
    "$DIR/persist-install.sh" \
    "$DIR/dio_manager.wrapper" \
    "$SSH_HOST:/dev/shmem/"

echo "=== 3. Install to /mnt/app and /mnt/ota/modkit/Mods/00P2873DualCluster ==="
ssh -i "$SSH_KEY" -p "$SSH_PORT" "$SSH_HOST" '
set -e
slay -s TERM p2873_cluster_player 2>/dev/null || true
sleep 1
mount -uw /mnt/app
mount -uw /mnt/ota 2>/dev/null || true

if [ ! -f /mnt/app/eso/bin/apps/dio_manager.real ]; then
    mv /mnt/app/eso/bin/apps/dio_manager /mnt/app/eso/bin/apps/dio_manager.real
fi
cp /dev/shmem/P2873DualCluster.jar /mnt/app/eso/hmi/lsd/jars/P2873DualCluster.jar
chmod 644 /mnt/app/eso/hmi/lsd/jars/P2873DualCluster.jar

cp /dev/shmem/libp2873_observer.so /mnt/app/eso/bin/apps/p2873_observer.so
chmod 755 /mnt/app/eso/bin/apps/p2873_observer.so

cp /dev/shmem/p2873_cluster_player /mnt/app/eso/bin/apps/p2873_cluster_player
chmod 755 /mnt/app/eso/bin/apps/p2873_cluster_player

cp /dev/shmem/dio_manager.wrapper /mnt/app/eso/bin/apps/dio_manager
chmod 755 /mnt/app/eso/bin/apps/dio_manager

mkdir -p /mnt/ota/modkit/Mods/00P2873DualCluster/Persist
cp /dev/shmem/persist-install.sh /mnt/ota/modkit/Mods/00P2873DualCluster/Persist/install.sh
chmod 755 /mnt/ota/modkit/Mods/00P2873DualCluster/Persist/install.sh

rm -f /dev/shmem/P2873DualCluster.jar /dev/shmem/libp2873_observer.so \
      /dev/shmem/p2873_cluster_player /dev/shmem/persist-install.sh \
      /dev/shmem/dio_manager.wrapper
sync
mount -ur /mnt/app 2>/dev/null || true
ls -la /mnt/app/eso/hmi/lsd/jars/P2873DualCluster.jar \
       /mnt/app/eso/bin/apps/p2873_* \
       /mnt/app/eso/bin/apps/dio_manager* \
       /mnt/ota/modkit/Mods/00P2873DualCluster/Persist/install.sh
'

echo "=== 4. Verify stock dio_manager.real SHA-256 ==="
ACTUAL_SHA="$(ssh -i "$SSH_KEY" -p "$SSH_PORT" "$SSH_HOST" 'cat /mnt/app/eso/bin/apps/dio_manager.real' | sha256sum | awk '{print $1}')"
if [ "$ACTUAL_SHA" != "$STOCK_DIO_SHA" ]; then
    echo "ERROR: dio_manager.real SHA-256 mismatch: $ACTUAL_SHA" >&2
    exit 1
fi
echo "OK: dio_manager.real SHA-256 verified ($ACTUAL_SHA)"
echo "Deploy complete. Reboot MMI (echo gem-reset > /dev/ooc/system) to verify cold-boot auto-start."
