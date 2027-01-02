"""Refresh Debian unattended-upgrades' unused package sets under selective APT.

With an external solver, treat is_auto_removable as unreliable on a
freshly opened cache. In APT 3.0.4 and 3.3.9, MarkRequired skips the
dependency walk for external solver names, but Sweep still runs. Even
the running kernel can appear unused. When APT reads an EDSP response,
it resets the garbage flags and sets them from the solver's Autoremove
stanzas. Those flags describe possible cleanup, not a deletion request.

Debian's unattended-upgrades can read the cache before any solver
response and again after reopening it. It compares the two snapshots
to find newly unused packages. Stale flags can make a newly installed
kernel dependency look like an orphan.

Refresh both snapshots using libapt's own dependency and kernel rules.
The temporary 3.0 setting lasts only through mark and sweep. We restore
the selective solver before returning control to unattended-upgrades.
"""

import __main__
from functools import wraps
import logging

import apt_pkg


def refresh_marks(cache):
    """Run libapt's mark and sweep without requesting a dependency solution."""
    solver = apt_pkg.config.find('APT::Solver')
    if solver != 'selective-upgrade':
        return
    try:
        # Ending an action group recomputes the current cache's garbage
        # flags. External solver names skip the mark phase in libapt 3.
        apt_pkg.config.set('APT::Solver', '3.0')
        with cache.actiongroup():
            pass
    finally:
        apt_pkg.config.set('APT::Solver', solver)
    logging.debug('Selective APT refreshed cleanup marks')


class UnattendedUpgradesPluginSelectiveGC:
    """Wrap the one reader used for both pre- and post-install snapshots."""

    def __init__(self):
        if apt_pkg.config.find('APT::Solver') != 'selective-upgrade':
            return
        # Debian loads plugin classes before opening the cache. Its public
        # postrun callback would be too late for cleanup decisions.
        reader = __main__.get_auto_removable
        if getattr(reader, '_selective_gc', False):
            return

        @wraps(reader)
        def snapshot(cache):
            refresh_marks(cache)
            return reader(cache)

        snapshot._selective_gc = True
        __main__.get_auto_removable = snapshot
