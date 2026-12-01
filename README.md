# apt-selective-upgrade

Keep Debian testing and unstable packages up to date on a stable-first
system without upgrading the entire system to those releases.

On a mixed-release system, APT can hold back an installed package's upgrade
because its newer dependencies conflict with the current pinning policy.
**apt-selective-upgrade** relaxes dependency pinning for upgrade transactions
while still preferring your configured package priorities.

## Design

- **Upgrade selection:** Use APT's existing candidates and repository
  priorities, normally favoring stable and its security updates. Relax
  dependency pinning to resolve upgrades that would otherwise be held back;
  do not promote testing or unstable across the system by changing global pins.
- **Manually installed packages:** Never remove or downgrade them during
  selective upgrades or their ordinary-solver fallback. Once the installed version or a newer version is available in
  stable, follow stable for subsequent upgrades, even if testing or unstable
  offers a newer version. No reinstall is needed when the same version
  reaches stable. Until then, follow the configured APT candidate policy.
- **Automatically installed packages:** Permit upgrades, compatible
  downgrades and removals when needed for dependency resolution, while
  retaining normal candidate-based upgrades. Held packages remain unchanged;
  essential packages cannot be removed.
- **Transaction boundaries:** The selective pass permits necessary new
  dependencies and excludes optional recommendations. It respects APT's
  no-removal mode: ordinary `upgrade` does not remove packages, while
  `full-upgrade` and the standalone/unattended helper can replace automatic
  dependencies. The tool does not request a separate autoremove cleanup.
  If selective resolution fails, native APT falls back to its ordinary
  solver with manual-package and held-package protections retained.

The policy applies to normal `apt upgrade` and `apt-get dist-upgrade`.
An optional unattended-upgrade pass and standalone preview helper are
also available. Explicit install and remove commands retain stock APT
behavior.

Requires Debian with APT 3.x (tested on 3.3.7), system Python 3 and
`python3-apt`. No repositories or pins are installed automatically.

This is a dependency-resolution tool, not a security-update policy: a
compatible lower version is not necessarily free of known vulnerabilities,
and pinning can delay newer testing or unstable fixes.

## Documentation

- [INSTALL.md](INSTALL.md) — suggested pinning, installation, usage, unattended upgrades, removal and development.
- [DESIGN.md](DESIGN.md) — resolver behavior, example pinning, and limitations.
