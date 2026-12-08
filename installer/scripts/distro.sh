# Shared, read-only distribution detection. Source this file: it only defines functions.
# Fedora (and Fedora-like) systems use RPM/DNF; Arch Linux, CachyOS and other
# Arch-like systems use pacman. Anything else is reported as unsupported.

package_family() {
    local file=${STREAMDECK_OS_RELEASE:-/etc/os-release} key value id='' like=''
    if [[ ! -r $file ]]; then
        printf 'unknown\n'
        return
    fi
    while IFS='=' read -r key value; do
        value=${value#[\"\']}
        value=${value%[\"\']}
        case $key in
            ID) id=$value ;;
            ID_LIKE) like=$value ;;
        esac
    done < "$file"
    case " $id $like " in
        *' fedora '*) printf 'rpm\n' ;;
        *' arch '*) printf 'pacman\n' ;;
        *) printf 'unknown\n' ;;
    esac
}

package_owner() {
    case $(package_family) in
        rpm) rpm -qf "$1" ;;
        pacman) pacman -Qo "$1" ;;
        *) printf 'Package owner not queried (unsupported package manager): %s\n' "$1" ;;
    esac
}
