# apt-selective-upgrade

Keep Debian testing and unstable packages up to date on a stable-first
system without upgrading the entire system to those releases.

On a mixed-release system, APT can hold back an installed package's upgrade
because its newer dependencies conflict with the current pinning policy.
**apt-selective-upgrade** relaxes dependency pinning for upgrade transactions
while still preferring your configured package priorities.

## Features

- Native integration with `apt upgrade` and `apt-get dist-upgrade`.
- Optional daily unattended upgrades and a standalone preview helper.
- Installs required dependencies without changing repository preferences.
- Protects manually installed packages against downgrades and respects holds.
- Tracks stable once a manually installed version is available there.
- Permits compatible downgrades of automatically installed dependencies.
- Avoids removals in the selective pass; ordinary full-upgrade fallback
  retains APT's usual removal behavior.

Requires Debian with APT 3.x (tested on 3.3.7), system Python 3 and
`python3-apt`. No repositories or pins are installed automatically.

This is a dependency-resolution tool, not a security-update policy: a
compatible lower version is not necessarily free of known vulnerabilities,
and pinning can delay newer testing or unstable fixes.

## Documentation

- [INSTALL.md](INSTALL.md) — installation, usage, unattended upgrades, removal and development.
- [DESIGN.md](DESIGN.md) — resolver behavior, example pinning, and limitations.
