"""Small EDSP scenarios to test downgrade policy without touching package state."""
import importlib.machinery
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest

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


class NativeInstall(unittest.TestCase):
    def test_default_install_routes_both_upgrade_commands(self):
        """Exercise real APT against a staged install and one dummy package."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(['make', '-s', 'install', f'DESTDIR={root}'],
                           env=dict(os.environ, MAKEFLAGS=''), check=True)
            adapter = root / 'usr/lib/apt/solvers/selective-upgrade'
            self.assertTrue((root / 'etc/apt/apt.conf.d/90selective-upgrade').is_file())
            self.assertFalse((root / 'etc/systemd').exists())
            # Record APT's request before passing it to the installed adapter.
            adapter.rename(adapter.with_suffix('.real'))
            adapter.write_text('#!/bin/sh\ncat > "$0.request"\n'
                               'exec "$0.real" < "$0.request"\n')
            adapter.chmod(0o755)
            (root / 'etc/apt/sources.list').touch()
            (root / 'etc/apt/sources.list.d').mkdir()
            (root / 'status').write_text(
                'Package: demo\nStatus: install ok installed\nArchitecture: all\n'
                'Version: 1\nDescription: Test application\n\n')
            config = root / 'apt.conf'
            config.write_text(f'''Dir::Etc "{root}/etc/apt";
Dir::State::status "{root}/status";
Dir::State::extended_states "{root}/extended_states";
Dir::Cache::pkgcache "";
Dir::Cache::srcpkgcache "";
#clear Dir::Bin::solvers;
Dir::Bin::solvers:: "{adapter.parent}";
''')
            for command in ('upgrade', 'dist-upgrade'):
                with self.subTest(command=command):
                    result = subprocess.run(
                        ['apt', '-s', command], capture_output=True,
                        env=dict(os.environ, APT_CONFIG=str(config)))
                    self.assertEqual(result.returncode, 0, result.stderr)
                    request = adapter.with_suffix('.request')
                    self.assertTrue(request.is_file(), 'APT did not invoke the adapter')
                    header = solver.fields(request.read_bytes().partition(b'\n\n')[0])
                    request.unlink()
                    self.assertEqual(header[b'Upgrade-All'], b'yes')
                    self.assertNotEqual(header.get(b'Forbid-New-Install'), b'yes')
                    self.assertEqual(header.get(b'Forbid-Remove') == b'yes',
                                     command == 'upgrade')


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


class RemovalPolicy(unittest.TestCase):
    def fixture(self, automatic=True, held=False, essential=False, forbid=False):
        header = (b'Request: EDSP 0.5\nArchitecture: amd64\nArchitectures: amd64\n'
                  b'Upgrade-All: yes\nDist-Upgrade: yes\n')
        if forbid:
            header += b'Forbid-Remove: yes\n'
        flags = ['Installed', 'APT-Candidate']
        if automatic:
            flags.append('APT-Automatic')
        if held:
            flags.append('Hold')
        if essential:
            flags.append('Essential')
        stanzas = [
            version('app', '1', 1, 'Installed', archive='testing', pin=100)
            + b'Depends: oldlib\n',
            version('app', '2', 2, 'APT-Candidate', archive='unstable', pin=440)
            + b'Depends: newlib\n',
            version('oldlib', '1', 3, *flags, archive='testing', pin=100),
            version('newlib', '1', 4, 'APT-Candidate', archive='unstable', pin=440)
            + b'Conflicts: oldlib\n',
        ]
        return header + b'\n' + b'\n'.join(stanzas) + b'\n'

    def test_only_automatic_removals_allowed(self):
        valid = solver.Scenario(self.fixture())
        self.assertTrue(valid.valid_removals(b'Remove: 3\n\n'))
        self.assertFalse(valid.valid_removals(b'Remove: 1\n\n'))
        self.assertFalse(valid.valid_removals(b'Remove: 999\n\n'))
        self.assertFalse(valid.valid_removals(b'Remove: invalid\n\n'))
        for options in ({'automatic': False}, {'held': True}, {'essential': True},
                        {'forbid': True}):
            with self.subTest(options=options):
                s = solver.Scenario(self.fixture(**options))
                self.assertFalse(s.valid_removals(b'Remove: 3\n\n'))

    def test_stock_solver_replaces_automatic_dependency(self):
        result = subprocess.run(['./selective-upgrade-solver'],
                                input=self.fixture(), capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'Install: 2\n', result.stdout)
        self.assertIn(b'Remove: 3\n', result.stdout)
        self.assertIn(b'Install: 4\n', result.stdout)

    def test_stock_solver_respects_manual_held_and_no_remove(self):
        for options in ({'automatic': False}, {'held': True}, {'essential': True},
                        {'forbid': True}):
            with self.subTest(options=options):
                result = subprocess.run(['./selective-upgrade-solver'],
                    input=self.fixture(**options), capture_output=True)
                self.assertNotIn(b'Remove: 3\n', result.stdout)
                self.assertNotIn(b'Install: 2\n', result.stdout)

    def test_helper_removal_policy(self):
        p = SimpleNamespace(is_installed=True, is_auto_installed=True,
                            essential=False, name='oldlib', fullname='oldlib:amd64')
        self.assertTrue(helper.permitted_removal(p, set()))
        self.assertFalse(helper.permitted_removal(p, {'oldlib'}))
        self.assertFalse(helper.permitted_removal(p, {'oldlib:amd64'}))
        p.is_auto_installed = False
        self.assertFalse(helper.permitted_removal(p, set()))
        p.is_auto_installed = True
        p.essential = True
        self.assertFalse(helper.permitted_removal(p, set()))


if __name__ == '__main__':
    unittest.main()
