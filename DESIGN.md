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
The adapter applies these constraints to scheduled and named
upgrades as well. Explicit install and remove requests use
stock APT, so users can intentionally change tracks.

Other packages continue to follow the existing candidate policy. This
rule leaves global repository priorities in place and avoids
proactive manual downgrades.

## Publishing stable choices

The EDSP adapter is read-only. It can run during simulations
and failed trials, and it sees APT's already-built policy.
A separate helper publishes preferences on live installation
and at `APT::Update::Post-Invoke-Success`. The hook uses the
system's configured indexes, including any retained by APT
on a partial refresh. Changes between refreshes take effect
on the next run. The [opt-out](INSTALL.md#opt-out-or-re-enable)
affects publishing alone.

Each run evaluates the main preferences and a temporary view
of the fragments excluding the generated file. This keeps
the previous run from hiding a disagreement. The generator
compares the ordinary candidate with the solver's stable
choice by priority, then Debian version. An independent APT
policy probe detects existing specific matches, including
source and wildcard rules, before proposing any pins.

For each disagreement, try raising lower, uniformly positive
Debian stable suite priorities to one above the ordinary
candidate's priority. The ceiling is 999. Already higher
security priorities stay higher. Release pins allow future
updates and apply only to the selected binary architecture.
A second policy check must produce the intended candidate.
Ambiguous cases can therefore remain visible to ordinary APT.

Generated rules are grouped by release and priority. Refresh
replaces the file atomically after calculation, or removes it
when empty. A checksum protects local edits during refresh
and uninstall. No other preferences file is written.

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

## Scheduled and targeted upgrades

The systemd service runs `apt-get update` followed by
`apt-get -y -c /etc/apt/apt-selective-upgrade.conf upgrade`.
The profile selects the same external solver as interactive
upgrades. It allows new dependencies and disables removals,
automatic cleanup, held-package changes and unattended
downgrades. APT refuses a transaction that would require
confirmation for a downgrade. The preview uses the same
profile with `-s` and the existing indexes.

Debian's unattended-upgrades program selects packages with
Python APT and commits its own transaction. It does not issue
an EDSP upgrade request. Running a separate service keeps
Debian's source allowlist, schedule and success status
independent. The selective service considers candidates from
all configured sources. It orders itself after Debian's APT
jobs when queued together and waits up to five minutes for the
dpkg lock.

Without package names the optional helper runs a regular
selective upgrade simulation. With names it asks Python APT
for installed, unheld upgrade candidates and gives their
exact versions to `apt-get satisfy`. This preserves automatic
marks. A second solver name, `selective-upgrade-targets`, links
to the same adapter. This distinguishes the helper's synthetic
satisfy package from ordinary install or remove operations.

In targeted mode the adapter applies the same stable-track,
hold and downgrade filters as the conservative fallback.
It preserves the explicit dependencies, forbids removals
and never expands a failed request into a general upgrade.
An unsatisfiable named candidate produces an APT error.
Ordinary `apt install`, `apt remove` and `apt-get satisfy`
continue to use stock resolution.

## Limitations

- Tested on Debian with APT 3.3.7; the adapter uses
  interfaces and solver diagnostics that may change across
  APT releases.

- The selective pass attempts the full target set together.
  On a conflict, the protected fallback can leave a package
  back and upgrade compatible candidates. It does not search
  every possible subset.

- A package marked automatic can be downgraded even if it is an application,
  and a manually marked library is protected. This is intentional.

- This is not a general release migration or a tool that selects every
  possible version newer than the installed version when that version is
  not the current APT candidate.

- APT's normal stock fallback may leave upgrades outstanding.

- Scheduled operations can fail if indexes cannot be refreshed
  or the package manager is busy. Timers skip missed runs
  while powered off.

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
