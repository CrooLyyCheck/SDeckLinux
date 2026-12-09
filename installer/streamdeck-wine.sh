#!/usr/bin/env bash
# Official Elgato Stream Deck 7.6.1, isolated Wine prefix, KDE on Fedora or Arch/CachyOS.
set -Eeuo pipefail
umask 077
(( EUID != 0 )) || { echo 'Run this as the desktop user. Never run Wine as root.' >&2; exit 1; }
SOURCE_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=scripts/distro.sh
source "$SOURCE_DIR/scripts/distro.sh"
BASE="${XDG_DATA_HOME:-$HOME/.local/share}/streamdeck-wine"
STATE="${XDG_STATE_HOME:-$HOME/.local/state}/streamdeck-wine"
CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/streamdeck-wine"
PREFIX="$BASE/prefix"
MARKER='streamdeck-wine installer v1'
MSI_NAME='Stream_Deck_7.6.1.23033.msi'
MSI_URL="https://edge.elgato.com/egc/windows/sd/$MSI_NAME"
FEED_URL='https://gc-updates.elgato.com/windows/sd-update/final/app-version-check.json'
MSI="$CACHE/downloads/$MSI_NAME"
INSTALL_MSI="$MSI"
APP="$PREFIX/drive_c/Program Files/Elgato/StreamDeck/StreamDeck.exe"
COMMAND=${1:-help}
if (($#)); then shift; fi
mkdir -p -- "$STATE/logs"
LOG="$STATE/logs/$COMMAND-$(date +%Y%m%d-%H%M%S)-$$.log"
exec > >(tee -a "$LOG") 2>&1
trap 'rc=$?; printf "ERROR: %s:%s (exit %s). Log: %s\n" "${BASH_SOURCE[0]}" "$LINENO" "$rc" "$LOG" >&2; exit "$rc"' ERR
say() { printf '[%s] %s\n' "$(date --iso-8601=seconds)" "$*"; }
die() { say "ERROR: $*" >&2; exit 1; }
need() { command -v "$1" >/dev/null || die "Missing $1. Run scripts/system-dependencies.sh after approving its administrator operation."; }
check_paths() {
    local p
    for p in "$BASE" "$STATE" "$CACHE"; do
        [[ $p = /* && $p != / && $p != "$HOME" && $p != *$'\n'* && $p != *$'\t'* ]] || die "Unsafe path: $p"
        [[ ! -L $p && $(realpath -m -- "$p") = "$p" ]] || die "Symlink/noncanonical path refused: $p"
    done
}
check_owned() {
    check_paths
    [[ -d $BASE && ! -L $BASE && -O $BASE && -f $BASE/.installer-owner && ! -L $BASE/.installer-owner ]] || die 'Unmanaged installation directory; refusing to change it.'
    [[ $(cat "$BASE/.installer-owner") = "$MARKER:$UID" ]] || die 'Installation ownership marker mismatch.'
    [[ ! -L $PREFIX ]] || die 'Prefix symlinks are not accepted.'
    if [[ -e $PREFIX ]]; then
        [[ -d $PREFIX && -O $PREFIX && -f $PREFIX/.streamdeck-installer-owned && ! -L $PREFIX/.streamdeck-installer-owned ]] || die 'Existing prefix is not installer-owned; preserving it.'
        [[ $(cat "$PREFIX/.streamdeck-installer-owned") = "$MARKER:$UID" ]] || die 'Prefix ownership marker mismatch; preserving it.'
    fi
}
wine_env() {
    export WINEPREFIX="$PREFIX" WINEARCH=win64
    export WINEDLLOVERRIDES='winemenubuilder.exe=d'
    export WINEDEBUG="${STREAMDECK_WINE_DEBUG:-+timestamp,+pid,fixme-all}"
}
version_check() {
    need wine
    local version major minor
    version=$(wine --version)
    [[ $version =~ wine-([0-9]+)\.([0-9]+) ]] || die "Unrecognized Wine: $version"
    major=${BASH_REMATCH[1]}; minor=${BASH_REMATCH[2]}
    (( major > 11 || (major == 11 && minor >= 16) )) || die "Wine >= 11.16 required for the #59891 fixes: found $version"
    say "Version gate passed: $version (11.20 or newer preferred)."
    package_owner "$(readlink -f "$(command -v wine)")" || true
    say 'Version alone is not a hardware test. Verify CompatibleIDs, application startup and physical display/button tests.'
}
diagnose() {
    say "Read-only diagnostic. Log: $LOG"
    cat /etc/os-release
    uname -r
    id
    printf 'Session=%s desktop=%s display=%s wayland=%s\n' "${XDG_SESSION_TYPE:-unset}" "${XDG_CURRENT_DESKTOP:-unset}" "${DISPLAY:-unset}" "${WAYLAND_DISPLAY:-unset}"
    wine --version || true
    plasmashell --version || true
    if command -v getenforce >/dev/null; then getenforce || true; fi
    loginctl show-session "${XDG_SESSION_ID:-self}" -p Active -p Type -p Seat -p Remote || true
    lsusb -d 0fd9:0080 || true
    python3 "$SOURCE_DIR/scripts/hardware-diagnostics.py"
    say 'Relevant udev rules (no changes)'
    rg -n -i '0fd9|elgato|stream.?deck|ID_AV_PRODUCTION_CONTROLLER' /etc/udev/rules.d /usr/lib/udev/rules.d 2>/dev/null || true
    say "Installed Wine packages ($(package_family))"
    installed_packages
    say 'StreamDeck.exe processes owned by this user'
    python3 "$SOURCE_DIR/scripts/process-status.py"
    if [[ -f $PREFIX/system.reg ]]; then
        say 'Stored Wine hardware registry (may contain devices from previous runs)'
        rg -n -i -C 3 'vid_0fd9.*pid_0080|usb\\\\class_03|stream deck' "$PREFIX/system.reg" | head -150 || true
    fi
    say 'Recent relevant Wine log errors'
    python3 - "$STATE/logs" <<'PY'
import pathlib, re, sys
for p in sorted(pathlib.Path(sys.argv[1]).glob('runtime-*.log'), key=lambda p:p.stat().st_mtime)[-2:]:
    print(p)
    lines=p.read_text(errors='replace').splitlines()
    matches=[l for l in lines if re.search(r'err:|failed|unimplemented|hidraw|0fd9|0080|device.*(?:error|fail)',l,re.I)]
    print('\n'.join(matches[-80:]))
PY
    say 'Recent kernel messages for target device'
    journalctl -k -b --no-pager -g '0fd9|Stream.Deck|0FD9:0080' -n 40 || true
    say "Application logs, if present: $PREFIX/drive_c/users/$USER/AppData/Roaming/Elgato/StreamDeck/logs"
}
installed_packages() {
    case $(package_family) in
        rpm) rpm -qa 'wine*' 'msitools*' 'libmsi*' 'icoutils*' 'usbutils*' 'acl*' ;;
        pacman) pacman -Q | rg '^(wine[^ ]*|msitools|icoutils|usbutils|acl|ttf-liberation) ' || true ;;
        *) say 'Unsupported package manager; package list skipped.' ;;
    esac
}
repo_check() {
    case $(package_family) in
        rpm)
            need dnf
            dnf --repo=fedora --repo=updates repoquery --available --latest-limit=1 wine-core.x86_64 wine-common msitools icoutils usbutils acl curl python3
            ;;
        pacman)
            need pacman
            say 'Local pacman sync database (not refreshed here; a refresh belongs to a full system upgrade).'
            { LC_ALL=C pacman -Si wine wine-staging msitools icoutils usbutils acl curl python ttf-liberation || true; } |
                awk -F' *: ' '/^Repository /{repo=$2} /^Name /{name=$2} /^Version /{print repo "/" name " " $2}'
            say 'Installed:'
            pacman -Q | rg '^(wine[^ ]*|msitools|icoutils) ' || true
            ;;
        *) die 'Unsupported package manager: repo-check knows DNF (Fedora) and pacman (Arch/CachyOS).' ;;
    esac
}
fetch() {
    local url=$1 target=$2 temp status
    mkdir -p -- "$(dirname -- "$target")"
    temp=$(mktemp "${target}.tmp.XXXXXX")
    status=$(curl --fail --silent --show-error --proto '=https' --tlsv1.2 --retry 2 --connect-timeout 20 --max-time 600 --max-filesize 524288000 --dump-header "${temp}.headers" --output "$temp" --write-out '%{http_code}' "$url") || { rm -f -- "$temp" "${temp}.headers"; return 1; }
    [[ $status = 200 ]] || { rm -f -- "$temp" "${temp}.headers"; die "HTTP $status instead of 200; redirects are not followed: $url"; }
    mv -- "$temp" "$target"
    mv -- "${temp}.headers" "${target}.headers"
    printf '%s\n' "$url" > "${target}.source-url"
}
download() {
    need curl; need msiinfo; need python3
    check_paths
    mkdir -p -- "$CACHE/downloads"
    say "Official MSI source: $MSI_URL"
    # No redirects: binaries can only originate from this exact HTTPS URL.
    if [[ ! -f $MSI ]]; then fetch "$MSI_URL" "$MSI"; fi
    [[ ! -L $MSI && -f $MSI.source-url && $(cat "$MSI.source-url") = "$MSI_URL" ]] || die 'Cached MSI has no trusted download provenance. Preserve it and use an empty cache directory.'
    if [[ -f $MSI.sha256 ]]; then
        (cd -- "$CACHE/downloads" && sha256sum -c "$MSI_NAME.sha256")
    fi
    python3 "$SOURCE_DIR/scripts/validate-msi.py" "$MSI" > "$MSI.metadata.json"
    cat "$MSI.metadata.json"
    (cd -- "$CACHE/downloads" && sha256sum "$MSI_NAME" > "$MSI_NAME.sha256")
    cat "$MSI.sha256"
    if fetch "$FEED_URL" "$CACHE/elgato-version-feed.json"; then
        python3 - "$CACHE/elgato-version-feed.json" "$MSI_URL" <<'PY'
import json,sys
feed=json.load(open(sys.argv[1]))
matches=[v for v in feed.values() if isinstance(v,dict) and v.get('Version')=='7.6.1.23033']
if matches and not any(v.get('fileURL')==sys.argv[2] for v in matches):
    raise SystemExit('Official update feed URL mismatch')
print('Official update feed confirms pinned version and URL.' if matches else 'Feed has moved on; pinned official URL and MSI metadata were verified.')
PY
    else
        say 'Update feed unavailable; original pinned HTTPS URL and MSI metadata remain verified.'
    fi
    say 'SHA256 records downloaded bytes; it is not an independently published vendor checksum.'
}
license_text() {
    # Show the vendor license page that the silent MSI installation skips.
    # Exit 3: the MSI was downloaded and verified, but its text was unreadable.
    [[ $# -eq 1 && -n $1 ]] || die 'Usage: license OUTPUT-FILE'
    need 7z
    download
    python3 "$SOURCE_DIR/scripts/extract-license.py" "$MSI" "$1" || { say 'License text could not be read from the MSI.'; exit 3; }
}
prepare_prefix() {
    check_paths
    if [[ ! -e $BASE ]]; then
        mkdir -- "$BASE"
        printf '%s\n' "$MARKER:$UID" > "$BASE/.installer-owner"
    fi
    check_owned
    exec 9> "$BASE/install.lock"
    flock -n 9 || die 'Another install/uninstall operation is running.'
    if [[ -e $PREFIX && ! -f $PREFIX/.streamdeck-installer-owned ]]; then
        die 'Existing prefix has no ownership marker; never adopting/deleting it.'
    fi
    mkdir -p -- "$PREFIX"
    printf '%s\n' "$MARKER:$UID" > "$PREFIX/.streamdeck-installer-owned"
    wine_env
    if [[ ! -f $PREFIX/system.reg ]]; then
        say 'Creating isolated x64 Wine prefix.'
        timeout 180 wineboot --init > "$STATE/logs/wineboot-$(date +%Y%m%d-%H%M%S).log" 2>&1
        timeout 120 wineserver -w
    fi
    # Wine initially links Desktop to the host desktop. Keep MSI shortcuts inside
    # a new managed prefix instead of creating Windows .lnk files in the host UI.
    if [[ ! -f $BASE/installed.json && -L $PREFIX/drive_c/users/$USER/Desktop ]]; then
        unlink -- "$PREFIX/drive_c/users/$USER/Desktop"
        mkdir -- "$PREFIX/drive_c/users/$USER/Desktop"
    fi
    rg -q '^#arch=win64' "$PREFIX/system.reg" || die 'Wine prefix is not win64.'
    wine winecfg -v win11
    local windows
    windows=$(wine reg query 'HKLM\Software\Microsoft\Windows NT\CurrentVersion' /v ProductName)
    printf '%s\n' "$windows"
    [[ $windows = *'Windows 11'* ]] || die 'Windows 11 configuration was not applied.'
    wine reg query 'HKLM\Software\Microsoft\Windows NT\CurrentVersion' /v CurrentBuildNumber
}
decode_msi_log() {
    python3 - "$1" <<'PY'
import pathlib,sys
p=pathlib.Path(sys.argv[1])
if p.exists():
    b=p.read_bytes()
    text=b.decode('utf-16' if b.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8',errors='replace')
    pathlib.Path(str(p)+'.txt').write_text(text)
PY
}
msi_install() {
    local log=$1 rollback=${2:-0} rc=0
    local args=(msiexec /i "$INSTALL_MSI" /qn /norestart '/L*V' "$log")
    [[ $rollback = 0 ]] || args+=('DISABLEROLLBACK=1')
    say "wine msiexec: rollback disabled=$rollback; detailed log=$log"
    timeout 420 wine "${args[@]}" > "$log.wine.txt" 2>&1 || rc=$?
    decode_msi_log "$log"
    say "msiexec shell exit=$rc (Windows exit codes are truncated to 8 bits)."
    return "$rc"
}
managed_copy() {
    python3 - "$1" "$2" "$3" "$BASE/managed-files.json" <<'PY'
import hashlib,json,os,pathlib,sys,tempfile
src,dst,mode,manifest=map(pathlib.Path,sys.argv[1:])
entries=json.loads(manifest.read_text()) if manifest.exists() else {}
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
if dst.is_symlink():raise SystemExit(f'Refusing destination symlink: {dst}')
if dst.exists() and (str(dst) not in entries or digest(dst)!=entries[str(dst)]):
    raise SystemExit(f'Existing/untracked or modified file preserved: {dst}')
dst.parent.mkdir(parents=True,exist_ok=True)
fd,temp=tempfile.mkstemp(prefix='.streamdeck-',dir=dst.parent)
with os.fdopen(fd,'wb') as f:f.write(src.read_bytes())
os.chmod(temp,int(str(mode),8));os.replace(temp,dst)
entries[str(dst)]=digest(dst)
fd,temp=tempfile.mkstemp(prefix='.manifest-',dir=manifest.parent)
with os.fdopen(fd,'w') as f:json.dump(entries,f,indent=2)
os.replace(temp,manifest)
PY
}
integrate() {
    local file tmp icon='applications-multimedia'
    tmp=$(mktemp -d "$CACHE/integration.XXXXXX")
    # Install a self-contained, hash-tracked copy; moving this checkout is safe.
    managed_copy "$SOURCE_DIR/streamdeck-wine.sh" "$BASE/tools/streamdeck-wine.sh" 700
    for file in hardware-diagnostics.py validate-msi.py distro.sh system-dependencies.sh audit-wine.py prepare-firewall-workaround.py process-status.py configure-prefix-fonts.py extract-license.py; do
        managed_copy "$SOURCE_DIR/scripts/$file" "$BASE/tools/scripts/$file" 700
    done
    for file in configure-hid.sh 70-streamdeck-mk2-wine.rules; do
        managed_copy "$SOURCE_DIR/udev/$file" "$BASE/tools/udev/$file" 600
    done
    if [[ -f $SOURCE_DIR/README.md ]]; then managed_copy "$SOURCE_DIR/README.md" "$BASE/tools/README.md" 600; fi
    if command -v wrestool >/dev/null && command -v icotool >/dev/null; then
        mkdir "$tmp/icons"
        wrestool -x -t 14 -o "$tmp/icons" "$APP" 2> "$tmp/icon-extract.log" || true
        while IFS= read -r -d '' file; do icotool -x -o "$tmp/icons" "$file" 2>> "$tmp/icon-extract.log" || true; done < <(find "$tmp/icons" -name '*.ico' -print0)
        file=$(find "$tmp/icons" -name '*.png' -printf '%s\t%p\n' | sort -nr | head -1 | cut -f2-)
        if [[ -n $file ]]; then
            icon="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/256x256/apps/streamdeck-wine.png"
            managed_copy "$file" "$icon" 600
        fi
    fi
    printf '#!/usr/bin/env bash\nexec %q launch "$@"\n' "$BASE/tools/streamdeck-wine.sh" > "$tmp/launcher"
    managed_copy "$tmp/launcher" "$HOME/.local/bin/streamdeck-wine" 700
    printf '#!/usr/bin/env bash\nexec %q diagnose "$@"\n' "$BASE/tools/streamdeck-wine.sh" > "$tmp/diagnose"
    managed_copy "$tmp/diagnose" "$HOME/.local/bin/streamdeck-wine-diagnose" 700
    printf '#!/usr/bin/env bash\nexec %q uninstall "$@"\n' "$BASE/tools/streamdeck-wine.sh" > "$tmp/uninstall"
    managed_copy "$tmp/uninstall" "$HOME/.local/bin/streamdeck-wine-uninstall" 700
    python3 - "$HOME/.local/bin/streamdeck-wine" "$icon" > "$tmp/streamdeck-wine.desktop" <<'PY'
import sys
def q(s):return '"'+s.replace('\\','\\\\').replace('"','\\"').replace('`','\\`').replace('$','\\$').replace('%','%%')+'"'
print('[Desktop Entry]\nType=Application\nName=Stream Deck (Wine)\nComment=Official Elgato Stream Deck 7.6.1\nExec='+q(sys.argv[1])+' --menu\nIcon='+sys.argv[2]+'\nTerminal=false\nCategories=Utility;\nStartupWMClass=streamdeck.exe\nX-StreamDeck-Wine-Installer=true')
PY
    managed_copy "$tmp/streamdeck-wine.desktop" "${XDG_DATA_HOME:-$HOME/.local/share}/applications/streamdeck-wine.desktop" 600
    managed_copy "$tmp/streamdeck-wine.desktop" "$BASE/autostart-template.desktop" 600
    command -v update-desktop-database >/dev/null && update-desktop-database "${XDG_DATA_HOME:-$HOME/.local/share}/applications" || true
    say "KDE launcher and scripts installed. Autostart NOT enabled. Template: $BASE/autostart-template.desktop"
}
install_app() {
    local log rc=0 allow_workaround=0 arg
    for arg in "$@"; do
        case "$arg" in
            --allow-admin) bash "$SOURCE_DIR/scripts/system-dependencies.sh" ;;
            --allow-firewall-workaround) allow_workaround=1 ;;
            *) die "Unknown install option: $arg" ;;
        esac
    done
    for c in wine wineboot winecfg wineserver curl python3 msiinfo lsusb getfacl rg objdump flock fc-match; do need "$c"; done
    version_check
    python3 "$SOURCE_DIR/scripts/audit-wine.py" "$STATE/logs/wine-binary-audit"
    download
    prepare_prefix
    if [[ $(fc-match Tahoma --format='%{family}') != Tahoma ]]; then
        say 'Tahoma is unavailable. Configure existing Liberation Sans inside this prefix to prevent Chromium font initialization recursion.'
        python3 "$SOURCE_DIR/scripts/configure-prefix-fonts.py" "$STATE/backups/windowmetrics-before-liberation.reg"
    fi
    if (( allow_workaround )); then
        need 7z
        INSTALL_MSI="$CACHE/workarounds/Stream_Deck_7.6.1.23033.wine-ignore-firewall-failure.msi"
        if [[ ! -e $INSTALL_MSI ]]; then
            python3 "$SOURCE_DIR/scripts/prepare-firewall-workaround.py" "$MSI" "$INSTALL_MSI"
        fi
        python3 - "$INSTALL_MSI" <<'PY'
import hashlib,pathlib,sys
p=pathlib.Path(sys.argv[1])
if p.is_symlink():raise SystemExit('Working-copy symlink refused')
with p.open('rb') as f:h=hashlib.file_digest(f,'sha256').hexdigest()
if h!='e68941f4621459b9f22be6de91d6ede0b980ae86f0917ce838ea50bcfe291d35':
    raise SystemExit('Working MSI differs from the audited one-byte workaround')
print('Explicitly approved local MSI copy: WiX IgnoreFailure=1. Original MSI and application payload are unchanged.')
PY
    fi
    if [[ -f $BASE/installed.json && -f $APP ]]; then
        say 'Managed application already installed; MSI will not be run again.'
    else
        log="$STATE/logs/msi-$(date +%Y%m%d-%H%M%S).log"
        msi_install "$log" || rc=$?
        if (( rc != 0 && rc != 194 && rc != 105 )); then
            if [[ -f $log.txt ]] && rg -qi 'ExecFirewallExceptions:.*Error 0x80004001' "$log.txt"; then
                say 'Firewall custom-action failure detected; retrying with the documented DISABLEROLLBACK=1 workaround.'
                rc=0
                log="$STATE/logs/msi-rollback-disabled-$(date +%Y%m%d-%H%M%S).log"
                msi_install "$log" 1 || rc=$?
            fi
        fi
        (( rc == 0 || rc == 194 || rc == 105 )) || die "MSI failed (exit=$rc). Prefix and logs preserved. Inspect $log.txt and $log.wine.txt."
        [[ -f $APP ]] || die 'MSI returned success but StreamDeck.exe is missing.'
        local code
        code=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["ProductCode"])' "$MSI.metadata.json")
        wine reg query "HKLM\Software\Microsoft\Windows\CurrentVersion\Uninstall\$code" /v DisplayVersion
        cp -- "$MSI.metadata.json" "$BASE/installed.json"
        python3 - "$BASE/installation-method.json" "$INSTALL_MSI" <<'PY'
import json,pathlib,sys
pathlib.Path(sys.argv[1]).write_text(json.dumps({'installer':sys.argv[2],'local_firewall_workaround':'wine-ignore-firewall-failure' in sys.argv[2]},indent=2))
PY
    fi
    # MSI adds a Windows Run value, which Wine would execute at later prefix boots.
    # This is an installer-owned, isolated prefix; keep all startup explicitly opt-in.
    local run
    run=$(wine reg query 'HKCU\Software\Microsoft\Windows\CurrentVersion\Run' /v 'Stream Deck' 2>/dev/null || true)
    if [[ $run = *'Elgato\StreamDeck\StreamDeck.exe'* ]]; then
        wine reg delete 'HKCU\Software\Microsoft\Windows\CurrentVersion\Run' /v 'Stream Deck' /f
    fi
    integrate
    say 'Installation is complete. Application/HID operation is NOT yet confirmed. Run launch and perform the physical tests.'
}
launch() {
    check_owned
    [[ -f $APP ]] || die 'Application is not installed.'
    # Only menu starts delegate to DeckBridge. Its own launch calls this helper
    # without --menu, retaining Wine fixes without a recursive launch route.
    if [[ ${1:-} = --menu ]]; then
        shift
        (($# == 0)) || die 'Menu launch does not accept application arguments.'
        local bridge="$HOME/.local/bin/deckbridge"
        if [[ -f $bridge && ! -L $bridge && -O $bridge && -x $bridge ]]; then
            say 'Using DeckBridge preferences for this menu start.'
            exec "$bridge" streamdeck
        fi
    fi
    version_check
    wine_env
    local runtime="$STATE/logs/runtime-$(date +%Y%m%d-%H%M%S)-$$.log" rc=0
    say "Starting official StreamDeck.exe. Wine log: $runtime"
    cd -- "$(dirname -- "$APP")"
    wine "$APP" "$@" >> "$runtime" 2>&1 || rc=$?
    say "Application launcher exited with code $rc. This does not by itself prove that the application is healthy."
    return "$rc"
}
stop_app() {
    check_owned
    wine_env
    local rc=0
    wineserver -k || rc=$?
    (( rc == 0 || rc == 1 )) || die "Cannot stop managed Wine prefix (exit=$rc)."
    say 'Stopped only the managed Stream Deck Wine prefix.'
}
autostart() {
    check_owned
    [[ ${1:-} = --approved ]] || die 'Autostart is opt-in. After explicit consent use: autostart-enable --approved'
    managed_copy "$BASE/autostart-template.desktop" "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/streamdeck-wine.desktop" 600
    say 'KDE login autostart enabled.'
}
uninstall() {
    check_owned
    local approved=0 allow_admin=0 arg
    for arg in "$@"; do
        case "$arg" in
            --yes) approved=1 ;;
            --allow-admin) allow_admin=1 ;;
            *) die "Unknown uninstall option: $arg" ;;
        esac
    done
    (( approved )) || { say 'Review README.md. To uninstall the managed app and unchanged launchers, retaining prefix/profiles/logs: uninstall --yes'; return; }
    exec 9> "$BASE/install.lock"
    flock -n 9 || die 'Another install/uninstall operation is running.'
    wine_env
    local code log="$STATE/logs/uninstall-msi-$(date +%Y%m%d-%H%M%S).log" rc=0 backup
    if [[ -f $BASE/installed.json ]]; then
        mkdir -p "$STATE/backups"
        backup=$(mktemp -d "$STATE/backups/before-uninstall.XXXXXX")
        python3 - "$PREFIX" "$backup" <<'PY'
import pathlib,shutil,sys
p=pathlib.Path(sys.argv[1]);out=pathlib.Path(sys.argv[2])
for user in (p/'drive_c/users').iterdir():
    src=user/'AppData/Roaming/Elgato/StreamDeck'
    if src.is_dir() and not src.is_symlink():shutil.copytree(src,out/user.name,symlinks=True)
for name in ('user.reg','system.reg'):
    if (p/name).is_file():shutil.copy2(p/name,out/name)
PY
        say "Profiles, settings and registry snapshots backed up before MSI removal: $backup"
        code=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["ProductCode"])' "$BASE/installed.json")
        [[ $code =~ ^\{[[:xdigit:]-]{36}\}$ ]] || die 'Invalid uninstall ProductCode.'
        timeout 420 wine msiexec /x "$code" /qn /norestart '/L*V' "$log" > "$log.wine.txt" 2>&1 || rc=$?
        decode_msi_log "$log"
        python3 - "$PREFIX" "$backup" <<'PY'
import os,pathlib,shutil,sys
prefix=pathlib.Path(sys.argv[1]);backup=pathlib.Path(sys.argv[2])
def restore_missing(src,dst):
    if src.is_symlink():
        if not dst.exists() and not dst.is_symlink():dst.symlink_to(os.readlink(src))
    elif src.is_dir():
        if dst.is_symlink() or (dst.exists() and not dst.is_dir()):return
        dst.mkdir(parents=True,exist_ok=True)
        for child in src.iterdir():restore_missing(child,dst/child.name)
    elif not dst.exists() and not dst.is_symlink():shutil.copy2(src,dst)
for saved in backup.iterdir():
    if saved.is_dir():restore_missing(saved,prefix/'drive_c/users'/saved.name/'AppData/Roaming/Elgato/StreamDeck')
PY
        (( rc == 0 || rc == 194 )) || die "Uninstall failed (exit=$rc); all files/logs preserved."
        mv -- "$BASE/installed.json" "$BASE/last-uninstalled.json"
    fi
    python3 - "$BASE/managed-files.json" "$BASE" <<'PY'
import hashlib,json,pathlib,sys
manifest=pathlib.Path(sys.argv[1]);base=pathlib.Path(sys.argv[2])
entries=json.loads(manifest.read_text()) if manifest.exists() else {}
for name,expected in list(entries.items()):
    p=pathlib.Path(name)
    if p.is_relative_to(base):continue # Preserve helper scripts, prefix, profiles, installer state.
    if p.is_symlink() or (p.exists() and hashlib.sha256(p.read_bytes()).hexdigest()!=expected):
        print('Preserved modified file:',p);continue
    p.unlink(missing_ok=True);del entries[name]
manifest.write_text(json.dumps(entries,indent=2))
PY
    if [[ -f $STATE/owned-udev-rule.sha256 ]]; then
        if (( allow_admin )); then
            bash "$SOURCE_DIR/udev/configure-hid.sh" --remove --allow-admin
        else
            say 'Optional installer-owned udev rule retained because administrator permission was not given. To remove it after approval: bash udev/configure-hid.sh --remove --allow-admin'
        fi
    fi
    say "Managed app and unchanged launchers removed. Prefix, profiles, installer cache and logs retained: $BASE ; $STATE ; $CACHE"
    say 'System packages and preexisting distribution udev rules are retained.'
}
case "$COMMAND" in
    diagnose) diagnose ;;
    repo-check) repo_check ;;
    download) download ;;
    license) license_text "$@" ;;
    install) install_app "$@" ;;
    launch) launch "$@" ;;
    stop) stop_app ;;
    autostart-enable) autostart "$@" ;;
    uninstall) uninstall "$@" ;;
    *) printf 'Usage: %s {diagnose|repo-check|download|license OUTPUT-FILE|install [--allow-admin] [--allow-firewall-workaround]|launch|stop|autostart-enable --approved|uninstall --yes}\n' "$0" ;;
esac
