# apt-selective-upgrade
Bart Massey and Codex

This software allows you to easily keep Debian testing and
unstable packages up-to-date on a stable-first system
without upgrading the entire system to those releases.

On a mixed-release system, APT can hold back an installed
package's upgrade because its newer dependencies conflict
with the current pinning policy.  Selective upgrade relaxes
dependency pinning for upgrade transactions while still
preferring your configured package priorities.

## Design

See [`DESIGN.md`](DESIGN.md) for a full design
explanation. To summarize:

- **Upgrade selection:** Use APT's existing candidates and
  repository priorities, normally favoring stable and its
  security updates. Relax dependency pinning to resolve
  upgrades that would otherwise be held back; do not promote
  testing or unstable across the system by changing global
  pins.

- **Manually installed packages:** Interactive selective
  upgrades and their fallback preserve manual packages.
  Scheduled upgrades can transfer a manual mark to a
  verified successor. Once stable offers the installed
  version or a newer one, follow stable for subsequent
  upgrades, even if testing or unstable offers a newer
  version. No reinstall is needed when the same version
  reaches stable. Until then, follow the configured APT
  candidate policy.

- **Automatically installed packages:** Permit upgrades,
  compatible downgrades and removals when needed for
  dependency resolution, while retaining normal
  candidate-based upgrades. Held packages remain unchanged;
  essential packages cannot be removed.

- **Transaction boundaries:** The selective pass permits
  necessary new dependencies and excludes optional
  recommendations. It respects APT's no-removal mode:
  ordinary `upgrade` does not remove packages, while
  `dist-upgrade` and `full-upgrade` can replace automatic
  dependencies. The tool does not request
  a separate autoremove cleanup.  If selective resolution
  fails, native APT falls back to its ordinary solver with
  manual-package and held-package protections retained.

## Automatic stable preferences (default on)

Installation and successful APT index refreshes publish
package-specific stable preferences when ordinary APT and
the solver disagree. This affects listings, ordinary installs
and other APT clients. The generator skips held and automatic
packages and respects matching administrator pins. It writes
only `/etc/apt/preferences.d/90-selective-stable`. Explicit
`apt install PACKAGE/testing` requests remain available.

To opt out, put `APT::Selective-Upgrade::Generate-Pins "false";`
in `/etc/apt/apt.conf.d/99selective-local`. After installation,
run `sudo /usr/local/libexec/apt-selective-pins --apply` to
clear generated pins immediately. Selective upgrades continue.
See [installation instructions](INSTALL.md#opt-out-or-re-enable)
for previews, re-enabling and removal.

## Installation

The default install enables the selective solver system-wide
for `apt upgrade` and `apt dist-upgrade`. Preview both commands
without changing any packages.

```sh
sudo make install
apt -s upgrade
apt -s dist-upgrade
```

This also covers `apt full-upgrade` and the corresponding
`apt-get` commands. Explicit installs and removals use APT's
stock solver. The default install leaves scheduling alone.

The default install also corrects unused dependency checks
in Debian's unattended-upgrades when the selective solver
is active. See [unattended cleanup](DESIGN.md#unattended-cleanup).

Use `make install-helper` to add a command-line frontend for
previews and named upgrades. It uses the installed plugin.

## Scheduled upgrades

The scheduled runner allows a removal only as part of a
verified replacement. It recognizes explicit renames,
single-dependency transitional packages and versioned library
changes where the installed consumers migrate together.
Ambiguous proposals trigger a retry without removals.
Holds, essential and protected packages stay protected.
No automatic cleanup, downgrades or reboots are requested.

Preview with `apt-selective-upgrade --unattended-preview`.
See the [replacement policy](DESIGN.md#scheduled-replacement-policy)
for matching rules, manual marks, logging and limitations.

An optional systemd timer runs APT through the same solver
daily at 07:30 or Sundays at 04:00 local time. It considers
all configured sources, including third-party repositories.
It leaves Debian's own unattended updates independent.

See [`INSTALL.md`](INSTALL.md) for schedule selection,
migration, preview and removal instructions.

Requires Debian with APT 3.x, `apt-utils`, system Python 3
and `python3-apt`. Tested on APT 3.0.4 and 3.3.9.

## Caveats

This is a dependency-resolution tool, not a security-update
policy: a compatible lower version is not necessarily free
of known vulnerabilities, and pinning can delay newer
testing or unstable fixes.

## Documentation

- [DESIGN.md](DESIGN.md) — resolver behavior, example pinning, and limitations.

- [INSTALL.md](INSTALL.md) — suggested pinning,
  installation, usage, unattended upgrades, removal and
  development.

## License

This work is made available under the "MIT License". See the
file `LICENSE.txt` in this distribution for license terms.
