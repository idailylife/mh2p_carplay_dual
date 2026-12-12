#!/bin/ksh
set -eu
fail() { echo "RESULT: FAILED: $*"; exit 1; }
PATH=${PATH:-/bin:/usr/bin}:/mnt/app/armle/bin:/mnt/app/armle/usr/bin:/mnt/app/armle/sbin:/mnt/app/armle/usr/sbin
export PATH
keys_match() {
    [ -s "$1" ] && [ -s "$2" ] || return 1
    awk 'NR==FNR {reference=reference $0 "\n"; next}
         {candidate=candidate $0 "\n"}
         END {exit (reference != candidate)}' "$1" "$2"
}
[ "$(uname -s)" = QNX ] || fail "QNX required"
[ "$(id -u)" = 0 ] || fail "root required"
[ "${MODKIT_VERSION:-}" = 2 ] || fail "ModKit v2 required"
[ "${RELEASE_VERSION:-}" = MH2p_AS_AUG35_P2873 ] || fail "wrong firmware"
[ "${MOD:-}" = MH2pDevSSH ] || fail "unexpected module name"
: "${MOD_PATH:?}"
echo "BUILD: p2873-ssh-r04"
for tool in awk mv sync; do
    command -v "$tool" >/dev/null 2>&1 || fail "required utility unavailable: $tool"
done
state=/mnt/app/root/.ssh/mh2p-dev
[ ! -L "$state" ] || fail "unexpected state symlink"
if [ ! -e "$state" ]; then
    echo "RESULT: NOTHING TO UNINSTALL"
    exit 0
fi
[ -f "$state/module-owned" ] || fail "unknown existing state"
keys_match "$MOD_PATH/authorized_keys" "$state/installed-key" || fail "key comparison failed; use the original key package"
if [ -f "$state/enabled" ]; then mv "$state/enabled" "$state/disabled"; fi
if [ -f "$state/authorized_keys" ]; then mv "$state/authorized_keys" "$state/revoked-key"; fi
sync
# Do not terminate an unrelated sshd or an active operator session.
# Reboot ends this module's server; Persist will not start it again.
echo "RESULT: SUCCESS: module key revoked; reboot to end existing sessions"
echo "ModKit framework and stock authorized_keys remain installed/unmodified respectively"
