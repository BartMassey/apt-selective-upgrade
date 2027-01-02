# Installation and usage

## Requirements

- Debian with APT 3.x and its solver 3.0 (tested on APT 3.3.7).
- System Python 3, `python3-apt` and `apt-utils` (solver3).
- Make, for the installation targets.
- For scheduled upgrades, install systemd. Debian’s own
  unattended-upgrades service is optional.

Set up sources and site preferences before installation.
The project adds no repositories. Automatic package-specific
stable preferences are enabled by default. See the
[opt-out](#opt-out-or-re-enable) before installing.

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
Existing timers and administrator preference files stay intact.
To check the active solver, run the following command and
look for `Solver='selective-upgrade'`.

```sh
apt-config shell Solver APT::Solver
```

`apt upgrade` and `apt dist-upgrade` now use the selective
solver automatically, as do `apt full-upgrade` and the
corresponding `apt-get` commands. The adapter passes explicit
install and remove requests through to APT's stock solver.

### Debian unattended-upgrades

The solver installation includes a cleanup plugin at
`/etc/unattended-upgrades/plugins/apt_selective_gc.py`.
It does not install or enable unattended-upgrades. When
Debian's job runs with the selective solver, the plugin
recalculates unused packages before each cleanup snapshot.
Existing cleanup preferences and schedules remain in effect.

The plugin relies on the private `get_auto_removable`
function in unattended-upgrades 2.12 and 2.14. Recheck
compatibility after upgrading unattended-upgrades. On a
host with that service installed, run the following and
look for `Selective APT refreshed cleanup marks` in the
debug output, even when no upgrades are available.

```sh
sudo unattended-upgrade --dry-run --debug
```

### Automatic stable preferences (default on)

A live install and APT's successful index refresh hook run
`/usr/local/libexec/apt-selective-pins --apply` or its hook
equivalent. The generator owns one optional file,
`/etc/apt/preferences.d/90-selective-stable`. An empty result
removes that file. Staged installs with `DESTDIR` leave the
first refresh to the target host.

The generator considers installed, manually selected, unheld
packages. When Debian stable, stable-security or stable-updates
offers an eligible version at least as new as the installed
one, the solver prefers that track. If APT already agrees, no
extra pin is needed. Otherwise the generator tries to make
ordinary APT use the same candidate. It skips packages with
matching specific administrator pins. It never sets dpkg
holds. See [DESIGN.md](DESIGN.md) for priority limits.

The generated preferences affect package listings, ordinary
installs and other APT clients system-wide. Explicit requests
such as `apt install PACKAGE/testing` still select that release
when dependencies allow. Solver simulations never write pins.
After changing package marks, releases or administrator pins,
refresh immediately or wait for the next index update.

```sh
/usr/local/libexec/apt-selective-pins         # preview
sudo /usr/local/libexec/apt-selective-pins --apply
apt-cache policy PACKAGE
```

#### Opt out or re-enable

To keep selective upgrades without publishing preferences,
create `/etc/apt/apt.conf.d/99selective-local` with this line.
You can do this before installation.

```text
APT::Selective-Upgrade::Generate-Pins "false";
```

Run `sudo /usr/local/libexec/apt-selective-pins --apply`
to remove generated pins now, or wait for the next successful
index refresh. Remove that line and repeat the command to
re-enable generation. Use persistent configuration because
the hook runs in a separate process and does not inherit
one-off APT command-line settings.

Keep local pins in a separate file. Changes to the generated
file stop refresh and uninstall for review. Move any local
rules to their own file and move the edited file out of
`preferences.d` before retrying.

### Optional scheduled upgrades

Choose one schedule. Both commands install the solver, its
scheduled profile and a separate systemd service and timer.
They leave Debian's unattended-upgrades settings intact.

| Local time | Command |
| --- | --- |
| Daily at 07:30 | `sudo make install-unattended` |
| Sunday at 04:00 | `sudo make install-unattended SCHEDULE=weekly` |

Preview the plan with current package indexes, then enable the
timer. Only the timer starts immediately.

```sh
./apt-selective-upgrade --unattended-preview
sudo systemctl daemon-reload
sudo systemctl enable --now apt-selective-upgrade.timer
systemctl list-timers apt-selective-upgrade.timer
```

To change schedules, repeat the chosen install command, reload
systemd and restart `apt-selective-upgrade.timer`. For other
times, use `sudo systemctl edit apt-selective-upgrade.timer`.
Clear the inherited calendar before adding a replacement.

```ini
[Timer]
OnCalendar=
OnCalendar=Sat *-*-* 05:00:00
```

The service refreshes the package lists before each upgrade.
A failed refresh stops that run. Both presets skip missed runs
when the machine is powered off. Check the latest result with
`journalctl -u apt-selective-upgrade.service`.

The scheduled job considers **all configured APT sources**,
including third-party repositories. Debian's unattended-upgrades
origin filters only govern Debian's own job. Review your pins
and the simulation before enabling the timer. The job allows new
dependencies and [verified replacements](DESIGN.md#scheduled-replacement-policy).
It rejects held-package changes and unattended downgrades. It uses dpkg's default conffile
decision and keeps the existing file when there is no default.
It never requests a reboot.

#### Migrating an old daily installation

`install-unattended` and its alias `install-system` remove the
old, unmodified `selective-upgrades.conf` service hook. A local
edit stops installation for review. Reload systemd so the old
hook no longer runs. The new timer needs explicit activation.
Debian's daily service keeps its own timer and policy.

The installer updates `/usr/local/libexec/apt-selective-upgrade`
for existing scripts and previews. The service runs the guarded
nightly transaction through Python APT. Refresh copied user helpers with `make install-helper`.
Linked helpers follow the checkout.

### Optional command-line helper

Install the native solver first. The helper uses that solver
for previews, named packages and interactive upgrades.

```sh
make install-helper
~/.local/bin/apt-selective-upgrade
```

With `~/.local/bin` on your PATH, try these examples.

```sh
apt-selective-upgrade                 # preview all candidates
apt-selective-upgrade firefox         # preview one package
apt-selective-upgrade --apply firefox # preview, then confirm
apt-selective-upgrade --unattended-preview
```

A named request may bring in dependencies. If the requested
candidate conflicts with a protected package, the command
fails without trying unrelated upgrades. The compatibility
option `--unattended` runs the scheduled upgrade as root with
the existing indexes. The service uses the same runner.
The profile alone retains conservative defaults. Use the
runner for the full replacement policy.

For a guarded trial, pass one `--expect NAME:ARCH=VERSION`
argument per planned change to
`/usr/local/libexec/apt-selective-nightly`. Use `remove`
as the version for a removal. If the complete plan differs,
the command stops before installation. Add `--apply` as root
only after reviewing the preview.

For the optional Bash shortcut `apt selective-upgrade`, source
`~/.local/share/apt-selective-upgrade/bash-integration.sh`
from your Bash startup file.

## Reviewing upgrades

Use APT's simulation or the standalone helper to review the proposed
transaction. The selective pass does not install optional recommendations
or request an unrelated autoremove cleanup.

Ordinary `apt upgrade` respects APT's no-removal mode. To resolve package
transitions that require replacing an automatic dependency, preview
`apt -s dist-upgrade`, then use `sudo apt dist-upgrade` if
appropriate.
Named helper requests forbid removals. The separate scheduled
runner checks every removal for a verified successor.
Manual, held and essential packages remain protected even in
the native upgrade fallback.

Interactive downgrades are limited to automatic packages.
A manually installed package returns to the stable upgrade track once its
installed version or a newer one is available in stable.
To inspect those marks or protect a particular package:

```sh
apt-mark showmanual
apt-mark showauto
sudo apt-mark manual PACKAGE
```

## Remove the integration

If the timer is installed, disable it before removing its
service. Leave the native solver in place for interactive use
by running only this sequence.

```sh
sudo systemctl disable --now apt-selective-upgrade.timer
sudo make uninstall-unattended
sudo systemctl daemon-reload
```

Run `sudo make uninstall` to remove the solver and profile.
After disabling the timer, `sudo make uninstall-system` can
remove both integrations together. Reload systemd afterward.
Removing the solver also removes its generated preferences,
update hook, generator and unattended cleanup plugin.
Debian's timers, administrator pins and local opt-out
settings remain in place.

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
