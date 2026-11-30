# Optional Bash integration. Ordinary commands use the system APT.
apt() {
    if [ "${1-}" = selective-upgrade ]; then
        shift
        "${APT_SELECTIVE_UPGRADE_BIN:-$HOME/.local/bin/apt-selective-upgrade}" "$@"
    else
        /usr/bin/apt "$@"
    fi
}
