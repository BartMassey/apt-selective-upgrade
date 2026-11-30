"""Small EDSP scenarios to test downgrade policy without touching package state."""
import importlib.machinery
import importlib.util
import unittest

import apt_pkg

loader = importlib.machinery.SourceFileLoader('selective_solver', 'selective-upgrade-solver')
spec = importlib.util.spec_from_loader(loader.name, loader)
solver = importlib.util.module_from_spec(spec)
loader.exec_module(solver)
apt_pkg.init()


def version(name, version, identifier, *flags):
    return ('Package: ' + name + '\nArchitecture: amd64\nVersion: ' + version
            + '\nAPT-ID: ' + str(identifier) + '\n'
            + ''.join(flag + ': yes\n' for flag in flags)).encode()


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


if __name__ == '__main__':
    unittest.main()
