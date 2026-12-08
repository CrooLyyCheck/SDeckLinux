#!/usr/bin/env bash
# Optional device-only fallback, unnecessary on the verified Fedora 44 and CachyOS hosts.
set -Eeuo pipefail
umask 077
(( EUID != 0 )) || { echo 'Run as the desktop user.' >&2; exit 1; }
SOURCE_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
STATE="${XDG_STATE_HOME:-$HOME/.local/state}/streamdeck-wine"
mkdir -p "$STATE/logs"
exec > >(tee -a "$STATE/logs/udev-$(date +%Y%m%d-%H%M%S)-$$.log") 2>&1
RULE="$SOURCE_DIR/70-streamdeck-mk2-wine.rules"
TARGET=/etc/udev/rules.d/70-streamdeck-mk2-wine.rules
mode=install
if [[ ${1:-} = --remove ]]; then mode=remove; shift; fi
[[ ${1:-} = --allow-admin ]] || {
    echo 'Administrator approval required for the optional rule, rule reload and target-device trigger.'
    printf 'Review %s, then explicitly run: %q --allow-admin\n' "$RULE" "$0"
    exit 1
}
if [[ $mode = remove ]]; then
    [[ -f $STATE/owned-udev-rule.sha256 && -f $TARGET && ! -L $TARGET ]] || { echo 'No installer-owned rule to remove.'; exit 1; }
    [[ $(sha256sum "$TARGET" | cut -d' ' -f1) = "$(cat "$STATE/owned-udev-rule.sha256")" ]] || { echo 'Modified rule preserved.'; exit 1; }
    sudo rm -- "$TARGET"
    rm -- "$STATE/owned-udev-rule.sha256"
elif [[ -e $TARGET || -L $TARGET ]]; then
    [[ ! -L $TARGET ]] && cmp -s "$RULE" "$TARGET" || { echo 'Existing different udev file preserved; refusing to replace it.' >&2; exit 1; }
    echo 'Identical rule already exists; ownership is not assumed.'
else
    sudo install -o root -g root -m 0644 -- "$RULE" "$TARGET"
    sha256sum "$RULE" | cut -d' ' -f1 > "$STATE/owned-udev-rule.sha256"
fi
sudo udevadm control --reload-rules
for d in /sys/class/hidraw/*; do
    [[ -f $d/device/uevent ]] || continue
    if rg -qi '^HID_ID=0003:00000FD9:00000080$' "$d/device/uevent"; then
        sudo udevadm trigger --action=change "$d"
    fi
done
udevadm settle --timeout=10
python3 "$SOURCE_DIR/../scripts/hardware-diagnostics.py"
echo 'If no matching hidraw exists, release any competing USB application and reconnect the MK.2.'
