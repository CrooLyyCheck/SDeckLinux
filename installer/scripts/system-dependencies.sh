#!/usr/bin/env bash
# Explicitly invoke this only after agreeing to the administrator operation.
#   (no option)  show the command and let the package manager ask for confirmation
#   --list       print the missing packages, one per line; changes nothing
#   --yes        the user already approved this exact package list in the
#                graphical wizard: elevate through the desktop password dialog
#                and skip the package manager's own confirmation prompt
set -Eeuo pipefail
(( EUID != 0 )) || { echo 'Run as your desktop user, not root.' >&2; exit 1; }
here=${BASH_SOURCE[0]%/*}
[[ $here != "${BASH_SOURCE[0]}" ]] || here=.
# shellcheck source=distro.sh
source "$here/distro.sh"
mode=${1:-interactive}
case $mode in
    interactive|--list|--yes) ;;
    *) echo "Unknown option: $mode" >&2; exit 2 ;;
esac
packages=()
add() {
    local package
    for package in "${packages[@]}"; do [[ $package != "$1" ]] || return 0; done
    packages+=("$1")
}
family=$(package_family)
case $family in
    rpm)
        for pair in 'wine:wine-core.x86_64' 'wineboot:wine-common' 'wineserver:wine-core.x86_64' 'curl:curl' 'python3:python3' 'lsusb:usbutils' 'getfacl:acl' 'msiinfo:msitools' 'wrestool:icoutils' 'rg:ripgrep' 'objdump:binutils' 'flock:util-linux' 'fc-match:fontconfig' 'make:make' '7z:7zip' 'pw-dump:pipewire-utils' 'pactl:pulseaudio-utils'; do
            command -v "${pair%%:*}" >/dev/null || add "${pair#*:}"
        done
        rpm -q liberation-sans-fonts >/dev/null 2>&1 || add liberation-sans-fonts
        ;;
    pacman)
        for pair in 'wine:wine' 'wineboot:wine' 'wineserver:wine' 'curl:curl' 'python3:python' 'lsusb:usbutils' 'getfacl:acl' 'msiinfo:msitools' 'wrestool:icoutils' 'rg:ripgrep' 'objdump:binutils' 'flock:util-linux' 'fc-match:fontconfig' 'make:make' '7z:7zip' 'pw-dump:pipewire' 'pactl:libpulse'; do
            command -v "${pair%%:*}" >/dev/null || add "${pair#*:}"
        done
        pacman -Qq ttf-liberation >/dev/null 2>&1 || add ttf-liberation
        ;;
    *)
        echo 'Unsupported distribution: only Fedora (DNF) and Arch/CachyOS (pacman) are handled. Install the commands listed in installer/README.md manually.' >&2
        exit 1
        ;;
esac
if [[ $mode = --list ]]; then
    ((${#packages[@]} == 0)) || printf '%s\n' "${packages[@]}"
    exit 0
fi
if ((${#packages[@]} == 0)); then
    echo 'All required commands are installed.'
    exit 0
fi
elevate=(sudo)
confirm=()
if [[ $mode = --yes ]]; then
    command -v pkexec >/dev/null || { echo 'pkexec is required for the graphical installation.' >&2; exit 1; }
    elevate=(pkexec)
fi
if [[ $family = rpm ]]; then
    [[ $mode != --yes ]] || confirm=(-y)
    dnf=dnf
    [[ $mode != --yes ]] || dnf=$(command -v dnf) || { echo 'dnf is missing.' >&2; exit 1; }
    printf 'Administrator operation: %s %s --repo=fedora --repo=updates install' "${elevate[0]}" "$dnf"
    printf ' %q' "${confirm[@]}" "${packages[@]}"
    printf '\n'
    # Fedora repositories only; retain DNF signature verification.
    exec "${elevate[@]}" "$dnf" --repo=fedora --repo=updates install "${confirm[@]}" "${packages[@]}"
fi
pacman=$(command -v pacman) || { echo 'pacman is missing.' >&2; exit 1; }
# Repositories configured in pacman.conf, with pacman's signature checks. No -y:
# refreshing the database without a full upgrade would be a partial upgrade.
# If a download fails, run a full system upgrade first.
if [[ $mode = --yes ]]; then
    confirm=(--noconfirm)
elif command -v pkexec >/dev/null; then
    elevate=(pkexec)
fi
printf 'Administrator operation: %s %s -S --needed' "${elevate[0]}" "$pacman"
printf ' %q' "${confirm[@]}" -- "${packages[@]}"
printf '\n'
exec "${elevate[@]}" "$pacman" -S --needed "${confirm[@]}" -- "${packages[@]}"
