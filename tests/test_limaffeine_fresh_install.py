"""Filesystem integration + simulated host commands; never mutate real systemd/APT."""
import asyncio
import hashlib
import json
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock
import zipfile

from tools import install_limaffeine as I
from tools.build_release_zip import build
from okx_install_manifest import load
from okx_source_attestation import verify_bundle
from okx_dependency_attestation import verify
import limaffeine_paths as paths
import okx_position_reader_service as reader
from okx_position_reader_core import SharedReaderCore, RegistryError, Priority
from okx_position_reader_ipc import ReaderIPCServer
from okx_reader_diagnostics import reader_health
from tests.test_newbot_reader_autoreg import NoQuota, NoHTTP

ROOT=Path(__file__).resolve().parents[1]

class InstallFixture(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
        self.root=Path(self.t.name)
        for name in ('opt','etc/systemd/system','etc/tmpfiles.d','var/lib','var/log','run','usr/local/bin','usr/local/sbin','usr/bin','usr/sbin','bin','sbin','root'):
            (self.root/name).mkdir(parents=True,exist_ok=True)
        (self.root/'etc/os-release').write_text('ID=ubuntu\n')
        m=json.loads((ROOT/'engine_manifest.json').read_text())
        self.inventory=load(ROOT,m)
        self.plan=I.file_plan(ROOT,self.inventory)
        self.commands=[]
        self.host=Mock();self.host.inspect.return_value=(True,True,True)
        self.inst=I.Installer(self.root,self.plan,self.inventory,self.run_fake,self.host)
        self.version=f"Limaffeine {self.inventory['release_version']} (engine {self.inventory['engine_version']})"
        self.fail_on=None
        self.units=''

    def run_fake(self,*args,**kwargs):
        self.commands.append(args)
        if self.fail_on and self.fail_on(args): raise I.Blocked('synthetic command failure')
        if args[0]=='systemctl':
            if args[1] in ('list-units','list-unit-files'): return self.units
            if args[1]=='show' and args[-1] in I.UNITS.values():
                return 'LoadState=loaded\nActiveState=inactive\nUnitFileState=disabled\nFragmentPath='+str(self.root/I.UNIT_DIR/args[-1])+'\n'
        if args[0]=='systemd-tmpfiles':
            (self.root/'run/limaffeine/locks').mkdir(parents=True,mode=0o700)
            (self.root/'run/limaffeine').chmod(0o700)
        if args[-1] in ('--version','--help') and 'okxbot.py' in ' '.join(args):
            return subprocess.check_output([sys.executable,'-B','-E','-s',args[-2],args[-1]],text=True,timeout=10)
        if args[-1]=='--version':return self.version+'\n'
        return ''

    def test_read_only_preflight(self):
        before=set(self.root.rglob('*'));self.inst.preflight();self.assertEqual(before,set(self.root.rglob('*')))
        self.assertFalse(self.inst.attempted)

    def test_apply_layout_and_no_start(self):
        self.inst.apply();self.inst.verify_files()
        self.assertEqual((self.root/'var/lib/limaffeine/registry.json').read_text(),'{}\n')
        self.assertFalse(list((self.root/'var/lib/limaffeine/instances').iterdir()))
        for n in ('account.env','telegram.env'):
            p=self.root/'etc/limaffeine'/n;self.assertEqual(stat.S_IMODE(p.stat().st_mode),0o600)
        self.assertIn(b'OKX_API_KEY=\n',(self.root/'etc/limaffeine/account.env').read_bytes())
        self.assertIn(b'OKX_BROKER_TAG=79a884cba418BCDE\n',(self.root/'etc/limaffeine/account.env').read_bytes())
        self.assertEqual((self.root/'usr/local/bin/lm').read_bytes(),(self.root/'usr/local/bin/limaffeine').read_bytes())
        self.assertEqual(stat.S_IMODE((self.root/'usr/local/bin/lm').stat().st_mode),0o755)
        self.assertFalse(any(a[:2] in (('systemctl','start'),('systemctl','enable'),('systemctl','restart')) for a in self.commands))
        self.assertFalse(any(a[0]=='apt-get' for a in self.commands))
        shared=self.root/'opt/limaffeine/shared'
        self.assertTrue(verify_bundle(shared))
        self.assertGreater(verify(shared,json.loads((shared/'engine_manifest.json').read_text()),installed_shared=True),0)
        with self.assertRaises(I.Blocked):self.inst.preflight()

    def test_foreign_cli_preserved(self):
        p=self.root/'usr/bin/lm';p.write_text('foreign')
        with self.assertRaisesRegex(I.Blocked,'Existing destination'):self.inst.apply()
        self.assertEqual(p.read_text(),'foreign');self.assertFalse(self.inst.attempted)

    def test_dangling_symlink_cli_preserved(self):
        p=self.root/'usr/local/bin/lm';p.symlink_to('/missing')
        with self.assertRaises(I.Blocked):self.inst.apply()
        self.assertTrue(p.is_symlink());self.assertFalse(self.inst.attempted)

    def test_foreign_unit_conflict(self):
        self.units='okx-grid-legacy.service enabled enabled\n'
        with self.assertRaisesRegex(I.Blocked,'Existing Limaffeine/legacy'):self.inst.apply()
        self.assertFalse(self.inst.attempted)

    def test_systemd_259_unfiltered_inventory(self):
        self.units='ssh.service enabled enabled\napt-daily.timer enabled enabled\n'
        self.fail_on=lambda a:a[:2]==('systemctl','list-unit-files') and any(x in a for x in I.PATTERNS)
        self.inst.preflight()
        queries=[a for a in self.commands if a[:2] in (('systemctl','list-unit-files'),('systemctl','list-units'))]
        self.assertEqual(len(queries),2)
        self.assertTrue(all(not any(x in a for x in I.PATTERNS) for a in queries))
        self.assertFalse(self.inst.attempted)

    def test_systemd_inventory_command_failure_is_fatal(self):
        for kind in ('list-unit-files','list-units'):
            with self.subTest(kind=kind):
                self.fail_on=lambda a:a[:2]==('systemctl',kind)
                with self.assertRaisesRegex(I.Blocked,'synthetic command failure'):
                    self.inst.preflight()
                self.assertFalse(self.inst.attempted)

    def test_unfiltered_inventory_detects_every_conflict_pattern(self):
        for kind in ('list-unit-files','list-units'):
            for unit in ('limaffeine-grid-btc.service','limaffeine-funding-collector.timer',
                         'observer-limaffeine-grid-btc-combined.service','okx-grid-old.service',
                         'okx-bot-old.service','okx-position-reader.service','okx-telegram-monitor.service',
                         'okx-funding-collector.timer','observer-okx-grid-old-combined.service',
                         'okx-vps-resource-collector.timer'):
                with self.subTest(kind=kind,unit=unit):
                    def run(*args, **kwargs):
                        if args[:2]==('systemctl',kind):
                            return 'ssh.service enabled enabled\n'+unit+' disabled enabled\n'
                        return self.run_fake(*args,**kwargs)
                    self.inst.run=run
                    with self.assertRaisesRegex(I.Blocked,'Existing Limaffeine/legacy'):
                        self.inst.preflight()
                    self.assertFalse(self.inst.attempted)

    def test_foreign_dropin_conflict(self):
        (self.root/I.UNIT_DIR/'limaffeine-grid-.service.d').mkdir()
        with self.assertRaises(I.Blocked):self.inst.apply()
        self.assertFalse(self.inst.attempted)

    def test_foreign_secret_not_overwritten(self):
        d=self.root/'etc/limaffeine';d.mkdir();p=d/'account.env';p.write_bytes(b'fixture only')
        with self.assertRaises(I.Blocked):self.inst.apply()
        self.assertEqual(p.read_bytes(),b'fixture only');self.assertFalse(self.inst.attempted)

    def test_symlink_directory_rejected(self):
        (self.root/'var/lib').rmdir();(self.root/'var/lib').symlink_to(self.root/'var/log')
        with self.assertRaisesRegex(I.Blocked,'Unsafe destination'):self.inst.apply()
        self.assertFalse(self.inst.attempted)

    def test_ubuntu_group_writable_log_parent_unused(self):
        log=self.root/'var/log';log.chmod(0o775)
        before=log.stat();self.inst.apply();self.inst.verify_files()
        self.assertEqual(stat.S_IMODE(log.stat().st_mode),0o775)
        self.assertEqual((log.stat().st_uid,log.stat().st_gid),(before.st_uid,before.st_gid))
        self.assertFalse(list(log.iterdir()))
        for name in ('logs','logs/resources','logs/telegram-io','logs/diagnostics'):
            p=self.root/'var/lib/limaffeine'/name
            self.assertEqual(stat.S_IMODE(p.stat().st_mode),0o700)
            self.assertEqual(p.stat().st_uid,self.root.stat().st_uid)

    def test_writable_required_parent_still_blocks(self):
        for name in ('opt','etc','var/lib','run','etc/systemd/system','etc/tmpfiles.d','usr/local/bin'):
            with self.subTest(name=name):
                p=self.root/name
                old=stat.S_IMODE(p.stat().st_mode)
                try:
                    p.chmod(0o775)
                    with self.assertRaisesRegex(I.Blocked,'Unsafe destination directory'):
                        self.inst.preflight()
                    self.assertFalse(self.inst.attempted)
                finally:p.chmod(old)

    def test_log_path_contract_matches_install_plan(self):
        for p in (paths.LOG,paths.RESOURCE_LOG,paths.TELEGRAM_IO_LOG,paths.DIAGNOSTICS_LOG):
            self.assertIn(str(p).lstrip('/'),I.DIRS)
        self.assertFalse(any(n.startswith('var/log/') for n in (*I.ROOTS,*I.DIRS,*self.plan)))

    def test_policy_opt_in(self):
        self.host.inspect.return_value=(False,True,True)
        with self.assertRaisesRegex(I.Blocked,'policy not verified'):self.inst.apply()
        self.assertFalse(self.inst.attempted)
        self.inst.preflight(allow_unhardened=True)
        self.assertFalse(self.inst.attempted)

    def test_explicit_apt_and_second_preflight(self):
        self.inst.apply(install_dependencies=True)
        self.assertEqual([a[:2] for a in self.commands if a[0]=='apt-get'],[('apt-get','update'),('apt-get','install')])
        self.assertEqual(self.host.inspect.call_count,2)

    def test_missing_ensurepip_blocks_without_apt(self):
        self.fail_on=lambda a:a[-1]=='import ensurepip'
        with self.assertRaises(I.Blocked):self.inst.apply()
        self.assertFalse(self.inst.attempted)

    def test_pip_failure_no_units_or_cli(self):
        self.fail_on=lambda a:'pip' in a and 'install' in a
        with self.assertRaises(I.Blocked):self.inst.apply()
        self.assertFalse((self.root/'usr/local/bin/lm').exists())
        self.assertFalse(list((self.root/I.UNIT_DIR).glob('*.service')))
        self.assertFalse(any(a[:2]==('systemctl','daemon-reload') for a in self.commands))
        self.assertTrue(self.inst.attempted)

    def test_systemd_failure_no_cli(self):
        self.fail_on=lambda a:a[0]=='systemd-analyze'
        with self.assertRaises(I.Blocked):self.inst.apply()
        self.assertFalse((self.root/'usr/local/bin/lm').exists())
        self.assertFalse(any(a[:2]==('systemctl','daemon-reload') for a in self.commands))

    def test_existing_file_race_fails_no_overwrite(self):
        self.inst.preflight();p=self.root/'usr/local/bin/lm';p.write_bytes(b'foreign')
        with self.assertRaises(FileExistsError):self.inst.create('usr/local/bin/lm',b'new',0o755)
        self.assertEqual(p.read_bytes(),b'foreign')

    def test_template_matches_manager_and_reader(self):
        import limaffeine_credentials as creds
        from okxbot import validated_newbot_env
        p=self.root/'account.env';p.write_bytes(I.ACCOUNT_TEMPLATE);p.chmod(0o600)
        with patch.object(paths,'ACCOUNT_ENV',p):
            with self.assertRaises(creds.CredentialsUnavailable):creds.load_account()
            p.write_bytes(I.ACCOUNT_TEMPLATE.replace(b'OKX_API_KEY=\n',b'OKX_API_KEY=fake\n').replace(b'OKX_API_SECRET=\n',b'OKX_API_SECRET=fake\n').replace(b'OKX_API_PASSPHRASE=\n',b'OKX_API_PASSPHRASE=fake\n'))
            with patch('okx_reader_diagnostics.reader_health',return_value={'scheduling':'priority'}):
                self.assertEqual(validated_newbot_env(p)[0]['OKX_API_KEY'],'fake')
                self.assertEqual(creds.load_account()['OKX_BROKER_TAG'],'79a884cba418BCDE')
                p.write_bytes(p.read_bytes().replace(b'OKX_BROKER_TAG=79a884cba418BCDE',b'OKX_BROKER_TAG='))
                self.assertEqual(creds.load_account()['OKX_BROKER_TAG'],'')
            example=(ROOT/'.env.example').read_text().splitlines()
            self.assertEqual([x for x in example if x.startswith('OKX_BROKER_TAG=')],['OKX_BROKER_TAG=79a884cba418BCDE'])

    def test_source_zip_pin_and_exact_extraction(self):
        z=build(self.root/'release.zip');out=self.root/'src';out.mkdir()
        with zipfile.ZipFile(z) as f:f.extractall(out)
        sha=hashlib.sha256(z.read_bytes()).hexdigest()
        self.assertEqual(I.source_inventory(out,z,sha),self.inventory)
        with self.assertRaisesRegex(I.Blocked,'SHA256'):I.source_inventory(out,z,'0'*64)
        p=out/'extra.py';p.write_text('pass')
        with self.assertRaisesRegex(I.Blocked,'inventory mismatch'):I.source_inventory(out,z,sha)
        p.unlink();(out/'README.md').write_text('drift')
        with self.assertRaisesRegex(I.Blocked,'Extracted source mismatch'):I.source_inventory(out,z,sha)

class FirstReader(unittest.IsolatedAsyncioTestCase):
    async def test_empty_boot_to_first_registration_over_real_unix_ipc(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);base=root/'instances';base.mkdir();reg=root/'registry.json';reg.write_text('{}')
            provider=NoHTTP();quota=NoQuota();quota.scheduling='priority'
            with patch.object(paths,'REGISTRY',reg),patch.object(paths,'INSTANCES',base):
                self.assertEqual(reader.load_registry(reg),[])
                with self.assertRaises(RegistryError):SharedReaderCore([],provider,quota,account_uid='FAKE')
                core=SharedReaderCore(reader.load_registry(reg),provider,quota,account_uid='FAKE',allow_empty_start=True)
                sock=root/'positions.sock';server=ReaderIPCServer(core,sock,registry_loader=lambda:reader.load_registry(reg))
                await server.start()
                async def ipc(obj):
                    r,w=await asyncio.open_unix_connection(str(sock));w.write((json.dumps(obj)+'\n').encode());await w.drain()
                    try:return json.loads(await asyncio.wait_for(r.readline(),2))
                    finally:w.close();await w.wait_closed()
                try:
                    health=await asyncio.to_thread(reader_health,str(sock));self.assertEqual(health['instruments'],[])
                    with self.assertRaisesRegex(RegistryError,'Unknown instrument'):
                        await core.request('BTC-USDT-SWAP',Priority.NORMAL,account_uid='FAKE')
                    request={'schema':1,'op':'refresh_registry','instrument':'BTC-USDT-SWAP','bot':'first'}
                    self.assertFalse((await ipc(request))['ok'])
                    bot=base/'first';bot.mkdir();(bot/'config.json').write_text('{"instrument":"BTC-USDT-SWAP"}')
                    reg.write_text(json.dumps({'first':{'path':str(bot),'service':'limaffeine-grid-first'}}))
                    self.assertTrue((await ipc(request))['ok'])
                    self.assertEqual(core.instruments,('BTC-USDT-SWAP',));self.assertEqual(provider.fetches,0);self.assertEqual(quota.takes,0)
                    # Wrong sibling path is NOT accepted just because registry moved.
                    bad=root/'bad';bad.mkdir();(bad/'config.json').write_text('{"instrument":"BTC-USDT-SWAP"}')
                    reg.write_text(json.dumps({'first':{'path':str(bad),'service':'limaffeine-grid-first'}}))
                    with self.assertRaisesRegex(ValueError,'Outside'):reader.load_registry(reg)
                finally:await server.close()

if __name__=='__main__':unittest.main()
