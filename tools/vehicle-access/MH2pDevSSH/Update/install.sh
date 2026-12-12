#!/bin/ksh
# Original module for this research project. Called by MH2p SD ModKit v2.
set -eu
fail() { echo "RESULT: FAILED: $*"; exit 1; }
# Update mode has fewer utility links than normal boot. Prefer its existing
# tools, with the firmware's application utility directories as fallbacks.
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
: "${MOD_PATH:?}" "${MEDIA_PATH:?}"
echo "BUILD: p2873-ssh-r04"
for tool in awk cp chmod mkdir mv sync; do
    command -v "$tool" >/dev/null 2>&1 || fail "required utility unavailable: $tool"
done

state=/mnt/app/root/.ssh/mh2p-dev
key="$MOD_PATH/authorized_keys"
config="$MOD_PATH/../Persist/sshd_config"
backup="$MEDIA_PATH/Backup/MH2pDevSSH/first"
[ -d /mnt/app/root/.ssh ] || fail "stock .ssh directory missing"
[ ! -L /mnt/app/root/.ssh ] || fail "unexpected .ssh symlink"
[ ! -L "$state" ] || fail "unexpected state symlink"
[ -x /usr/sbin/sshd ] || fail "stock sshd missing"
[ -f "$key" ] && [ ! -L "$key" ] || fail "public key missing"
# Full RSA wire-format validation is performed by the host package builder.
awk 'NF {n++; if ($1 != "ssh-rsa" || NF != 3 || $3 != "mh2p-dev-p2873") bad=1} END {exit (n != 1 || bad)}' "$key" || fail "invalid key payload"
[ -f "$config" ] || fail "sshd config missing"
/usr/sbin/sshd -t -f "$config" || fail "stock host keys or sshd options invalid"

if [ -e "$state" ]; then
    [ -f "$state/module-owned" ] || fail "unknown existing state"
    keys_match "$key" "$state/installed-key" || fail "existing key comparison failed; use the original public key"
else
    # Complete the baseline backup before authorizing any new key.
    [ ! -e "$backup" ] || fail "existing incomplete backup; inspect it first"
    mkdir -p "$backup" || fail "cannot create media backup"
    for file in /mnt/app/root/.ssh/authorized_keys /etc/ssh/sshd_config /mnt/app/version_info.txt /mnt/app/img_ver.txt; do
        if [ -f "$file" ]; then
            cp -p "$file" "$backup/${file##*/}" || fail "backup failed: $file"
        fi
    done
    printf '%s\n' "$RELEASE_VERSION" > "$backup/firmware.txt"
    cp "$key" "$backup/installed-key" || fail "key backup failed"
    printf '%s\n' complete > "$backup/complete"
    mkdir "$state" || fail "cannot create module state"
    chmod 700 "$state"
    cp "$key" "$state/installed-key"
    chmod 600 "$state/installed-key"
    printf '%s\n' MH2pDevSSH > "$state/module-owned"
fi
# Disabling first ensures a failed reinstall cannot autostart an old session.
if [ -f "$state/enabled" ]; then mv "$state/enabled" "$state/disabled"; fi
cp "$key" "$state/authorized_keys.new" || fail "cannot stage public key"
chmod 600 "$state/authorized_keys.new"
keys_match "$key" "$state/authorized_keys.new" || fail "staged key comparison failed"
mv "$state/authorized_keys.new" "$state/authorized_keys"
printf '%s\n' "$RELEASE_VERSION" > "$state/enabled.new"
mv "$state/enabled.new" "$state/enabled"
sync
echo "RESULT: SUCCESS: key installed; SSH startup must be verified after reboot"
