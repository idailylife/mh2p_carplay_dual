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
state=/mnt/app/root/.ssh/mh2p-dev
[ -f "$state/enabled" ] || { echo "RESULT: DISABLED"; exit 0; }
[ "$(uname -s)" = QNX ] || fail "QNX required"
[ "$(id -u)" = 0 ] || fail "root required"
[ "${MODKIT_VERSION:-}" = 2 ] || fail "ModKit v2 required"
[ "${RELEASE_VERSION:-}" = MH2p_AS_AUG35_P2873 ] || fail "wrong firmware"
[ "${MOD:-}" = MH2pDevSSH ] || fail "unexpected module name"
: "${MOD_PATH:?}"
echo "BUILD: p2873-ssh-r04"
for tool in awk ifconfig netstat sleep; do
    command -v "$tool" >/dev/null 2>&1 || fail "required utility unavailable: $tool"
done
[ ! -L "$state" ] && [ -f "$state/module-owned" ] || fail "unknown state"
IFS= read -r installed_version < "$state/enabled" || fail "cannot read enable marker"
[ "$installed_version" = MH2p_AS_AUG35_P2873 ] || fail "invalid enable marker"
keys_match "$state/installed-key" "$state/authorized_keys" || fail "runtime key comparison failed"
config="$MOD_PATH/sshd_config"
[ -x /usr/sbin/sshd ] || fail "stock sshd missing"
[ -x /mnt/app/armle/usr/libexec/sftp-server ] || fail "stock sftp-server missing"
/usr/sbin/sshd -t -f "$config" || fail "sshd config invalid"
# USB initialization and insertion of the adapter can follow ModKit startup.
# Wait up to 180 seconds without changing the interface or widening the bind.
attempt=0
while :; do
    [ -f "$state/enabled" ] || fail "module disabled while waiting for network"
    if interface_state=$(ifconfig en0 2>&1) &&
       printf '%s\n' "$interface_state" | awk '$1 == "inet" && $2 == "172.16.250.248" {ok=1} END {exit !ok}'; then
        break
    fi
    [ "$attempt" -lt 90 ] || fail "en0 not using expected static address after 180 seconds: $interface_state"
    if [ "$attempt" -eq 0 ]; then
        echo "STATUS: WAITING: en0 address 172.16.250.248; timeout 180 seconds"
        printf '%s\n' "$interface_state"
    fi
    sleep 2 || fail "network wait failed"
    attempt=$((attempt + 1))
done
echo "STATUS: NETWORK READY: en0 at 172.16.250.248"
keys_match "$state/installed-key" "$state/authorized_keys" || fail "runtime key changed while waiting"
# Recheck the port after waiting; never kill or duplicate another listener.
listeners=$(netstat -an 2>&1) || fail "cannot inspect listeners: $listeners"
if printf '%s\n' "$listeners" | awk '/LISTEN/ && /[.:]2012[ \t]/ {found=1} END {exit !found}'; then
    echo "RESULT: PORT ALREADY IN USE: do not launch a second server"
    exit 0
fi
/usr/sbin/sshd -f "$config" || fail "sshd startup failed"
sleep 1
listeners=$(netstat -an 2>&1) || fail "cannot verify listener: $listeners"
printf '%s\n' "$listeners" | awk '/LISTEN/ && /172\.16\.250\.248[.:]2012[ \t]/ {found=1} END {exit !found}' || fail "expected SSH listener not observed: $listeners"
echo "RESULT: SUCCESS: SSH listening on 172.16.250.248:2012"
