"""Offline-only contract tests. Fake credentials; no API or systemd operations."""
import ast
import json
import os
from decimal import Decimal
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import limaffeine_paths as paths
from limaffeine_credentials import load_account, CredentialsUnavailable, KEYS
import okx_setup
import okxbot
import okx_position_reader_service as reader
import okx_instance_discovery as discovery
from okx_funding_ledger import terminal_env_token, LedgerError
import okx_funding_collector as funding

GOOD = 'OKX_API_KEY=fake-key\nOKX_API_SECRET=fake-secret\nOKX_API_PASSPHRASE=fake-pass\n'

class AccountTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name); self.p=self.root/'account.env'
        p=patch.object(paths,'ACCOUNT_ENV',self.p); p.start(); self.addCleanup(p.stop)
        self.write(GOOD)
    def write(self,s):
        self.p.write_text(s); self.p.chmod(0o600)
    def test_shared_loader(self):
        expected=dict(zip(KEYS,('fake-key','fake-secret','fake-pass')))
        self.assertEqual(load_account(),expected)
        self.assertEqual(okx_setup.read_env(self.p),(expected,None))
        self.assertEqual(reader.read_credentials(self.p),list(expected.values()))
        self.assertEqual(funding.read_credentials(),expected)
        self.assertEqual(okxbot._account_env_file(),self.p)
        discovery._require_api_key(self.root/'nonexistent_bot')
    def test_cached_values_remain_usable(self):
        old=load_account(); self.p.unlink()
        self.assertEqual(old[KEYS[0]],'fake-key')
        with self.assertRaises(CredentialsUnavailable): load_account()
        self.write(GOOD.replace('fake-key','new-key'))
        self.assertEqual(load_account()[KEYS[0]],'new-key')
        self.assertEqual(old[KEYS[0]],'fake-key')
    def test_missing_no_environment_or_bot_fallback(self):
        self.p.unlink(); (self.root/'.env').write_text(GOOD)
        with patch.dict(os.environ,dict(zip(KEYS,('a','b','c')))):
            with self.assertRaises(CredentialsUnavailable): load_account()
            with self.assertRaises(CredentialsUnavailable): okx_setup.read_env(self.root/'.env')
    def test_alternate_even_identical(self):
        p=self.root/'other.env'; p.write_text(GOOD);p.chmod(0o600)
        with self.assertRaises(CredentialsUnavailable): reader.read_credentials(p)
    def test_empty(self):
        self.write(''); self.invalid()
    def test_missing_field(self):
        self.write(GOOD.split('OKX_API_PASSPHRASE')[0]); self.invalid()
    def test_duplicate(self):
        self.write(GOOD+'OKX_API_KEY=duplicate\n'); self.invalid()
    def test_demo(self):
        self.write(GOOD+'OKX_DEMO=1\n'); self.invalid()
    def test_permissions(self):
        self.p.chmod(0o644); self.invalid()
    def test_symlink(self):
        p=self.root/'target';self.p.rename(p);self.p.symlink_to(p);self.invalid()
    def test_hardlink(self):
        os.link(self.p,self.root/'link'); self.invalid()
    def test_fifo(self):
        self.p.unlink(); os.mkfifo(self.p,0o600); self.invalid()
    def test_settings_retained(self):
        self.write(GOOD+'OKX_BROKER_TAG=\nOKX_POSITION_READER_SOCKET=/test.sock\nOKX_DEMO=0\n')
        self.assertEqual(load_account()['OKX_BROKER_TAG'],'')
        self.assertEqual(load_account()['OKX_POSITION_READER_SOCKET'],'/test.sock')
    def test_invalid_error_sanitized(self):
        self.write(GOOD+'bad fake-secret\n')
        with self.assertRaises(CredentialsUnavailable) as cm:load_account()
        self.assertNotIn('fake-secret',str(cm.exception))
    def test_manager_requires_shared_reader(self):
        self.write(GOOD+f'OKX_POSITION_READER_SOCKET={okxbot.READER_SOCKET}\nOKX_POSITION_READER_QUOTA_SCHEDULING=priority\nOKX_POSITION_READER_PRIORITY_ACK=ALL_BOTS_PRIORITY_AWARE\n')
        with patch('okx_reader_diagnostics.reader_health',return_value={'scheduling':'priority'}):
            env,raw=okxbot.validated_newbot_env(self.p);self.assertIsNone(raw)
            self.assertEqual(env['OKX_POSITION_READER_PRIORITY_ACK'],'ALL_BOTS_PRIORITY_AWARE')
        with patch('okx_reader_diagnostics.reader_health',return_value={'scheduling':'mixed-fifo'}):
            with self.assertRaises(RuntimeError):okxbot.validated_newbot_env(self.p)
    def test_wizard_persist_has_no_secret_files(self):
        d=Decimal
        ctx=dict(coin='BTC',name='test',instrument='BTC-USDT-SWAP',upper=d('0'),price=d('100'),step=d('1'),tp=d('1'),qty=d('1'),ct=d('1'),lot=d('1'),min_contracts=d('1'),spec={},tick=d('0.1'),buys=1,real_tp=1,grids=3,maker=d('0.0002'),taker=d('0.0005'))
        out=self.root/'bot'
        # The previous release pins are deliberately NOT regenerated in this work patch.
        with patch.object(okx_setup,'verify_bundle'):
            okx_setup.persist(ctx,out,GOOD)
        self.assertFalse((out/'.env').exists())
        for f in out.rglob('*'):
            if f.is_file(): self.assertNotIn(b'fake-secret',f.read_bytes())
        self.assertFalse(json.loads((out/'config.json').read_text())['live_trading'])
    def test_funding_shared_proof(self):
        self.assertEqual(terminal_env_token(self.root/'a'),terminal_env_token(self.root/'b'))
        before=terminal_env_token(self.root/'a'); self.write(GOOD+'# new generation\n')
        self.assertNotEqual(before,terminal_env_token(self.root/'a'))
    def test_funding_inventory_and_ledger_binding(self):
        import hashlib
        base=self.root/'bots';base.mkdir();units=self.root/'units';units.mkdir()
        root=base/'btc';root.mkdir();(root/'state').mkdir()
        (root/'config.json').write_text(json.dumps(dict(instrument='BTC-USDT-SWAP',created_at=time.time()-120)))
        (units/'limaffeine-grid-btc.service').touch();reg=self.root/'registry.json'
        reg.write_text(json.dumps(dict(btc=dict(path=str(root),service='limaffeine-grid-btc'))))
        expected=hashlib.sha256(b'fake-key').hexdigest()
        bots,creds=funding.inventory(base,reg,units,expected)
        self.assertEqual(set(bots),{'BTC-USDT-SWAP'});self.assertEqual(creds[KEYS[0]],'fake-key')
        self.assertFalse((root/'.env').exists())
        self.write(GOOD.replace('fake-key','new-key'))
        with self.assertRaises(LedgerError):funding.inventory(base,reg,units,expected)
    def test_clone_no_env_write(self):
        tree=ast.parse(Path(okxbot.__file__).read_text())
        node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='cmd_clone')
        self.assertFalse(any(isinstance(n,ast.Constant) and n.value=='.env' for n in ast.walk(node)))
    def invalid(self):
        with self.assertRaises(CredentialsUnavailable):load_account()

if __name__=='__main__':unittest.main()
