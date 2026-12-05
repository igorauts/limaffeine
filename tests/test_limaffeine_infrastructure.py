"""A6 tests: fake commands plus real temporary policy files; no host mutation."""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from tools import infrastructure_hardening as ih

class Fake:
    def __init__(self, root):
        self.root=root; self.calls=[]; self.masked=set(); self.held=False
        self.nr=True; self.snap=True; self.busy=''; self.snap_busy=False
        self.override=False; self.fail_mask=False; self.unverified_snap=False
        self.failed=set(); self.mask_leaves_failed=False; self.fail_reset=False
        self.reset_noop=False; self.false_mask=False
    def __call__(self,*a):
        self.calls.append(a)
        if a[0]=='dpkg-query':
            return ('needrestart\tinstall ok installed\n' if self.nr else '')+('snapd\tinstall ok installed\n' if self.snap else '')
        if a==('apt-config','dump'):
            return (''.join(f'{k} "{v}";\n' for k,v in ih.APT_POLICY.items())
                    if (self.root/ih.APT_FILE).exists() and not self.override else 'APT::Periodic::Unattended-Upgrade "1";\n')
        if a[:2]==('systemctl','show'):
            name=a[-1]; masked=name in self.masked
            state='failed' if name in self.failed else 'active' if (name in ih.TIMERS and not masked) or name==self.busy else 'inactive'
            return f'LoadState={"masked" if masked and not self.false_mask else "loaded"}\nActiveState={state}\nUnitFileState={"masked" if masked else "enabled"}\n'
        if a[:2]==('systemctl','list-units'):return 'limaffeine-grid-a.service loaded active running\n' if self.busy=='trade' else ''
        if a[:3]==('systemctl','mask','--now'):
            if self.fail_mask:raise ih.Blocked('synthetic mask failure')
            self.masked.add(a[-1])
            if self.mask_leaves_failed:self.failed.add(a[-1])
            return ''
        if a[:2]==('systemctl','reset-failed'):
            if self.fail_reset:raise ih.Blocked('synthetic reset failure')
            assert a[-1] in ih.TIMERS and a[-1] in self.masked
            if not self.reset_noop:self.failed.discard(a[-1])
            return ''
        if a==('snap','refresh','--time'):return 'timer: 00:00~24:00/4\nhold: forever\n' if self.held and not self.unverified_snap else 'timer: 00:00~24:00/4\n'
        if a==('snap','changes'):return 'ID Status Spawn Ready Summary\n1 Doing x - Auto-refresh\n' if self.snap_busy else 'No changes found.\n'
        if a==('snap','refresh','--hold=forever'):self.held=True;return 'Auto-refresh of all snaps held indefinitely\n'
        raise AssertionError(a)

class Infrastructure(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        for p in (ih.APT_FILE.parent,ih.NR_FILE.parent,Path('proc'),Path('var/lib/dpkg')):
            (self.root/p).mkdir(parents=True,exist_ok=True)
        (self.root/'etc/os-release').write_text('ID=ubuntu\n')
        (self.root/'etc/needrestart/needrestart.conf').write_text('foreach my $fn (sort </etc/needrestart/conf.d/*.conf>) { }\n')
        (self.root/'proc/locks').write_text('')
        self.fake=Fake(self.root);self.host=ih.Host(self.root,self.fake)
        self.output=io.StringIO(); self.ctx=contextlib.redirect_stdout(self.output);self.ctx.__enter__();self.addCleanup(self.ctx.__exit__,None,None,None)
    def apply(self):self.host.apply(ih.CONFIRM)
    def assert_no_writes(self):
        self.assertFalse(self.host.attempted)
        self.assertFalse((self.root/ih.APT_FILE).exists())
        self.assertFalse((self.root/ih.NR_FILE).exists())
        self.assertFalse(self.fake.masked);self.assertFalse(self.fake.held)
    def test_default_audit_is_read_only(self):
        self.assertFalse(self.host.inspect()[0]);self.assert_no_writes()
    def test_approval_required_before_commands(self):
        with self.assertRaises(ih.Blocked):self.host.apply(None)
        self.assertEqual(self.fake.calls,[]);self.assert_no_writes()
    def test_apply_and_repeat_idempotent(self):
        self.apply();self.assertTrue(self.host.inspect()[0]);self.assertEqual(len(self.host.attempted),5)
        self.assertEqual((self.root/ih.APT_FILE).read_bytes(),ih.APT_BYTES)
        self.assertEqual((self.root/ih.NR_FILE).read_bytes(),ih.NR_BYTES)
        self.assertEqual((self.root/ih.APT_FILE).stat().st_mode & 0o777,0o644)
        self.host.attempted.clear();self.apply();self.assertEqual(self.host.attempted,[])
        self.assertEqual(self.fake.masked,set(ih.TIMERS));self.assertTrue(self.fake.held)
    def test_systemd259_mask_leaves_failed(self):
        self.fake.mask_leaves_failed=True
        self.apply();self.assertTrue(self.host.inspect()[0])
        self.assertEqual([c for c in self.fake.calls if c[:2]==('systemctl','reset-failed')],
                         [('systemctl','reset-failed',n) for n in ih.TIMERS])
        self.assertFalse(self.fake.failed)
        self.host.attempted.clear();self.apply();self.assertEqual(self.host.attempted,[])
    def test_resume_already_masked_failed(self):
        self.apply();self.host.attempted.clear();self.fake.calls.clear()
        self.fake.failed=set(ih.TIMERS)
        self.assertFalse(self.host.inspect()[0]);self.assertEqual(self.host.attempted,[])
        self.apply();self.assertTrue(self.host.inspect()[0])
        self.assertEqual(self.host.attempted,[n+' reset-failed' for n in ih.TIMERS])
        self.assertFalse(any(c[:2]==('systemctl','mask') for c in self.fake.calls))
    def test_reset_failure_blocks(self):
        self.fake.mask_leaves_failed=True;self.fake.fail_reset=True
        with self.assertRaisesRegex(ih.Blocked,'reset failure'):self.apply()
        self.assertFalse(self.fake.held);self.assertFalse((self.root/ih.NR_FILE).exists())
    def test_reset_noop_blocks(self):
        self.fake.mask_leaves_failed=True;self.fake.reset_noop=True
        with self.assertRaisesRegex(ih.Blocked,'not masked and inactive'):self.apply()
        self.assertFalse(self.fake.held)
    def test_false_mask_never_reset(self):
        self.fake.mask_leaves_failed=True;self.fake.false_mask=True
        with self.assertRaisesRegex(ih.Blocked,'mask not verified'):self.apply()
        self.assertFalse(any(c[:2]==('systemctl','reset-failed') for c in self.fake.calls))
    def test_optional_packages_absent(self):
        self.fake.nr=False;self.fake.snap=False;self.apply();self.assertTrue(self.host.inspect()[0]);self.assertFalse((self.root/ih.NR_FILE).exists());self.assertFalse(any(c[0]=='snap' for c in self.fake.calls))
    def test_active_trading_blocks(self):
        self.fake.busy='trade'
        with self.assertRaisesRegex(ih.Blocked,'Trading services'):self.apply()
        self.assert_no_writes()
    def test_active_apt_blocks(self):
        self.fake.busy='apt-daily-upgrade.service'
        with self.assertRaisesRegex(ih.Blocked,'not idle'):self.apply()
        self.assert_no_writes()
    def test_snap_activity_blocks(self):
        self.fake.snap_busy=True
        with self.assertRaisesRegex(ih.Blocked,'Snap change'):self.apply()
        self.assert_no_writes()
    def test_dpkg_lock_blocks(self):
        p=self.root/'var/lib/dpkg/lock';p.touch();s=p.stat()
        (self.root/'proc/locks').write_text(f'1: POSIX ADVISORY WRITE 77 {os.major(s.st_dev):02x}:{os.minor(s.st_dev):02x}:{s.st_ino} 0 EOF\n')
        with self.assertRaisesRegex(ih.Blocked,'lock held'):self.apply()
        self.assert_no_writes()
    def test_foreign_file_untouched(self):
        p=self.root/ih.APT_FILE;p.write_text('foreign')
        with self.assertRaisesRegex(ih.Blocked,'Foreign'):self.apply()
        self.assertEqual(p.read_text(),'foreign');self.assertEqual(self.host.attempted,[])
    def test_symlink_policy_untouched(self):
        target=self.root/'other';target.write_bytes(ih.APT_BYTES);p=self.root/ih.APT_FILE;p.symlink_to(target)
        with self.assertRaisesRegex(ih.Blocked,'unsafe'):self.apply()
        self.assertTrue(p.is_symlink());self.assertEqual(self.host.attempted,[])
    def test_unsafe_directory(self):
        (self.root/ih.APT_FILE.parent).chmod(0o777)
        with self.assertRaisesRegex(ih.Blocked,'Unsafe policy directory'):self.apply()
        self.assert_no_writes()
    def test_later_nr_override_blocks(self):
        (self.root/ih.NR_FILE.parent/'zz-custom.conf').write_text("$nrconf{restart} = 'a';")
        with self.assertRaisesRegex(ih.Blocked,'Later needrestart'):self.apply()
        self.assert_no_writes()
    def test_unknown_nr_loader_blocks(self):
        (self.root/'etc/needrestart/needrestart.conf').write_text('unknown')
        with self.assertRaisesRegex(ih.Blocked,'Unrecognized needrestart'):self.apply()
        self.assert_no_writes()
    def test_apt_effective_override_stops_before_mask(self):
        self.fake.override=True
        with self.assertRaisesRegex(ih.Blocked,'Effective APT'):self.apply()
        self.assertEqual(self.host.attempted,[str(ih.APT_FILE)]);self.assertFalse(self.fake.masked)
    def test_mask_failure_stops_remaining_steps(self):
        self.fake.fail_mask=True
        with self.assertRaisesRegex(ih.Blocked,'mask failure'):self.apply()
        self.assertEqual(self.host.attempted,[str(ih.APT_FILE),ih.TIMERS[0]]);self.assertFalse(self.fake.held);self.assertFalse((self.root/ih.NR_FILE).exists())
    def test_snap_postflight_failure(self):
        self.fake.unverified_snap=True
        with self.assertRaisesRegex(ih.Blocked,'Postflight'):self.apply()
        self.assertTrue(self.fake.held);self.assertIn('snap global hold',self.host.attempted)
    def test_nonubuntu_blocks(self):
        (self.root/'etc/os-release').write_text('ID=debian\n')
        with self.assertRaisesRegex(ih.Blocked,'Only Ubuntu'):self.apply()
        self.assert_no_writes()
    def test_actual_apt_parser_in_temporary_config(self):
        # Real apt-config parser with temporary main file, not live system writes.
        p=self.root/'test-apt.conf';p.write_bytes(ih.APT_BYTES)
        out=subprocess.run(['apt-config','-c',str(p),'dump'],capture_output=True,text=True,check=True,timeout=5).stdout
        with patch.object(self.host,'run',return_value=out):self.assertTrue(self.host.apt_policy())
    def test_command_failure_timeout_and_no_shell(self):
        with patch('subprocess.run',side_effect=subprocess.TimeoutExpired('test',25)):
            with self.assertRaises(subprocess.TimeoutExpired):ih.Host.command('test')
        with patch('subprocess.run',return_value=subprocess.CompletedProcess(['x'],1,'','error')) as run:
            with self.assertRaisesRegex(ih.Blocked,'Command failed'):ih.Host.command('x','a;b')
            self.assertEqual(run.call_args.args[0],('x','a;b'));self.assertNotIn('shell',run.call_args.kwargs)

if __name__=='__main__':unittest.main()
