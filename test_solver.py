"""Small EDSP scenarios to test downgrade policy without touching package state."""
import importlib.machinery
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import apt_pkg

loader = importlib.machinery.SourceFileLoader('selective_solver', 'selective-upgrade-solver')
spec = importlib.util.spec_from_loader(loader.name, loader)
solver = importlib.util.module_from_spec(spec)
loader.exec_module(solver)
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
    """Exercise real APT with a staged plugin and an offline package list."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.systemd = self.root / 'etc/systemd/system'
        self.profile = self.root / 'etc/apt/apt-selective-upgrade.conf'
        self.install('install')

    def install(self, *args, check=True):
        return subprocess.run(['make', '-s', *args, f'DESTDIR={self.root}'],
                              env=dict(os.environ, MAKEFLAGS=''),
                              capture_output=True, check=check)

    def configure_apt(self, blocked=False):
        root = self.root
        # Capture the actual EDSP request before passing it to the adapter.
        adapter = root / 'usr/lib/apt/solvers/selective-upgrade'
        adapter.rename(adapter.with_suffix('.real'))
        adapter.write_text('#!/bin/sh\ncat > "$0.request"\n'
                           'exec "$(dirname "$0")/selective-upgrade.real" < "$0.request"\n')
        adapter.chmod(0o755)
        self.request = adapter.with_suffix('.request')
        (root / 'etc/apt/sources.list').write_text('deb [trusted=yes] file:/packages ./\n')
        (root / 'etc/apt/sources.list.d').mkdir()
        (root / 'lists').mkdir()
        status = packages = ''
        for name in ('demo', 'other'):
            status += (f'Package: {name}\nStatus: install ok installed\n'
                       'Architecture: all\nVersion: 1\nDescription: Test application\n\n')
            packages += (f'Package: {name}\nArchitecture: all\nVersion: 2\n'
                         f'Filename: {name}.deb\nSize: 10\n')
            if blocked and name == 'other':
                packages += 'Depends: unavailable (>= 2)\n'
            packages += 'Description: Test application\n\n'
        (root / 'status').write_text(status)
        (root / 'lists/_packages_._Packages').write_text(packages)
        config = root / 'apt.conf'
        config.write_text(f'''Dir::Etc "{root}/etc/apt";
Dir::State::lists "{root}/lists/";
Dir::State::status "{root}/status";
Dir::State::extended_states "{root}/extended_states";
Dir::Cache::pkgcache "";
Dir::Cache::srcpkgcache "";
#clear Dir::Bin::solvers;
Dir::Bin::solvers:: "{adapter.parent}";
''')
        self.env = dict(os.environ, APT_CONFIG=str(config), LC_ALL='C')

    def simulate(self, *args):
        result = subprocess.run(args, capture_output=True, env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def test_default_install_routes_both_upgrade_commands(self):
        self.assertTrue((self.root / 'etc/apt/apt.conf.d/90selective-upgrade').is_file())
        self.assertFalse(self.systemd.exists())
        self.configure_apt()
        for command in ('upgrade', 'dist-upgrade'):
            with self.subTest(command=command):
                self.simulate('apt', '-s', command)
                self.assertTrue(self.request.is_file(), 'APT did not invoke the adapter')
                header = solver.fields(self.request.read_bytes().partition(b'\n\n')[0])
                self.request.unlink()
                self.assertEqual(header[b'Upgrade-All'], b'yes')
                self.assertNotEqual(header.get(b'Forbid-New-Install'), b'yes')
                self.assertEqual(header.get(b'Forbid-Remove') == b'yes', command == 'upgrade')

    def test_scheduled_upgrade_skips_unsatisfiable_candidate(self):
        self.configure_apt(blocked=True)
        result = self.simulate('apt-get', '-s', '-y', '-c', str(self.profile), 'upgrade')
        self.assertIn(b'falling back', result.stderr)
        self.assertIn(b'Inst demo ', result.stdout)
        self.assertNotIn(b'Inst other ', result.stdout)
        self.assertIn(b'Forbid-Remove: yes', self.request.read_bytes())
        self.assertIn(b'Solver: selective-upgrade\n', self.request.read_bytes())

    def test_helper_limits_targets_and_defaults_to_all(self):
        self.configure_apt()
        result = self.simulate('./apt-selective-upgrade', 'demo')
        self.assertIn(b'Inst demo ', result.stdout)
        self.assertNotIn(b'Inst other ', result.stdout)
        request = self.request.with_name('selective-upgrade-targets.request')
        self.assertIn(b'Solver: selective-upgrade-targets\n', request.read_bytes())
        result = self.simulate('./apt-selective-upgrade')
        self.assertIn(b'Inst demo ', result.stdout)
        self.assertIn(b'Inst other ', result.stdout)

    def test_conflicting_target_never_falls_back_to_all(self):
        self.configure_apt(blocked=True)
        result = subprocess.run(['./apt-selective-upgrade', 'other'], env=self.env,
                                capture_output=True)
        self.assertEqual(result.returncode, 100, result.stderr)
        self.assertNotIn(b'Inst demo ', result.stdout)

    def test_held_or_missing_target_cannot_trigger_general_upgrade(self):
        self.configure_apt()
        status = self.root / 'status'
        status.write_text(status.read_text().replace('install ok', 'hold ok', 1))
        result = self.simulate('./apt-selective-upgrade', 'demo')
        self.assertIn(b'Skipping held package demo', result.stdout)
        result = subprocess.run(['./apt-selective-upgrade', 'unknown'], env=self.env,
                                capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'not installed', result.stderr)
        self.assertFalse(self.request.exists())

    def test_schedule_migration_and_removal(self):
        dropin = self.systemd / 'apt-daily-upgrade.service.d/selective-upgrades.conf'
        dropin.parent.mkdir(parents=True)
        dropin.write_bytes(Path('legacy-selective-upgrades.conf').read_bytes())
        unit = self.systemd / 'apt-selective-upgrade.service'
        timer = self.systemd / 'apt-selective-upgrade.timer'
        self.install('install-system')
        self.assertFalse(dropin.exists())
        self.assertIn('OnCalendar=*-*-* 07:30:00', timer.read_text())
        helper = self.root / 'usr/local/libexec/apt-selective-upgrade'
        self.assertEqual(helper.read_bytes(), Path('apt-selective-upgrade').read_bytes())
        self.assertNotIn('/usr/local/libexec', unit.read_text())
        self.assertIn('ExecStart=/usr/bin/apt-get -y -c /etc/apt/apt-selective-upgrade.conf upgrade',
                      unit.read_text())
        self.install('install-unattended', 'SCHEDULE=weekly')
        self.assertIn('OnCalendar=Sun *-*-* 04:00:00', timer.read_text())
        self.assertIn('Persistent=false', timer.read_text())
        self.install('uninstall-unattended')
        self.assertFalse(unit.exists())
        self.assertFalse(helper.exists())
        self.assertFalse(timer.exists())
        self.assertTrue(self.profile.is_file())

    def test_refuse_custom_hook_or_invalid_schedule(self):
        result = self.install('install-unattended', 'SCHEDULE=hourly', check=False)
        self.assertNotEqual(result.returncode, 0)
        dropin = self.systemd / 'apt-daily-upgrade.service.d/selective-upgrades.conf'
        dropin.parent.mkdir(parents=True)
        dropin.write_text('local modifications\n')
        result = self.install('install-unattended', check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(dropin.read_text(), 'local modifications\n')
        self.assertFalse((self.systemd / 'apt-selective-upgrade.timer').exists())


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


if __name__ == '__main__':
    unittest.main()
