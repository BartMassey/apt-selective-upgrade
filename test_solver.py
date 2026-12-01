"""Small EDSP scenarios to test downgrade policy without touching package state."""
import importlib.machinery
import importlib.util
import unittest
from types import SimpleNamespace

import apt_pkg

loader = importlib.machinery.SourceFileLoader('selective_solver', 'selective-upgrade-solver')
spec = importlib.util.spec_from_loader(loader.name, loader)
solver = importlib.util.module_from_spec(spec)
loader.exec_module(solver)
helper_loader = importlib.machinery.SourceFileLoader('selective_helper', 'apt-selective-upgrade')
helper_spec = importlib.util.spec_from_loader(helper_loader.name, helper_loader)
helper = importlib.util.module_from_spec(helper_spec)
helper_loader.exec_module(helper)
apt_pkg.init()


def version(name, version, identifier, *flags, archive=None, pin=450):
    return ('Package: ' + name + '\nArchitecture: amd64\nVersion: ' + version
            + '\nAPT-ID: ' + str(identifier) + '\n'
            + ''.join(flag + ': yes\n' for flag in flags)
            + (f'APT-Release:\n o=Debian,a={archive}\nAPT-Pin: {pin}\n'
               if archive else '')).encode()


def scenario(auto=True, held=False):
    installed_flags = ['Installed']
    if auto:
        installed_flags.append('APT-Automatic')
    if held:
        installed_flags.append('Hold')
    stanzas = [
        version('application', '1', 1, 'Installed'),
        version('application', '2', 2, 'APT-Candidate'),
        version('dependency', '2', 3, *installed_flags),
        version('dependency', '1', 4),
    ]
    return solver.Scenario(b'Request: EDSP 0.5\nArchitecture: amd64\nUpgrade-All: yes\n\n'
                           + b'\n'.join(stanzas) + b'\n')


TRACE = (b'[1] Install:application:amd64=2 (application:amd64)\n'
         b'[2] Install:dependency:amd64=1 (dependency:amd64)\n')
OUTPUT = b'Install: 2\n\n'


class DowngradePolicy(unittest.TestCase):
    def test_auto_dependency_allowed(self):
        s = scenario()
        self.assertIn(b'APT-ID: 4', s.prepare(True))
        self.assertIn(b'Install: 4', s.complete_solution(OUTPUT, TRACE))

    def test_manual_dependency_protected(self):
        s = scenario(auto=False)
        self.assertNotIn(b'APT-ID: 4', s.prepare(True))
        self.assertIsNone(s.complete_solution(OUTPUT, TRACE))

    def test_held_dependency_protected(self):
        s = scenario(held=True)
        self.assertNotIn(b'APT-ID: 4', s.prepare(True))
        self.assertIsNone(s.complete_solution(OUTPUT, TRACE))

    def test_conservative_retry_protects_every_package(self):
        self.assertNotIn(b'APT-ID: 4', scenario().prepare(False))

    def test_unverified_trace_not_used(self):
        s = scenario()
        self.assertIsNone(s.complete_solution(OUTPUT, TRACE + b'Backtracked to choice 1\n'))
        self.assertIsNone(s.complete_solution(OUTPUT, TRACE + b'[3] Install:dependency:amd64=2 (retry)\n'))
        self.assertIsNone(s.complete_solution(b'', TRACE))
        self.assertIsNone(s.complete_solution(OUTPUT, b''))

    def test_future_stock_solver_reporting_downgrade(self):
        s = scenario()
        full = OUTPUT + b'Install: 4\n\n'
        self.assertEqual(s.complete_solution(full, TRACE), full)


class StableTracking(unittest.TestCase):
    def make(self, stable='2', auto=False, held=False, pin=950):
        flags = ['Installed'] + (['APT-Automatic'] if auto else []) + (['Hold'] if held else [])
        installed = version('application', '2', 1, *flags,
                            archive='stable' if stable == '2' else 'testing',
                            pin=pin if stable == '2' else 450)
        stanzas = [installed, version('application', '4', 2, 'APT-Candidate',
                                     archive='unstable', pin=990)]
        if stable != '2':
            stanzas.append(version('application', stable, 3, archive='stable-security', pin=pin))
        return solver.Scenario(b'Request: EDSP 0.5\nArchitecture: amd64\nUpgrade-All: yes\n\n'
                               + b'\n'.join(stanzas) + b'\n')

    def test_current_version_reaches_stable(self):
        s = self.make()
        self.assertEqual(s.candidates[b'application:amd64'], b'2')
        self.assertFalse(s.targets)
        for selective in (True, False):
            result = s.prepare(True, selective=selective)
            self.assertIn(b'APT-ID: 1', result)
            self.assertIn(b'APT-Candidate: yes', result)
            self.assertNotIn(b'APT-ID: 2', result)

    def test_newer_stable_security_update_is_candidate(self):
        s = self.make(stable='3')
        self.assertEqual(s.targets, {b'application:amd64'})
        self.assertEqual(s.candidates[b'application:amd64'], b'3')
        self.assertIn(b'APT-ID: 3', s.prepare(True))
        self.assertNotIn(b'APT-ID: 2', s.prepare(True))

    def test_older_stable_does_not_trigger_downgrade(self):
        s = self.make(stable='1')
        self.assertFalse(s.stable_tracks)
        self.assertEqual(s.candidates[b'application:amd64'], b'4')
        self.assertNotIn(b'APT-ID: 3', s.prepare(True))

    def test_automatic_packages_keep_existing_policy(self):
        s = self.make(auto=True)
        self.assertFalse(s.stable_tracks)
        self.assertIn(b'APT-ID: 2', s.prepare(True))

    def test_holds_and_negative_pins(self):
        self.assertFalse(self.make(held=True).targets)
        self.assertFalse(self.make(pin=-1).stable_tracks)

    def test_stable_track_rejects_nonstable_solution(self):
        s = self.make(stable='3')
        self.assertIsNone(s.complete_solution(
            b'Install: 2\n\n', b'[1] Install:application:amd64=4 (application:amd64)\n'))



class HelperStableTracking(unittest.TestCase):
    def test_stable_track_and_no_manual_downgrade(self):
        def ver(version, archive, pin=950):
            return SimpleNamespace(version=version, policy_priority=pin,
                origins=[SimpleNamespace(origin='Debian', archive=archive)])
        unstable = ver('4', 'unstable', 990)
        current = ver('2', 'stable')
        old = ver('1', 'stable')
        p = SimpleNamespace(is_installed=True, is_auto_installed=False,
                            installed=current, candidate=unstable,
                            versions=[unstable, current, old])
        self.assertEqual(helper.stable_track(p), [current])
        self.assertIs(helper.selected_version(p, helper.stable_track(p)), current)
        security = ver('3', 'stable-security', 990)
        p.versions.insert(1, security)
        self.assertIs(helper.selected_version(p, helper.stable_track(p)), security)
        p.is_auto_installed = True
        self.assertFalse(helper.stable_track(p))
        self.assertIs(helper.selected_version(p, []), unstable)


if __name__ == '__main__':
    unittest.main()
