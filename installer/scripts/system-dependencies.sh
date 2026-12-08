#!/usr/bin/env bash
# Explicitly invoke this only after agreeing to the administrator operation.
set -Eeuo pipefail
(( EUID != 0 )) || { echo 'Run as your desktop user, not root.' >&2; exit 1; }
here=${BASH_SOURCE[0]%/*}
[[ $here != "${BASH_SOURCE[0]}" ]] || here=.
# shellcheck source=distro.sh
source "$here/distro.sh"
packages=()
add() {
    local package
    for package in "${packages[@]}"; do [[ $package != "$1" ]] || return 0; done
    packages+=("$1")
}
family=$(package_family)
case $family in
    rpm)
        for pair in 'wine:wine-core.x86_64' 'wineboot:wine-common' 'wineserver:wine-core.x86_64' 'curl:curl' 'python3:python3' 'lsusb:usbutils' 'getfacl:acl' 'msiinfo:msitools' 'wrestool:icoutils' 'rg:ripgrep' 'objdump:binutils' 'flock:util-linux' 'fc-match:fontconfig'; do
            command -v "${pair%%:*}" >/dev/null || add "${pair#*:}"
        done
        rpm -q liberation-sans-fonts >/dev/null || add liberation-sans-fonts
        ;;
    pacman)
        for pair in 'wine:wine' 'wineboot:wine' 'wineserver:wine' 'curl:curl' 'python3:python' 'lsusb:usbutils' 'getfacl:acl' 'msiinfo:msitools' 'wrestool:icoutils' 'rg:ripgrep' 'objdump:binutils' 'flock:util-linux' 'fc-match:fontconfig'; do
            command -v "${pair%%:*}" >/dev/null || add "${pair#*:}"
        done
        pacman -Qq ttf-liberation >/dev/null 2>&1 || add ttf-liberation
        ;;
    *)
        echo 'Unsupported distribution: only Fedora (DNF) and Arch/CachyOS (pacman) are handled. Install the commands listed in README.md manually.' >&2
        exit 1
        ;;
esac
if ((${#packages[@]} == 0)); then
    echo 'All required commands are installed.'
    exit 0
fi
if [[ $family = rpm ]]; then
    printf 'Administrator operation: sudo dnf --repo=fedora --repo=updates install'
    printf ' %q' "${packages[@]}"
    printf '\n'
    # Fedora repositories only; retain DNF signature verification and transaction prompt.
    exec sudo dnf --repo=fedora --repo=updates install "${packages[@]}"
fi
pacman=$(command -v pacman) || { echo 'pacman is missing.' >&2; exit 1; }
# Repositories configured in pacman.conf, with pacman's signature checks and
# transaction prompt. No -y: refreshing the database without a full upgrade
# would be a partial upgrade. If a download fails, run a full system upgrade first.
if command -v pkexec >/dev/null; then
    elevate=(pkexec)
else
    elevate=(sudo)
fi
printf 'Administrator operation: %s %s -S --needed --' "${elevate[0]}" "$pacman"
printf ' %q' "${packages[@]}"
printf '\n'
exec "${elevate[@]}" "$pacman" -S --needed -- "${packages[@]}"
