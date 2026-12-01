# Installation and usage

## Requirements

- Debian with APT 3.x and its solver 3.0 (tested on APT 3.3.7).
- System Python 3 and `python3-apt`.
- Make, for the installation targets.
- For automatic upgrades: systemd and `unattended-upgrades`.

The project does not add repositories or change APT preferences. Set up
your sources and pins before using it. See
[the design and example pinning configuration](DESIGN.md).

## Install

Install the native APT integration from the source checkout:

```sh
sudo make install-solver
```

Preview the result, then upgrade normally:

```sh
sudo apt update
apt-get -s upgrade
sudo apt upgrade
```

Both `apt upgrade` and `apt-get dist-upgrade` use the adapter automatically.
Ordinary explicit install and remove requests are delegated to APT's stock
solver; they are not selective-upgrade operations.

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

Use the helper without installing a system-wide solver:

```sh
make install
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
or remove packages. If native resolution falls back to ordinary full-upgrade,
APT may still propose removals; review its final confirmation.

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

From the source checkout, remove one or both integrations:

```sh
sudo make uninstall-solver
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

Use `make link` instead of `make install` to link the user-local helper to
the checkout during development. Re-run the system installation targets
after changing a system-installed script.

See [DESIGN.md](DESIGN.md) for resolver details, examples, and limitations.
