#!/usr/bin/env bash
# Double-click entry point: runs the installation wizard (tools/wizard.py) in a
# terminal window, so its progress stays visible next to the dialogs.
set -Euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
if [[ ! -t 0 || ! -t 1 ]] && [[ -z ${STREAMDECK_WIZARD_TERMINAL:-} ]]; then
    export STREAMDECK_WIZARD_TERMINAL=1
    for terminal in konsole gnome-terminal kgx xfce4-terminal xterm; do
        command -v "$terminal" >/dev/null || continue
        case $terminal in
            konsole|xterm) exec "$terminal" -e "$here/install-wizard.sh" "$@" ;;
            xfce4-terminal) exec "$terminal" -x "$here/install-wizard.sh" "$@" ;;
            *) exec "$terminal" -- "$here/install-wizard.sh" "$@" ;;
        esac
    done
fi
status=0
if ! command -v python3 >/dev/null || ! python3 -c 'import sys; raise SystemExit(sys.version_info < (3, 11))'; then
    echo 'Python 3.11 or newer is required.' >&2
    status=1
else
    python3 "$here/tools/wizard.py" "$@" || status=$?
fi
if [[ -t 0 && -n ${STREAMDECK_WIZARD_TERMINAL:-} ]]; then
    read -r -p 'Press Enter to close this window. ' _ || true
fi
exit "$status"
