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


class CleanupMarks(unittest.TestCase):
    def test_restores_solver_on_failure_and_leaves_other_solvers_alone(self):
        import apt_selective_gc as plugin
        from unittest.mock import Mock, patch

        cache = Mock()
        cache.actiongroup.side_effect = RuntimeError('cache failure')
        with patch.object(plugin.apt_pkg, 'config') as config:
            config.find.return_value = '3.0'
            plugin.refresh_marks(cache)
            cache.actiongroup.assert_not_called()
            config.set.assert_not_called()
            config.find.return_value = 'selective-upgrade'
            with self.assertRaisesRegex(RuntimeError, 'cache failure'):
                plugin.refresh_marks(cache)
            self.assertEqual([call.args for call in config.set.call_args_list],
                             [('APT::Solver', '3.0'), ('APT::Solver', 'selective-upgrade')])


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

    def configure_pins(self):
        """Stage a mixed-release host whose ordinary candidate is testing."""
        self.configure_apt()
        self.preferences = self.root / 'etc/apt/preferences.d'
        self.preferences.mkdir()
        self.generated = self.preferences / '90-selective-stable'
        self.generator = str(self.root / 'usr/local/libexec/apt-selective-pins')
        (self.preferences / '10-admin').write_text(
            'Package: *\nPin: release a=testing\nPin-Priority: 900\n')
        (self.root / 'etc/apt/sources.list').write_text('')
        for suite, number in [('stable', 1), ('testing', 3)]:
            self.add_suite(suite, number)

    def add_suite(self, suite, number):
        with (self.root / 'etc/apt/sources.list').open('a') as sources:
            sources.write(f'deb [trusted=yes] file:/{suite} ./\n')
        prefix = self.root / 'lists' / f'_{suite}_._'
        prefix.with_name(prefix.name + 'Release').write_text(
            f'Origin: Debian\nSuite: {suite}\nCodename: {suite}\n')
        prefix.with_name(prefix.name + 'Packages').write_text(''.join(
            f'Package: {name}\nArchitecture: all\nVersion: {number}\n'
            f'Filename: {name}.deb\nSize: 10\nDescription: Example\n\n'
            for name in ('demo', 'other')))

    def candidate(self, name='demo'):
        output = self.simulate('apt-cache', 'policy', name).stdout
        return output.split(b'Candidate: ')[1].split()[0]

    def test_unattended_cleanup_snapshots(self):
        """New dependencies stay needed, while replaced ones become unused."""
        self.configure_apt()
        plugin = self.root / 'etc/unattended-upgrades/plugins/apt_selective_gc.py'
        self.assertTrue(plugin.is_file())
        # Exercise the installed plugin in another process so neither the
        # APT config nor the unattended-upgrades hook leaks across tests.
        self.simulate('/usr/bin/python3', '-IB', '-c', r"""
import apt
import apt_pkg
from pathlib import Path
import runpy
import sys

plugin = Path(sys.argv[1])
root = plugin.parents[3]
status = root / 'status'
solver = 'selective-upgrade'
assert apt_pkg.config.find('APT::Solver') == solver
def write_packages(current, binaries):
    def stanza(name, depends=''):
        return (f'Package: {name}\nStatus: install ok installed\nVersion: 1\n'
                'Architecture: all\n' + depends + 'Description: test\n\n')
    status.write_text(stanza('meta', f'Depends: {current}\n')
                      + ''.join(stanza(name) for name in binaries))
    (root / 'extended_states').write_text(''.join(
        f'Package: {name}\nArchitecture: {apt_pkg.config.find("APT::Architecture")}\n'
        'Auto-Installed: 1\n\n' for name in binaries))

def get_auto_removable(cache):
    assert apt_pkg.config.find('APT::Solver') == solver
    return {p.name for p in cache if p.is_auto_removable}

activate = runpy.run_path(str(plugin))['UnattendedUpgradesPluginSelectiveGC']
activate()
installed = get_auto_removable
activate()
assert get_auto_removable is installed
apt_pkg.config.set('APT::NeverAutoRemove::', '^protected-old$')
binaries = ['previous', 'orphan', 'protected-old']
write_packages('previous', binaries)
cache = apt.Cache(memonly=True)
before = get_auto_removable(cache)
assert before == {'orphan'}, before
write_packages('current', binaries + ['current'])
cache.open(None)
after = get_auto_removable(cache)
assert after - before == {'previous'}, after
assert not cache.get_changes()
assert apt_pkg.config.find('APT::Solver') == solver
""", str(plugin))
        self.assertFalse(self.request.exists(), 'garbage collection ran a solver')
        self.install('uninstall')
        self.assertFalse(plugin.exists())

    def test_generated_defaults_and_explicit_install(self):
        self.configure_pins()
        self.assertEqual(self.candidate(), b'3')
        preview = self.simulate(self.generator).stdout
        self.simulate('apt-get', '-s', 'upgrade')
        self.assertFalse(self.generated.exists())
        self.simulate(self.generator, '--apply')
        self.assertEqual(self.generated.read_bytes(), preview)
        self.assertEqual(self.candidate(), b'1')
        self.assertIn(b'Inst demo ', self.simulate('apt-get', '-s', 'install',
                                                   'demo/testing').stdout)
        self.simulate(self.generator, '--apply')
        self.assertEqual(self.generated.read_bytes(), preview)
        self.add_suite('stable-security', 2)
        self.simulate(self.generator, '--apply')
        self.assertEqual(self.candidate(), b'2')
        self.assertIn(b'Inst demo ', self.simulate('apt-get', '-s', 'upgrade').stdout)

    def test_generated_pins_opt_out_and_uninstall(self):
        self.configure_pins()
        self.simulate(self.generator, '--apply')
        override = self.root / 'etc/apt/apt.conf.d/99-local'
        override.write_text('APT::Selective-Upgrade::Generate-Pins "false";\n')
        self.simulate(self.generator, '--apply')
        self.assertFalse(self.generated.exists())
        self.assertEqual(self.candidate(), b'3')
        override.unlink()
        self.simulate(self.generator, '--apply')
        self.assertTrue(self.generated.exists())
        self.install('uninstall')
        self.assertFalse(self.generated.exists())
        self.assertFalse(Path(self.generator).exists())
        self.assertTrue((self.preferences / '10-admin').exists())

    def test_generated_pins_local_overrides(self):
        self.configure_pins()
        self.simulate(self.generator, '--apply')
        (self.preferences / '99-custom').write_text(
            'Package: de*\nPin: release a=testing\nPin-Priority: 910\n\n'
            'Package: src:other\nPin: release a=stable\nPin-Priority: -1\n')
        self.simulate(self.generator, '--apply')
        self.assertFalse(self.generated.exists())
        self.assertEqual(self.candidate(), b'3')
        self.generated.write_text('# local\n')
        result = subprocess.run([self.generator, '--apply'], env=self.env,
                                capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotEqual(self.install('uninstall', check=False).returncode, 0)
        self.assertEqual(self.generated.read_text(), '# local\n')

    def test_generated_pins_prune_automatic_held_and_ahead(self):
        self.configure_pins()
        self.simulate(self.generator, '--apply')
        status = self.root / 'status'
        status.write_text(status.read_text().replace('install ok', 'hold ok', 1))
        (self.root / 'extended_states').write_text(
            f'Package: other\nArchitecture: {apt_pkg.config.find("APT::Architecture")}\n'
            'Auto-Installed: 1\n')
        self.simulate(self.generator, '--apply')
        self.assertFalse(self.generated.exists())
        status.write_text(status.read_text().replace('hold ok', 'install ok')
                          .replace('Version: 1', 'Version: 2'))
        self.simulate(self.generator, '--apply')
        self.assertFalse(self.generated.exists())

    def test_update_hook_publishes_and_clears(self):
        """Exercise APT's hook with isolated local files as a regular user."""
        self.configure_pins()
        hook = self.root / 'etc/apt/apt.conf.d/90selective-upgrade'
        script = '/usr/local/libexec/apt-selective-pins'
        self.assertIn(script + ' --hook', hook.read_text())
        hook.write_text(hook.read_text().replace(script, self.generator)
                        .replace(' --hook', ' --apply'))
        sources = self.root / 'etc/apt/sources.list'
        with sources.open('w') as output:
            for suite in ('stable', 'testing'):
                area = self.root / suite
                area.mkdir()
                for name in ('Release', 'Packages'):
                    fixture = self.root / 'lists' / f'_{suite}_._{name}'
                    (area / name).write_bytes(fixture.read_bytes())
                output.write(f'deb [trusted=yes] file:{area} ./\n')
        self.simulate('apt-get', 'update')
        self.assertEqual(self.candidate(), b'1')
        (self.root / 'etc/apt/apt.conf.d/99-local').write_text(
            'APT::Selective-Upgrade::Generate-Pins "false";\n')
        self.simulate('apt-get', 'update')
        self.assertFalse(self.generated.exists())
        self.assertEqual(self.candidate(), b'3')

    def transition(self, kind='abi', protected='', manual=False, successor='libdemo2'):
        self.configure_apt()
        (self.root / 'updates').mkdir()
        (self.root / 'etc/apt/preferences.d').mkdir()
        name = 'libdemo1' if kind == 'abi' else 'old-tool'
        source = 'demo' if kind == 'abi' else 'tools'
        def stanza(pkg, ver, installed, extra='', section='libs'):
            state = 'hold' if extra == 'hold' else 'install'
            if state == 'hold':
                extra = ''
            record = f'Status: {state} ok installed\n' if installed else (
                f'Filename: {pkg}.deb\nSize: 10\n')
            return (f'Package: {pkg}\nArchitecture: amd64\nVersion: {ver}\n'
                    f'Section: {section}\nSource: {source}\n{record}{extra}'
                    'Description: Offline fixture\n\n')
        status = (stanza('app', 1, True, f'Depends: {name}\n')
                  + stanza(name, 1, True, protected)
                  + stanza('independent', 1, True))
        extra = f'Conflicts: {name}\n'
        if kind == 'rename':
            extra += f'Provides: {name}\nReplaces: {name} (<< 2)\n'
        if kind == 'file':
            extra += f'Replaces: {name}\n'
        if kind == 'stub':
            extra = ''
        packages = (stanza('app', 2, False, f'Depends: {successor}\n')
                    + stanza(successor, 2, False, extra)
                    + stanza('independent', 2, False))
        if kind == 'stub':
            packages += stanza(name, 2, False, f'Depends: {successor}\n', 'oldlibs')
        (self.root / 'status').write_text(status)
        (self.root / 'lists/_packages_._Packages').write_text(packages)
        state = self.root / 'extended_states'
        state.write_text('' if manual else f'Package: {name}\nArchitecture: amd64\nAuto-Installed: 1\n')
        before = state.read_bytes()
        result = self.simulate(str(self.root / 'usr/local/libexec/apt-selective-nightly'))
        self.assertEqual(state.read_bytes(), before)
        self.assertEqual((self.root / 'status').read_text(), status)
        self.assertNotIn(b'Selective replaced:', result.stdout)
        return result.stdout

    def test_nightly_empty_and_fallback_skip_optional_packages(self):
        self.configure_apt()
        (self.root / 'updates').mkdir()
        (self.root / 'etc/apt/preferences.d').mkdir()
        installed = self.root / 'status'
        installed.write_text(installed.read_text().replace(
            'Package: demo\\n', 'Package: demo\\nRecommends: desktop-extra\\n'))
        packages = self.root / 'lists/_packages_._Packages'
        packages.write_text('Package: desktop-extra\\nArchitecture: all\\nVersion: 1\\n'
                            'Filename: extra.deb\\nSize: 10\\nDescription: Optional\\n\\n')
        runner = str(self.root / 'usr/local/libexec/apt-selective-nightly')
        for blocked in (False, True):
            if blocked:
                with packages.open('a') as file:
                    file.write('Package: other\\nArchitecture: all\\nVersion: 2\\n'
                               'Depends: unavailable\\nFilename: other.deb\\n'
                               'Size: 10\\nDescription: Blocked\\n\\n')
            plan = self.simulate(runner)
            self.assertIn(b'0 upgraded, 0 newly installed, 0 to remove', plan.stdout)
            self.assertNotIn(b'Plan:', plan.stdout)
        result = subprocess.run([runner, '--expect', 'desktop-extra:amd64=1'],
                                env=self.env, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'Plan differs', result.stderr)

    def test_nightly_abi(self):
        plan = self.transition()
        self.assertIn(b'Plan replacement: libdemo1:amd64 -> libdemo2:amd64', plan)
        self.assertIn(b'2 upgraded, 1 newly installed, 1 to remove', plan)

    def test_nightly_rename(self):
        plan = self.transition('rename', manual=True, successor='new-tool')
        self.assertIn(b'old-tool:amd64 -> new-tool:amd64 (manual)', plan)

    def test_nightly_transitional(self):
        plan = self.transition('stub', manual=True, successor='new-tool')
        self.assertIn(b'old-tool:amd64 -> new-tool:amd64 (manual)', plan)
        self.assertNotIn(b' remove\n', plan)

    def test_file_takeover_is_not_a_rename(self):
        plan = self.transition('file', successor='new-tool')
        self.assertIn(b'Selective blocked: old-tool:amd64', plan)
        self.assertIn(b'Plan: independent:amd64 2', plan)
        self.assertNotIn(b' remove\n', plan)

    def test_nightly_keeps_protected(self):
        plan = self.transition(protected='Protected: yes\n')
        self.assertNotIn(b' remove\n', plan)
        self.assertIn(b'Plan: independent:amd64 2', plan)

    def test_nightly_manual_abi(self):
        plan = self.transition(manual=True)
        self.assertIn(b'libdemo1:amd64 -> libdemo2:amd64 (manual)', plan)

    def test_nightly_keeps_held(self):
        self.assertNotIn(b' remove\n', self.transition(protected='hold'))

    def test_nightly_keeps_essential(self):
        self.assertNotIn(b' remove\n', self.transition(protected='Essential: yes\n'))

    def test_nightly_rejects_unverified_manual_removal(self):
        self.assertNotIn(b' remove\n', self.transition('file', manual=True, successor='new-tool'))

    def test_nightly_unrelated_removal(self):
        plan = self.transition(successor='unrelated')
        self.assertIn(b'Selective blocked: libdemo1:amd64', plan)
        self.assertNotIn(b' remove\n', plan)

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
        self.assertTrue((helper.parent / 'apt-selective-nightly').is_file())
        self.assertIn('ExecStart=/usr/local/libexec/apt-selective-nightly --apply',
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
