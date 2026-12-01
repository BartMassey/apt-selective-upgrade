# Design and configuration

## Example: stable-first pinning

The tool works with existing APT sources and preferences. For example, a
mixed Debian system may have priorities like these:

| Archive | Example priority |
| --- | ---: |
| stable-security | 990 |
| stable-updates | 990 |
| stable | 950 |
| testing | 450 |
| unstable | 440 |
| experimental | -1 |

(These are illustrative, not installed by this project. Configure pins and
sources to suit the host.) Priorities below 1000 prevent APT's ordinary
candidate policy from automatically choosing downgrades; selective
resolution may still use compatible older versions for dependencies marked
automatic. An installed version's original archive is not always available
in today's repository indexes, so the tool selects upgrade candidates from
the current APT policy rather than attempting to reconstruct provenance.

## Returning manually installed packages to stable

If an installed manual package's current version (or a newer version) is
available from Debian stable, stable-updates, or stable-security with a
positive pin priority, the selective upgrade policy follows stable for
that package. The already-installed version need not be reinstalled:
Debian package state records versions, not the archive from which they
were installed. Future upgrades select an eligible stable version using
the existing priorities. A lower stable version does not trigger a manual
downgrade. The native solver filters non-stable alternatives for tracked
manual packages in upgrade requests, including fallback attempts.
The standalone and unattended helper imposes equivalent version
constraints in the transaction. Explicit ordinary install/remove requests
still delegate to stock APT, so users may intentionally change tracks.

Other packages continue to follow the existing candidate policy. This
rule does not globally prefer unstable over testing, alter repository
pins, or proactively downgrade manual packages.

## Native solver integration

APT's external dependency solver protocol (EDSP) provides the package
universe, candidate versions, installed state, automatic marks, holds and
operation flags to an external solver.

The adapter uses APT's own solver 3.0, not an independent dependency solver.
It handles plain upgrade requests that permit new packages and have no
explicit install or remove requests. It adds existing upgrade candidates to
the request and relaxes strict pinning for the selective trial. It filters
lower versions of manually installed packages and alternate versions of
held packages out of the scenario. It disables removal of manual
packages in the solver and checks every proposed removal against the
installed automatic marks, holds and essential flags. Automatic dependency
removals are allowed only when the frontend permits them; ordinary
`upgrade` and explicit `--no-remove` retain their no-removal semantics.

If the trial fails, a second trial forbids all downgrades; if that fails,
the original upgrade request goes to the stock solver with downgrade
alternatives excluded. The fallback is subject to the same removal
checks, so a full-upgrade cannot silently remove a manual, held or
essential package. Explicit ordinary install/remove requests remain
stock APT operations.

The configuration also sets `APT::Get::Upgrade-Allow-New` so that
`apt-get upgrade` permits new dependencies in the same way as `apt upgrade`.

### APT 3.3 compatibility detail

The stock EDSP solution writer in the tested APT version does not emit
downgrade rows, although its solver selects compatible lower versions.
The adapter reconstructs those rows from the solver's decision trace only
when the trace contains no backtracking, selects unambiguous versions, and
agrees with the package IDs and every reported change. Missing rows must
represent permitted automatic dependency downgrades. If verification fails
or the trace format changes, it retries without downgrades. The APT frontend
validates the completed solution.

See [APT's EDSP protocol specification](https://github.com/Debian/apt/blob/main/doc/external-dependency-solver-protocol.md).

## Standalone and unattended mode

The standalone helper uses `python3-apt` to identify installed packages
with newer Debian testing/unstable candidates. An explicit package list
instead restricts the target set to these installed, upgradable packages.
APT's current pins select the target versions.

The helper invokes `apt-get satisfy` with exact target versions, rather
than `apt-get install`, to avoid marking upgrade targets as manual merely
because they were named as targets. Additional constraints keep manual
packages at least as new as their installed versions and held packages at
their exact installed versions. Manual and essential packages are
constrained to remain installed. The solver may replace automatic
dependencies; the plan is simulated and checked for protected removals
and downgrades before installation. The helper explicitly disables
separate automatic removal of unused packages.

Unattended-upgrades uses Python APT internally rather than
EDSP. The optional `systemd` drop-in therefore runs the
standalone helper after the ordinary daily upgrade
service. It uses noninteractive APT, permits verified
automatic dependency removals and downgrades, forbids
removals of manual, held or essential packages and changes
to held packages, and keeps existing configuration files in
case of dpkg conffile prompts. It uses the normal APT
authentication and pinning configuration, not the
unattended-upgrades origin allowlist.

## Limitations

- Tested on Debian with APT 3.3.7; the adapter uses
  interfaces and solver diagnostics that may change across
  APT releases.

- The selective pass attempts the full target set
  together. A failed standalone or unattended transaction
  does not automatically search arbitrary smaller
  subsets. Run the helper with explicit package names to
  address smaller groups.

- A package marked automatic can be downgraded even if it is an application,
  and a manually marked library is protected. This is intentional.

- This is not a general release migration or a tool that selects every
  possible version newer than the installed version when that version is
  not the current APT candidate.

- APT's normal stock fallback may leave upgrades outstanding.

- The daily service is subject to the existing timer, service conditions
  and any failures in the ordinary upgrade pass; unattended execution is
  not guaranteed at a particular time.

## Raw APT profile (advanced)

APT can also relax strict pinning directly with the supplied
`selective-upgrade.conf`:

```sh
apt-get -s -c ./selective-upgrade.conf install '?upgradable'
```

This is a diagnostic comparison, not equivalent to the protected helper.
It targets all upgradable packages and can change automatic/manual marks
or propose manual package downgrades. Do not install this profile globally
if you want transaction-specific relaxed pinning.
