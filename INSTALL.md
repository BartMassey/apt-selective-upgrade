# Installation and usage

## Requirements

- Debian with APT 3.x and its solver 3.0 (tested on APT 3.3.7).
- System Python 3 and `python3-apt`.
- Make, for the installation targets.
- For automatic upgrades: `systemd` and `unattended-upgrades`.

The project does not add repositories or change APT preferences. Set up
your sources and pins before using it.

## Suggested pinning

For a stable-first mixed Debian system, enable the stable, stable-security,
stable-updates, testing and unstable repositories in your APT sources.
Keep stable and its security updates at higher priorities than testing and
unstable. For example, create `/etc/apt/preferences.d/10-stable-first`
with the following preferences (merge them into existing pins if needed):

```text
Package: *
Pin: release o=Debian,a=stable-security
Pin-Priority: 990

Package: *
Pin: release o=Debian,a=stable-updates
Pin-Priority: 990

Package: *
Pin: release o=Debian,a=stable
Pin-Priority: 950

Package: *
Pin: release o=Debian,a=testing
Pin-Priority: 450

Package: *
Pin: release o=Debian,a=unstable
Pin-Priority: 440

Package: *
Pin: release o=Debian,a=experimental
Pin-Priority: -1
```

These priorities prefer stable for new installations and ordinary upgrades,
without forcing a downgrade just because stable has an older version.
Testing is preferred to unstable in this example to limit churn. If you
want a particular non-stable package to follow unstable instead, give
that package a higher unstable priority while keeping it below stable:

```text
Package: PACKAGE
Pin: release o=Debian,a=unstable
Pin-Priority: 460
```

Replace `PACKAGE` with the package name. Favoring unstable globally instead
would change the candidate policy for automatic dependencies as well as
manually installed packages. The plugin does not do that automatically.

For manually installed packages, stable tracking takes effect when the
installed version or a newer version is available in stable, regardless
of a newer testing or unstable candidate. APT's ordinary candidate policy
still applies to other packages, with relaxed dependency resolution during
the selective pass.

Inspect the resulting policy before applying upgrades:

```sh
sudo apt update
apt-cache policy
apt-cache policy PACKAGE
apt-get -s upgrade
```

Use release names or codenames in your sources according to whether you
want to follow Debian's moving stable/testing suites or a particular release.
The policy identifies stable by the archive (suite) reported by APT.

See [DESIGN.md](DESIGN.md) for details of the resolver and its limitations.

## Install

The default install enables the native APT solver on this host.
From the source checkout, install it and preview both modes.

```sh
sudo make install
apt -s upgrade
apt -s dist-upgrade
```

`sudo make install-solver` remains an equivalent command.
The installation leaves existing timers and pins untouched.
To check the active solver, run the following command and
look for `Solver='selective-upgrade'`.

```sh
apt-config shell Solver APT::Solver
```

`apt upgrade` and `apt dist-upgrade` now use the selective
solver automatically, as do `apt full-upgrade` and the
corresponding `apt-get` commands. The adapter passes explicit
install and remove requests through to APT's stock solver.

### Optional: unattended upgrades

If the machine already uses Debian's unattended-upgrades service and timer,
install the additional daily pass:

```sh
sudo make install-unattended
sudo systemctl daemon-reload
systemctl is-enabled apt-daily-upgrade.timer
systemctl list-timers apt-daily-upgrade.timer
/usr/local/libexec/apt-selective-upgrade --unattended-preview
```

This runs after the existing daily service completes. It adds updates for
installed Debian testing/unstable candidates, including unstable candidates
that unattended-upgrades might not normally allow. It does not replace the
existing stable-security upgrade pass or modify its origin allowlist.

To install both integrations at once:

```sh
sudo make install-system
sudo systemctl daemon-reload
```

Installing either integration does not immediately run an upgrade or enable
an otherwise-disabled timer.

### Optional: standalone helper

Use `make install-helper` for the user-local installation
previously provided by `make install`. This leaves system-wide
APT settings unchanged.

```sh
make install-helper
~/.local/bin/apt-selective-upgrade
```

If `~/.local/bin` is on your PATH:

```sh
apt-selective-upgrade                 # preview all testing/unstable candidates
apt-selective-upgrade firefox         # preview one installed package
apt-selective-upgrade --apply         # preview, then request APT confirmation
```

An optional Bash shortcut, `apt selective-upgrade`, is available by sourcing
`~/.local/share/apt-selective-upgrade/bash-integration.sh` in your Bash
startup file. The native solver integration does not require this shortcut.

## Reviewing upgrades

Use APT's simulation or the standalone helper to review the proposed
transaction. The selective pass does not install optional recommendations
or request an unrelated autoremove cleanup.

Ordinary `apt upgrade` respects APT's no-removal mode. To resolve package
transitions that require replacing an automatic dependency, preview
`apt -s dist-upgrade`, then use `sudo apt dist-upgrade` if
appropriate.
The standalone and unattended helper also permit automatic dependency
removals. Manual, held, and essential packages cannot be removed by
selective upgrades or the native upgrade fallback.

Downgrades are permitted only for packages marked automatic by APT.
A manually installed package returns to the stable upgrade track once its
installed version or a newer one is available in stable.
To inspect those marks or protect a particular package:

```sh
apt-mark showmanual
apt-mark showauto
sudo apt-mark manual PACKAGE
```

## Remove the integration

Run `sudo make uninstall` to undo the default install.
This is equivalent to `sudo make uninstall-solver`. If you
also installed the optional daily pass, remove it separately.

```sh
sudo make uninstall-unattended
sudo systemctl daemon-reload
```

Alternatively, `sudo make uninstall-system` removes both. Existing package
sources, preferences, installed packages, and the ordinary unattended-upgrade
timer are left unchanged.

## Development

```sh
make check                            # unit tests and CLI/shell checks
./apt-selective-upgrade                # preview on the local package database
./apt-selective-upgrade --unattended-preview
```

Use `make link` instead of `make install-helper` to link the
user-local helper to the checkout during development.
Re-run the system installation targets after changing a
system-installed script.

See [DESIGN.md](DESIGN.md) for resolver details, examples, and limitations.
