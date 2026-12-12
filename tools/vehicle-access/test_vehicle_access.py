"""Host simulations; never run the production scripts against vehicle paths."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from build_ssh_media import build, validate_key, COMMIT


class AccessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keys = tempfile.TemporaryDirectory(prefix='mh2p-key-test-')
        cls.key = Path(cls.keys.name) / 'fixture'
        subprocess.run(['ssh-keygen', '-q', '-t', 'rsa', '-b', '2048', '-N', '',
                        '-f', str(cls.key)], check=True)
        cls.public = cls.key.with_suffix('.pub')

    @classmethod
    def tearDownClass(cls):
        cls.keys.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='mh2p-access-test-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.app = self.root / 'app'
        self.sshdir = self.app / 'root/.ssh'
        self.sshdir.mkdir(parents=True)
        self.stock = self.sshdir / 'authorized_keys'
        self.stock.write_text('vendor-key-before\n')
        self.state = self.sshdir / 'mh2p-dev'
        self.media = self.root / 'media'
        self.media.mkdir()
        self.module = self.root / 'module'
        shutil.copytree(HERE / 'MH2pDevSSH', self.module)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.listen = self.root / 'listening'
        self.started = self.root / 'started'
        self.env = dict(os.environ, PATH=f'{self.bin}:{os.environ["PATH"]}',
                        MODKIT_VERSION='2', RELEASE_VERSION='MH2p_AS_AUG35_P2873',
                        MOD='MH2pDevSSH', MOD_PATH=str(self.module / 'Update'),
                        MEDIA_PATH=str(self.media))
        key, _ = validate_key(self.public)
        (self.module / 'Update/authorized_keys').write_bytes(key)
        self.stub('uname', 'echo QNX')
        self.stub('id', 'echo 0')
        self.stub('ifconfig', 'echo "inet ${TEST_ADDRESS:-172.16.250.248} netmask 0xffffff00"')
        self.stub('netstat', f'if [ -f "{self.listen}" ]; then echo "tcp 0 0 172.16.250.248.2012 *.* LISTEN"; fi')
        self.stub('sshd', f'if [ "$1" = -t ]; then exit "${{TEST_CONFIG_FAIL:-0}}"; fi\ntouch "{self.listen}" "{self.started}"')
        (self.app / 'armle/usr/libexec').mkdir(parents=True)
        sftp = self.app / 'armle/usr/libexec/sftp-server'
        sftp.write_text('#!/bin/sh\nexit 0\n')
        sftp.chmod(0o755)
        # Rewrite only copies in a fresh sandbox; no production testing flag.
        for path in self.module.rglob('*'):
            if path.is_file():
                source = path.read_text().replace('/usr/sbin/sshd', str(self.bin / 'sshd'))
                source = source.replace('/mnt/app', str(self.app))
                source = source.replace('/etc/ssh', str(self.root / 'etc/ssh'))
                self.assertNotIn('/mnt/app', source)
                path.write_text(source)

    def stub(self, name, body):
        path = self.bin / name
        path.write_text('#!/bin/sh\n' + body + '\n')
        path.chmod(0o755)

    def run_script(self, part='Update', name='install.sh', **extra):
        env = dict(self.env, MOD_PATH=str(self.module / part), **extra)
        return subprocess.run(['/bin/sh', str(self.module / part / name)], env=env,
                              capture_output=True, text=True, timeout=15)

    def install(self):
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_wrong_firmware_no_authorization(self):
        result = self.run_script(RELEASE_VERSION='MH2p_ER_AUG33_P2873')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.state.exists())
        self.assertEqual(self.stock.read_text(), 'vendor-key-before\n')

    def test_host_config_failure_no_authorization(self):
        result = self.run_script(TEST_CONFIG_FAIL='1')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.state.exists())

    def test_repeat_and_uninstall_preserve_other_keys_and_first_backup(self):
        self.install()
        backup = self.media / 'Backup/MH2pDevSSH/first/authorized_keys'
        self.stock.write_text('vendor-key-before\noperator-key-after\n')
        self.install()
        self.assertEqual(backup.read_text(), 'vendor-key-before\n')
        result = self.run_script(name='uninstall.sh')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((self.state / 'enabled').exists())
        self.assertFalse((self.state / 'authorized_keys').exists())
        self.assertEqual(self.stock.read_text(), 'vendor-key-before\noperator-key-after\n')
        # Removal is idempotent, and reinstallation with the same key is possible.
        self.assertEqual(self.run_script(name='uninstall.sh').returncode, 0)
        self.install()
        self.assertEqual(backup.read_text(), 'vendor-key-before\n')

    def test_failed_reinstall_disables_autostart(self):
        self.install()
        self.stub('cp', 'case "$2" in *.new) exit 1;; esac\nexec /bin/cp "$@"')
        result = self.run_script()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.state / 'enabled').exists())
        self.assertEqual(self.run_script('Persist').returncode, 0)
        self.assertFalse(self.started.exists())

    def test_uninstalled_persist_cannot_start(self):
        self.assertEqual(self.run_script('Persist').returncode, 0)
        self.assertFalse(self.started.exists())

    def test_wrong_network_no_server(self):
        self.install()
        self.stub('sleep', 'exit 0')
        result = self.run_script('Persist', TEST_ADDRESS='192.168.1.2')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('after 180 seconds', result.stdout)
        self.assertFalse(self.started.exists())

    def test_network_no_carrier_then_ready_starts_server(self):
        self.install()
        counter = self.root / 'interface-checks'
        self.stub('sleep', 'exit 0')
        self.stub('ifconfig', f'''n=0
if [ -f "{counter}" ]; then IFS= read -r n < "{counter}"; fi
n=$((n + 1))
printf '%s\\n' "$n" > "{counter}"
if [ "$n" -lt 3 ]; then
    echo 'en0: flags=8802<BROADCAST,SIMPLEX,MULTICAST> mtu 1500'
    echo '    media: Ethernet autoselect (none)'
    echo '    status: no carrier'
else
    echo '    inet 172.16.250.248 netmask 0xffffff00'
fi''')
        result = self.run_script('Persist')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(counter.read_text().strip(), '3')
        self.assertIn('STATUS: WAITING', result.stdout)
        self.assertIn('STATUS: NETWORK READY', result.stdout)
        self.assertTrue(self.started.exists())

    def test_network_missing_then_ready_starts_server(self):
        self.install()
        marker = self.root / 'first-interface-query'
        self.stub('sleep', 'exit 0')
        self.stub('ifconfig', f'''if [ ! -e "{marker}" ]; then
    : > "{marker}"
    echo 'ifconfig: en0: no such interface' >&2
    exit 1
fi
echo 'inet 172.16.250.248 netmask 0xffffff00' ''')
        result = self.run_script('Persist')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(self.started.exists())

    def test_disable_during_network_wait_prevents_start(self):
        self.install()
        self.stub('sleep', f'/bin/rm -f "{self.state / "enabled"}"')
        result = self.run_script('Persist', TEST_ADDRESS='192.168.1.2')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('module disabled while waiting', result.stdout)
        self.assertFalse(self.started.exists())

    def test_port_collision_no_duplicate_server(self):
        self.install()
        self.listen.touch()
        result = self.run_script('Persist')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('ALREADY IN USE', result.stdout)
        self.assertFalse(self.started.exists())

    def test_expected_listener_verified(self):
        self.install()
        result = self.run_script('Persist')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(self.started.exists())
        self.assertIn('SUCCESS', result.stdout)

    def test_startup_with_read_only_app_state(self):
        self.install()
        before = {p.name: p.read_bytes() for p in self.state.iterdir() if p.is_file()}
        self.state.chmod(0o500)
        try:
            result = self.run_script('Persist')
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            after = {p.name: p.read_bytes() for p in self.state.iterdir() if p.is_file()}
            self.assertEqual(before, after)
        finally:
            self.state.chmod(0o700)

    def test_observed_qnx_sshd_configuration_constraint(self):
        # Model the real target's missing sshd account, captured in first-install logs.
        self.stub('sshd', '''if [ "$1" = -t ]; then
if ! /bin/grep -q '^UsePrivilegeSeparation no$' "$3"; then
    echo 'Privilege separation user sshd does not exist' >&2
    exit 1
fi
if /bin/grep -q '^UsePAM ' "$3"; then
    echo 'Unsupported option UsePAM' >&2
    exit 1
fi
exit 0
fi
exit 1''')
        config = self.module / 'Persist/sshd_config'
        valid = config.read_text()
        config.write_text(valid.replace('UsePrivilegeSeparation no', 'UsePrivilegeSeparation yes'))
        result = self.run_script()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Privilege separation user sshd does not exist', result.stderr)
        self.assertFalse(self.state.exists())
        config.write_text(valid)
        self.install()

    def test_uninstall_with_different_key_refused(self):
        self.install()
        (self.module / 'Update/authorized_keys').write_text('different-key\n')
        result = self.run_script(name='uninstall.sh')
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue((self.state / 'enabled').exists())

    def minimal_tool_environment(self):
        # Reproduce the embedded update shell's lack of basename/cmp/cat.
        for name in ('awk', 'cp', 'chmod', 'mkdir', 'mv', 'sync', 'sleep', 'touch'):
            (self.bin / name).symlink_to(shutil.which(name))
        self.env['PATH'] = str(self.bin)
        for name in ('basename', 'cmp', 'cat'):
            self.assertFalse((self.bin / name).exists())

    def test_install_start_and_uninstall_with_minimal_utilities(self):
        self.minimal_tool_environment()
        self.install()
        backup = self.media / 'Backup/MH2pDevSSH/first/authorized_keys'
        self.assertEqual(backup.read_text(), 'vendor-key-before\n')
        self.assertEqual(self.run_script('Persist').returncode, 0)
        self.assertTrue(self.started.exists())
        self.assertEqual(self.run_script(name='uninstall.sh').returncode, 0)
        self.assertFalse((self.state / 'enabled').exists())

    def test_repair_r02_partial_state_with_minimal_utilities(self):
        self.install()
        backup = (self.media / 'Backup/MH2pDevSSH/first/installed-key').read_bytes()
        # r02 stopped before mv/enable, after writing its own state and staged key.
        (self.state / 'enabled').unlink()
        (self.state / 'authorized_keys').rename(self.state / 'authorized_keys.new')
        self.minimal_tool_environment()
        self.install()
        self.assertFalse((self.state / 'authorized_keys.new').exists())
        self.assertTrue((self.state / 'enabled').is_file())
        self.assertEqual((self.media / 'Backup/MH2pDevSSH/first/installed-key').read_bytes(), backup)

    def test_extra_authorized_key_is_rejected(self):
        self.install()
        with (self.state / 'authorized_keys').open('a') as out:
            out.write('additional-unapproved-key\n')
        result = self.run_script('Persist')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.started.exists())

    def test_missing_required_utility_fails_before_state_change(self):
        self.minimal_tool_environment()
        (self.bin / 'mv').unlink()
        result = self.run_script()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('required utility unavailable: mv', result.stdout)
        self.assertFalse(self.state.exists())

    def test_firmware_utility_fallback(self):
        self.minimal_tool_environment()
        fallback = self.app / 'armle/usr/bin'
        fallback.mkdir(parents=True)
        (self.bin / 'mv').rename(fallback / 'mv')
        self.install()
        self.assertTrue((self.state / 'enabled').is_file())

    def test_p2873_update_path_layout(self):
        # Directory layout and update PATH read from P2873 APP/MIFS images.
        # Implementations are still host utilities; this is not QNX execution.
        system = self.root / 'system'
        locations = {
            'cp': 'bin', 'chmod': 'bin', 'mkdir': 'bin', 'mv': 'bin',
            'sync': 'bin', 'sleep': 'bin', 'cat': 'bin', 'touch': 'bin',
        }
        for name, directory in locations.items():
            target = system / directory / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.symlink_to(shutil.which(name))
        app_bin = self.app / 'armle/bin'
        app_bin.mkdir(parents=True)
        (app_bin / 'gawk').symlink_to(shutil.which('awk'))
        (app_bin / 'awk').symlink_to('gawk')
        app_usr_bin = self.app / 'armle/usr/bin'
        app_usr_bin.mkdir(parents=True)
        (app_usr_bin / 'basename').symlink_to(shutil.which('basename'))
        self.env['PATH'] = f'{self.bin}:{system / "bin"}'
        self.assertIsNone(shutil.which('basename', path=self.env['PATH']))
        self.assertIsNone(shutil.which('awk', path=self.env['PATH']))
        self.install()
        self.assertEqual(self.run_script('Persist').returncode, 0)
        self.assertEqual(self.run_script(name='uninstall.sh').returncode, 0)

    def test_diagnostic_copies_logs_without_changing_vehicle_or_starting_sshd(self):
        self.install()
        ota = self.root / 'ota'
        logs = ota / 'Logs'
        logs.mkdir(parents=True)
        previous = 'BUILD: p2873-ssh-r03\nRESULT: FAILED: captured fixture\n'
        (logs / 'MH2pDevSSH-Persist.log').write_text(previous)
        shutil.copytree(self.module / 'Persist', ota / 'Mods/MH2pDevSSH/Persist')
        self.stub('pidin', 'echo fixture-processes')
        before = {str(p): p.read_bytes() for tree in (self.app, ota)
                  for p in tree.rglob('*') if p.is_file()}
        script = (HERE / 'diagnostic-failsafe.sh').read_text()
        script = script.replace('/fs/usb0_0', str(self.media))
        script = script.replace('/mnt/app', str(self.app))
        script = script.replace('/mnt/ota/modkit', str(ota))
        script = script.replace('/usr/sbin/sshd', str(self.bin / 'sshd'))
        entry = self.media / 'failsafe.sh'
        entry.write_text(script)
        for slot in ('01', '02'):
            result = subprocess.run(['/bin/sh', str(entry)], env=self.env,
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            out = self.media / 'SSH-Diagnostics' / slot
            self.assertEqual((out / 'MH2pDevSSH-Persist.log').read_text(), previous)
            self.assertTrue((out / 'complete.txt').exists())
            self.assertNotIn((self.state / 'installed-key').read_text(),
                             (out / 'state.txt').read_text())
        after = {str(p): p.read_bytes() for tree in (self.app, ota)
                 for p in tree.rglob('*') if p.is_file()}
        self.assertEqual(before, after)
        self.assertFalse(self.started.exists())

    def test_diagnostic_rejects_unexpected_media_path(self):
        entry = self.root / 'failsafe.sh'
        entry.write_text((HERE / 'diagnostic-failsafe.sh').read_text())
        result = subprocess.run(['/bin/sh', str(entry)], env=self.env,
                                capture_output=True, text=True, timeout=15)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / 'SSH-Diagnostics').exists())

    def test_daemon_exit_without_listener_is_failure(self):
        self.install()
        self.stub('sshd', 'exit 0')
        result = self.run_script('Persist')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('expected SSH listener not observed', result.stdout)

    def test_daemon_start_error_is_failure(self):
        self.install()
        self.stub('sshd', 'if [ "$1" = -t ]; then exit 0; fi\nexit 1')
        result = self.run_script('Persist')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('sshd startup failed', result.stdout)

    def test_reject_private_and_malformed_keys(self):
        with self.assertRaises(ValueError):
            validate_key(self.key)
        malformed = self.root / 'bad.pub'
        malformed.write_text('ssh-rsa AAAA\n')
        with self.assertRaises(ValueError):
            validate_key(malformed)

    def test_builder_pins_base_and_excludes_private_key(self):
        repo = HERE.parents[1]
        base = repo / f'data/tools/MH2p_SD_ModKit-{COMMIT}'
        if not base.is_dir():
            self.skipTest('fixed ModKit base not downloaded')
        output = self.root / 'fixture.zip'
        manifest = build(base, self.public, output)
        self.assertFalse(manifest['vehicle_validated'])
        with zipfile.ZipFile(output) as archive:
            self.assertEqual(archive.testzip(), None)
            self.assertEqual(len([n for n in archive.namelist() if n.startswith(('Data/', 'Meta/'))]), 15)
            self.assertNotIn(self.key.read_bytes(), b''.join(archive.read(n) for n in archive.namelist()))
        changed = self.root / 'changed-base'
        shutil.copytree(base, changed)
        (changed / 'Meta/auto.mnf').write_text('modified')
        with self.assertRaisesRegex(ValueError, 'does not match'):
            build(changed, self.public, self.root / 'rejected.zip')
        self.assertFalse((self.root / 'rejected.zip').exists())


if __name__ == '__main__':
    unittest.main()
