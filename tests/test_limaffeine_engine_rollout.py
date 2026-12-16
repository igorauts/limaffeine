"""Offline proof contracts: actual private receipts, synthetic systemd, local Git."""
import copy
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import ExitStack
import limaffeine_paths as paths
import okx_live_upgrade as upgrade
from tools import publish_limaffeine as pub
from tools.check_release_delta import isolated_git_environment


def setUpModule():
    fixture = isolated_git_environment()
    fixture.__enter__()
    unittest.addModuleCleanup(fixture.__exit__, None, None, None)

from tests import test_limaffeine_deployment_proof as previous


def identity(pid, stamp):
    return {'MainPID':str(pid),'InvocationID':format(pid,'032x'),
            'ExecMainStartTimestampMonotonic':str(stamp),'Restart':'on-failure','UnitFileState':'enabled'}


class Rollout(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name)
        self.backups=self.root/'backups';self.backups.mkdir(mode=0o700)
        self.stage=self.root/'stage';self.stage.mkdir();(self.stage/'engine_manifest.json').write_text('{"current_version":"1.1.0"}')
        self.blobs={'engine_manifest.json':((self.stage/'engine_manifest.json').read_bytes(),0o644)}
        self.boot='aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee';self.candidate='a'*64
        self.now=time.monotonic_ns()//1000-1000000
        self.tg=paths.TELEGRAM_UNIT;self.eth=paths.GRID_PREFIX+'eth.service';self.btc=paths.GRID_PREFIX+'btc.service'
        self.meta={self.eth:{'version':'1.0.0','instrument':'ETH-USDT-SWAP'},self.btc:{'version':'0.9.0','instrument':'BTC-USDT-SWAP'}}
        self.old={self.tg:identity(11,self.now-100),self.eth:identity(12,self.now-100),self.btc:identity(13,self.now-100),paths.READER_UNIT:identity(14,self.now-100)}
        self.new=copy.deepcopy(self.old)
        for i,u in enumerate((self.tg,self.eth,self.btc)):self.new[u]=identity(21+i,self.now+30+i*30)
        common={'mode':'active-fleet-current-state-only','boot_id':self.boot,'registry_sha256':'b'*64,'R6':2,'funding':2,'terminal':[],'units':sorted(self.old)}
        self.before={'captured_us':self.now,'candidate_sha256':self.candidate,'proof':{**common,'fleet':self.old,'active_engines':self.meta}}
        self.current={**common,'fleet':self.new,'active_engines':{u:{**m,'version':'1.1.0'} for u,m in self.meta.items()}}
        self.activation={'activation':{'monotonic_us':self.now+10}}
        self.stack=ExitStack();self.addCleanup(self.stack.close)
        for k,v in {'ROLLOUT_PROOF':True,'BACKUPS':self.backups,'STAGE':self.stage,'PACKAGE_SHA256':self.candidate,'NEW_VERSION':'1.1.0','boot_id':lambda:self.boot}.items():self.stack.enter_context(patch.object(upgrade,k,v))
    def write(self,u,i,*,complete=True,audit='STRICT'):
        meta=self.meta.get(u,{});kind='telegram' if u==self.tg else 'engine'
        with patch.object(upgrade,'rollout_identity',return_value=self.old[u]),patch.object(upgrade.time,'monotonic_ns',return_value=(self.now+20+i*30)*1000):
            rec=upgrade.rollout_begin(u,kind,old_engine=meta.get('version'),instrument=meta.get('instrument'))
        if complete:
            with patch.object(upgrade,'rollout_identity',return_value=self.new[u]),patch.object(upgrade.time,'monotonic_ns',return_value=(self.now+35+i*30)*1000):
                upgrade.rollout_finish(rec,audit=None if kind=='telegram' else audit)
        return rec[0]
    def all(self):return [self.write(u,i) for i,u in enumerate((self.tg,self.eth,self.btc))]
    def records(self):return pub.native_rollout_records(self.before,self.blobs,self.backups)
    def prove(self,rows=None):return pub.verify_engine_transitions(self.before,self.current,self.activation,self.records() if rows is None else rows,'1.1.0')
    def test_real_receipt_roundtrip(self):
        dirs=self.all();r=self.prove();self.assertEqual(r['mode'],'active-engine-sequential');self.assertEqual(len(r['transitions']),3)
        self.assertTrue(all((d/'complete.json').stat().st_mode&0o777==0o600 for d in dirs))
    def test_missing_receipt(self):
        self.write(self.tg,0);self.write(self.eth,1)
        with self.assertRaisesRegex(pub.Blocked,'Missing, duplicate'):self.prove()
    def test_incomplete_receipt(self):
        self.write(self.tg,0,complete=False)
        with self.assertRaises(FileNotFoundError):self.records()
    def test_pin_mismatch(self):
        self.all();self.before['candidate_sha256']='c'*64
        with self.assertRaisesRegex(pub.Blocked,'candidate/unit mismatch'):self.records()
    def test_tampered_attempt(self):
        d=self.all()[0];p=d/'attempt.json';p.write_bytes(p.read_bytes()+b' ')
        with self.assertRaisesRegex(pub.Blocked,'completion mismatch'):self.records()
    def test_unsafe_receipt_mode(self):
        d=self.all()[0];(d/'complete.json').chmod(0o644)
        with self.assertRaisesRegex(pub.Blocked,'Unsafe private receipt'):self.records()
    def test_non_target_reader_unchanged(self):
        self.all();self.new[paths.READER_UNIT]=identity(99,self.now+200)
        with self.assertRaisesRegex(pub.Blocked,'Non-rollout protected'):self.prove()
    def test_unexpected_post_restart(self):
        self.all();self.new[self.eth]=identity(99,self.now+200)
        with self.assertRaisesRegex(pub.Blocked,'service identity mismatch'):self.prove()
    def test_incomplete_engine_version(self):
        self.all();self.current['active_engines'][self.eth]['version']='1.0.0'
        with self.assertRaisesRegex(pub.Blocked,'Incomplete or unexpected'):self.prove()
    def test_btc_last_by_instrument(self):
        self.all();rows=self.records()
        # Rename instruments in both snapshots and corresponding receipts;
        # bot name itself must not drive BTC-last check.
        for u,instrument in [(self.eth,'BTC-USDT-SWAP'),(self.btc,'ETH-USDT-SWAP')]:
            self.meta[u]['instrument']=instrument;self.current['active_engines'][u]['instrument']=instrument
            next(r for r in rows if r['attempt']['unit']==u)['attempt']['instrument']=instrument
        with self.assertRaisesRegex(pub.Blocked,'BTC must be last'):self.prove(rows)
    def test_overlap(self):
        self.all();rows=self.records();rows[1]['attempt']['started_us']=rows[0]['complete']['completed_us']
        with self.assertRaisesRegex(pub.Blocked,'Overlapping'):self.prove(rows)
    def test_telegram_first(self):
        self.all();rows=self.records()
        with self.assertRaisesRegex(pub.Blocked,'Telegram reload must precede'):self.prove([rows[1],rows[0],rows[2]])
    def test_registry_change(self):
        self.all();self.current['registry_sha256']='changed'
        with self.assertRaisesRegex(pub.Blocked,'Fleet inventory/registry/boot'):self.prove()
    def test_duplicate_attempt(self):
        self.all();rows=self.records()
        with self.assertRaisesRegex(pub.Blocked,'Missing, duplicate'):self.prove(rows+[rows[1]])
    def test_missing_audit_no_complete(self):
        with self.assertRaisesRegex(RuntimeError,'GET-only'):self.write(self.eth,1,audit=None)
        self.assertEqual(len(list(self.backups.glob('*/attempt.json'))),1)
        self.assertEqual(list(self.backups.glob('*/complete.json')),[])
    def test_pid_mismatch_before_stop_no_attempt(self):
        with patch.object(upgrade,'rollout_identity',return_value=self.old[self.eth]):
            with self.assertRaisesRegex(RuntimeError,'PID changed'):upgrade.rollout_begin(self.eth,'engine',expected_pid=999)
        self.assertEqual(list(self.backups.iterdir()),[])
    def test_pid_mismatch_after_start_no_complete(self):
        with patch.object(upgrade,'rollout_identity',return_value=self.old[self.eth]),patch.object(upgrade.time,'monotonic_ns',return_value=(self.now+20)*1000):
            r=upgrade.rollout_begin(self.eth,'engine')
        with patch.object(upgrade,'rollout_identity',return_value=self.new[self.eth]):
            with self.assertRaisesRegex(RuntimeError,'completion identity mismatch'):upgrade.rollout_finish(r,audit='STRICT',expected_pid=999)
        self.assertFalse((r[0]/'complete.json').exists())
    def test_native_attempt_changed_before_finish(self):
        with patch.object(upgrade,'rollout_identity',return_value=self.old[self.eth]),patch.object(upgrade.time,'monotonic_ns',return_value=(self.now+20)*1000):
            r=upgrade.rollout_begin(self.eth,'engine')
        p=r[0]/'attempt.json';a=json.loads(p.read_bytes());a['new_engine']='different';p.write_text(json.dumps(a))
        with patch.object(upgrade,'rollout_identity',return_value=self.new[self.eth]):
            with self.assertRaisesRegex(RuntimeError,'attempt changed'):upgrade.rollout_finish(r,audit='STRICT')
        self.assertFalse((r[0]/'complete.json').exists())
    def test_engine_capture_and_read_mode_binding(self):
        m={'mode':'active-fleet','release':'1.1.0','engine':'1.1.0','candidate_sha256':self.candidate,'parent':{'release':'1.0.0','asset_sha256':'a'*64,'commit':'b'*40}}
        raw=json.dumps(m).encode()
        with patch.object(pub,'STAGE_ROOT',self.root),patch.object(pub,'verify_source'),patch.object(pub,'engine_parent',return_value=({'README.md':(b'parent',0o644)},{})),patch.object(pub,'current_fleet_proof',return_value=self.before['proof']),patch.object(pub,'Remote') as remote:
            record=pub.capture_before(raw,m,self.blobs,self.root/'parent.zip');remote.assert_not_called()
            path=next(self.root.glob('limaffeine-deploy-*/before.json'));digest=pub.sha(path.read_bytes())
            self.assertEqual(record['mode'],'active-engine-before');self.assertEqual(pub.read_before(path,digest,raw,m),record)
            with self.assertRaisesRegex(pub.Blocked,'identity mismatch'):pub.read_before(path,digest,raw,{**m,'engine':'1.0.0'})

    def test_disabled_no_receipt(self):
        with patch.object(upgrade,'ROLLOUT_PROOF',False):self.assertIsNone(upgrade.rollout_begin(self.eth,'engine'))
        self.assertEqual(list(self.backups.iterdir()),[])
    def test_full_proof_rechecks_receipts_and_current(self):
        self.all();rows=self.records()
        with patch.object(pub,'native_activation',return_value=self.activation),patch.object(pub,'native_rollout_records',return_value=rows),patch.object(pub,'current_fleet_proof',return_value=self.current),patch.object(upgrade,'verify_telegram_after_shared') as tg:
            self.assertEqual(pub.engine_rollout_proof(self.blobs,self.before)['mode'],'active-engine-sequential');tg.assert_called_once()
    def test_full_proof_blocks_drift(self):
        self.all();rows=self.records()
        with patch.object(pub,'native_activation',return_value=self.activation),patch.object(pub,'native_rollout_records',side_effect=[rows,[]]),patch.object(pub,'current_fleet_proof',return_value=self.current),patch.object(upgrade,'verify_telegram_after_shared'):
            with self.assertRaisesRegex(pub.Blocked,'Deployment changed'):pub.engine_rollout_proof(self.blobs,self.before)


class EngineCLI(previous.IntegratedCLI):
    """Same real Git transport fixtures with engine-specific proof selection."""
    def setUp(self):
        super().setUp();self.m['engine']=self.m['release'];self.manifest.write_text(json.dumps(self.m))
        self.proof={'mode':'active-engine-sequential','fixture':True}
        self.stack.enter_context(patch.object(pub,'engine_parent',return_value=(self.prior,self.delta)))
        self.check=self.stack.enter_context(patch.object(pub,'engine_rollout_proof',return_value=self.proof))


if __name__=='__main__':unittest.main()
