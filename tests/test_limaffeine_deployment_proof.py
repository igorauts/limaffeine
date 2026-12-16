"""A8.3 receipt, maintenance scope and integrated transport tests; offline only."""
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from contextlib import ExitStack
from unittest.mock import patch
from tools import publish_limaffeine as pub
from tools.check_release_delta import isolated_git_environment


def setUpModule():
    fixture = isolated_git_environment()
    fixture.__enter__()
    unittest.addModuleCleanup(fixture.__exit__, None, None, None)

from tools import build_release_zip as builder
from tools.refresh_release_manifests import refresh


class Receipt(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name);self.backups=self.root/'backups';self.backups.mkdir(mode=0o700)
        self.boot='aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
        self.now=time.monotonic_ns()//1000
        self.blobs={'engine_manifest.json':(b'candidate manifest',0o644)}
        self.proof={'mode':'active-fleet-current-state-only','boot_id':self.boot,'registry_sha256':'b'*64,'fleet':{'limaffeine-grid-btc.service':{'MainPID':'100','InvocationID':'a'*32,'ExecMainStartTimestampMonotonic':'123','Restart':'on-failure','UnitFileState':'enabled'}},'R6':1,'funding':1,'terminal':[],'units':['limaffeine-grid-btc.service']}
        self.m={'mode':'active-fleet','release':'1.0.1','engine':'1.0.0','candidate_sha256':'a'*64,'parent':{'release':'1.0.0','commit':'1'*40,'asset_sha256':'b'*64}}
        self.raw=json.dumps(self.m).encode()
        self.before={'schema':1,'mode':'active-maintenance-before','manifest_sha256':pub.sha(self.raw),'candidate_sha256':self.m['candidate_sha256'],'parent':self.m['parent'],'captured_us':self.now-1000,'proof':self.proof}
        self.native=self.make_attempt('01',self.now-500)
        self.patcher=patch('okx_live_upgrade.boot_id',return_value=self.boot);self.boot_patch=self.patcher.start();self.addCleanup(self.patcher.stop)
    def make_attempt(self,label,stamp,complete=True):
        p=self.backups/(label+'-shared');p.mkdir(mode=0o700)
        (p/'attempt.json').write_text(json.dumps({'boot_id':self.boot,'monotonic_us':stamp}));(p/'attempt.json').chmod(0o644)
        if complete:
            (p/'complete').write_text('Shared runtime updated, no trading services changed\n');(p/'complete').chmod(0o644)
            (p/'activation.json').write_text(json.dumps({'manifest_sha256':pub.sha(self.blobs['engine_manifest.json'][0]),'boot_id':self.boot,'monotonic_us':stamp+10}));(p/'activation.json').chmod(0o644)
        return p
    def prove(self):return pub.native_activation(self.blobs,self.before,self.backups)
    def test_native_completed_after_capture(self):
        old={p.name:p.read_bytes() for p in self.native.iterdir()};result=self.prove();self.assertEqual(result['backup'],self.native.name);self.assertEqual(result['attempt_us'],self.now-500);self.assertEqual(old,{p.name:p.read_bytes() for p in self.native.iterdir()})
    def test_before_capture_not_accepted(self):
        self.before['captured_us']=self.now-300
        with self.assertRaisesRegex(pub.Blocked,'not after capture'):self.prove()
    def test_reboot_blocks(self):
        self.boot_patch.return_value='different'
        with self.assertRaisesRegex(pub.Blocked,'rebooted'):self.prove()
    def test_wrong_manifest_blocks(self):
        self.blobs['engine_manifest.json']=(b'new',0o644)
        with self.assertRaisesRegex(pub.Blocked,'Native activation mismatch'):self.prove()
    def test_latest_incomplete_attempt_blocks(self):
        self.make_attempt('02',self.now-200,False)
        with self.assertRaises(FileNotFoundError):self.prove()
    def test_unsafe_native_file_blocks(self):
        (self.native/'activation.json').chmod(0o666)
        with self.assertRaisesRegex(pub.Blocked,'Unsafe private receipt'):self.prove()
    def test_symlink_native_file_blocks(self):
        p=self.native/'complete';other=self.root/'outside';p.rename(other);p.symlink_to(other)
        with self.assertRaisesRegex(pub.Blocked,'Unsafe private receipt'):self.prove()
    def test_future_native_timestamp_blocks(self):
        self.make_attempt('02',self.now+100000000)
        with self.assertRaisesRegex(pub.Blocked,'Invalid native attempt timestamp'):self.prove()
    def test_ambiguous_native_attempt_blocks(self):
        self.make_attempt('02',self.now-500)
        with self.assertRaisesRegex(pub.Blocked,'Ambiguous native'):self.prove()
    def test_matching_pre_post_fleet(self):
        native=pub.native_activation
        with patch.object(pub,'native_activation',side_effect=lambda b,r:native(b,r,self.backups)),patch.object(pub,'current_fleet_proof',return_value=self.proof):
            self.assertEqual(pub.maintenance_proof(self.blobs,self.before)['mode'],'active-maintenance-no-restart')
    def test_changed_pid_invocation_registry_terminal_boot_or_units_blocks(self):
        for key,value in [('fleet',{}),('registry_sha256','c'*64),('terminal',['new']),('boot_id','new'),('units',[]),('R6',0),('funding',0)]:
            with self.subTest(key=key),patch.object(pub,'native_activation',return_value={'fixture':True}),patch.object(pub,'current_fleet_proof',return_value={**self.proof,key:value}):
                with self.assertRaisesRegex(pub.Blocked,'Protected fleet'):pub.maintenance_proof(self.blobs,self.before)
    def test_native_drift_during_current_audit(self):
        with patch.object(pub,'native_activation',side_effect=[{'one':1},{'two':2}]),patch.object(pub,'current_fleet_proof',return_value=self.proof):
            with self.assertRaisesRegex(pub.Blocked,'Native deployment changed'):pub.maintenance_proof(self.blobs,self.before)
    def test_receipt_sha_and_manifest_pins(self):
        directory=self.root/'limaffeine-deploy-test';directory.mkdir(mode=0o700);path=directory/'before.json'
        digest=pub.receipt_write(path,self.before);self.assertEqual(path.stat().st_mode&0o777,0o600)
        with patch.object(pub,'STAGE_ROOT',self.root):
            self.assertEqual(pub.read_before(path,digest,self.raw,self.m),self.before)
            with self.assertRaisesRegex(pub.Blocked,'pin mismatch'):pub.read_before(path,'c'*64,self.raw,self.m)
            with self.assertRaisesRegex(pub.Blocked,'identity mismatch'):pub.read_before(path,digest,b'different',self.m)
            with self.assertRaisesRegex(pub.Blocked,'identity mismatch'):pub.read_before(path,digest,self.raw,{**self.m,'candidate_sha256':'c'*64})
            path.chmod(0o644)
            with self.assertRaisesRegex(pub.Blocked,'Unsafe private receipt'):pub.read_before(path,digest,self.raw,self.m)
    def test_capture_writes_only_new_private_receipt(self):
        with patch.object(pub,'STAGE_ROOT',self.root),patch.object(pub,'verify_source'),patch.object(pub,'maintenance_parent',return_value=({'README.md':(b'parent',0o644)},{})),patch.object(pub,'current_fleet_proof',return_value=self.proof),patch.object(pub,'Remote') as remote:
            rec=pub.capture_before(self.raw,self.m,self.blobs,self.root/'unused.zip');remote.assert_not_called()
        files=list(self.root.glob('limaffeine-deploy-*/before.json'));self.assertEqual(len(files),1);self.assertEqual(files[0].stat().st_mode&0o777,0o600);self.assertEqual(json.loads(files[0].read_bytes()),rec)


class Scope(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory();cls.addClassCleanup(tmp.cleanup);cls.root=Path(tmp.name)
        cls.parent=builder.build(cls.root/'parent.zip');cls.parent_sha=pub.sha(cls.parent.read_bytes())
        r,e,_=pub.package(cls.parent,cls.parent_sha);cls.engine=e;cls.release='.'.join([*r.split('.')[:2],str(int(r.split('.')[-1])+1)])
        cls.m={'mode':'active-fleet','release':cls.release,'engine':e,'parent':{'release':r,'commit':'a'*40,'asset_sha256':cls.parent_sha}}
    def candidate(self,kind):
        tmp=tempfile.TemporaryDirectory(dir=self.root);self.addCleanup(tmp.cleanup);source=Path(tmp.name)/'source';shutil.copytree(pub.SOURCE,source,ignore=shutil.ignore_patterns('__pycache__','.git'))
        manager=source/'okx_manager_version.py';s=manager.read_text().replace('RELEASE_VERSION = '+repr(self.m['parent']['release']),'RELEASE_VERSION = '+repr(self.release)).replace("RELEASE_KIND = 'engine'","RELEASE_KIND = 'maintenance'");manager.write_text(s)
        if kind=='component':
            p=source/'deploy/reader/limaffeine-position-reader.service';p.write_text(p.read_text()+'\n# modified unit\n')
        refresh(source,pub.SOURCE/'engine_manifest.json')
        with patch.object(builder,'SOURCE',source):
            archive=builder.build(Path(tmp.name)/'candidate.zip')
        _,_,blobs=pub.package(archive,pub.sha(archive.read_bytes()))
        return source,blobs
    def engine_candidate(self,kind):
        tmp=tempfile.TemporaryDirectory(dir=self.root);self.addCleanup(tmp.cleanup);source=Path(tmp.name)/'source';shutil.copytree(pub.SOURCE,source,ignore=shutil.ignore_patterns('__pycache__','.git'))
        for name in ('okx_version.py','okx_manager_version.py'):
            p=source/name;raw=p.read_text()
            if name=='okx_manager_version.py':
                raw=raw.replace('RELEASE_VERSION = '+repr(self.m['parent']['release']),'RELEASE_VERSION = '+repr(self.release)).replace("RELEASE_KIND = 'maintenance'","RELEASE_KIND = 'engine'")
            else:raw=raw.replace(repr(self.engine),repr(self.release))
            p.write_text(raw)
        if kind=='reader':
            p=source/'okx_position_reader_core.py';p.write_text(p.read_text()+'\n# modified Reader dependency\n')
        if kind=='component':
            p=source/'deploy/reader/limaffeine-position-reader.service';p.write_text(p.read_text()+'\n# modified unit\n')
        refresh(source,pub.SOURCE/'engine_manifest.json')
        with patch.object(builder,'SOURCE',source):archive=builder.build(Path(tmp.name)/'candidate.zip')
        _,_,blobs=pub.package(archive,pub.sha(archive.read_bytes()))
        return source,blobs
    def test_real_engine_parent_and_candidate(self):
        source,blobs=self.engine_candidate('shared')
        with patch.object(pub,'SOURCE',source):
            prior,delta=pub.engine_parent({**self.m,'engine':self.release},self.parent,blobs)
        self.assertIn('okx_version.py',delta['changed']);self.assertIn('okx_bot.py',prior)
    def test_engine_reader_dependency_change_requires_separate_proof(self):
        source,blobs=self.engine_candidate('reader')
        with patch.object(pub,'SOURCE',source):
            with self.assertRaisesRegex(pub.Blocked,'Reader/dependency change'):pub.engine_parent({**self.m,'engine':self.release},self.parent,blobs)
    def test_engine_unit_change_requires_separate_proof(self):
        source,blobs=self.engine_candidate('component')
        with patch.object(pub,'SOURCE',source):
            with self.assertRaisesRegex(pub.Blocked,'separate component/system'):pub.engine_parent({**self.m,'engine':self.release},self.parent,blobs)

    def test_real_pinned_parent_and_maintenance_candidate(self):
        source,blobs=self.candidate('shared')
        with patch.object(pub,'SOURCE',source):
            prior,delta=pub.maintenance_parent(self.m,self.parent,blobs)
        self.assertIn('okx_manager_version.py',delta['changed']);self.assertIn('okx_bot.py',prior)
    def test_systemd_change_requires_separate_deployment(self):
        source,blobs=self.candidate('component')
        with patch.object(pub,'SOURCE',source):
            with self.assertRaisesRegex(pub.Blocked,'Component/system configuration change'):pub.maintenance_parent(self.m,self.parent,blobs)
    def test_engine_rollout_explicitly_blocked(self):
        source,blobs=self.candidate('shared')
        with patch.object(pub,'SOURCE',source),patch.object(pub,'parent_delta',return_value={}):
            with self.assertRaisesRegex(pub.Blocked,'ACTIVE_ENGINE_ROLLOUT_PROOF_NOT_IMPLEMENTED'):pub.maintenance_parent({**self.m,'engine':self.release},self.parent,blobs)


class IntegratedCLI(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name)
        self.bare=self.root/'bare.git';pub.command(['git','init','--bare','--initial-branch=main',self.bare])
        self.prior={'README.md':(b'old\n',0o644)};self.blobs={'README.md':(b'new\n',0o644)}
        old=self.root/'old';self.parent,self.tag=pub.stage_commit(old,self.prior,'Parent','v1.0.0',name='Fixture',email='fixture@example.invalid');pub.command(['git','push','--atomic',self.bare,'HEAD:refs/heads/main','refs/tags/v1.0.0'],old)
        self.archive=self.root/'candidate.zip';self.archive.write_bytes(b'synthetic candidate');self.m={'mode':'active-fleet','release':'1.0.1','engine':'1.0.0','repository':'igorauts/limaffeine','title':'Next','candidate_sha256':pub.sha(self.archive.read_bytes()),'parent':{'release':'1.0.0','commit':self.parent,'asset_sha256':'a'*64}}
        self.manifest=self.root/'manifest.json';self.manifest.write_text(json.dumps(self.m));self.dep=self.root/'before.json';self.dep.write_text('{}');self.dep_sha=pub.sha(self.dep.read_bytes());self.proof={'mode':'active-maintenance-no-restart','fixture':True};self.delta={'added':[],'removed':[],'changed':['README.md']}
        self.old={'tag_name':'v1.0.0','id':1,'draft':False,'prerelease':False,'assets':[{'name':'limaffeine_v1.0.0_final.zip'}]}
        outer=self
        class Remote(pub.Remote):
            def __init__(inner):super().__init__(outer.m);inner.url=str(outer.bare);inner.new=None;inner.writes=[];inner.asset_bytes=None
            def identity(inner):return {'login':'igorauts','id':123}
            def releases(inner):return [outer.old]+([inner.new] if inner.new else [])
            def api(inner,path,*args):
                if args:
                    inner.writes.append('create');inner.new={'id':2,'tag_name':inner.tag,'name':'Next','body':'notes','draft':True,'prerelease':False,'assets':[]};return inner.new
                if path.endswith('/latest'):return inner.new if inner.new and not inner.new['draft'] else outer.old
                return inner.new
            def gh(inner,*args,**kwargs):
                op=args[1]
                if op=='upload':inner.writes.append(op);inner.asset_bytes=Path(args[3]).read_bytes();inner.new['assets']=[{'name':inner.asset}]
                elif op=='download':
                    pattern=args[args.index('--pattern')+1];directory=Path(args[args.index('--dir')+1]);(directory/pattern).write_bytes(b'parent fixture' if pattern!=inner.asset else inner.asset_bytes)
                elif op=='edit':inner.writes.append(op);inner.new['draft']=False
                else:raise AssertionError(op)
        self.remote=Remote();self.stack=ExitStack();self.addCleanup(self.stack.close)
        def mock(name,**kw):return self.stack.enter_context(patch.object(pub,name,**kw))
        mock('STAGE_ROOT',new=self.root);mock('guard_environment');mock('plan',return_value=(self.m,self.blobs,'notes'));mock('read_before',return_value={'fixture':'before'});mock('maintenance_parent',return_value=(self.prior,self.delta));mock('parent_delta',return_value=self.delta);mock('Remote',return_value=self.remote)
        self.check=mock('maintenance_proof',return_value=self.proof)
        mock('private_directory',side_effect=lambda p,prefix:p);mock('private_read',side_effect=lambda p:pub.regular(p))
        self.stack.enter_context(patch.object(pub.os,'geteuid',return_value=0))
    def args(self,*args):return [*args,'--manifest',str(self.manifest),'--candidate',str(self.archive),'--deployment-receipt',str(self.dep),'--deployment-sha256',self.dep_sha]
    def stage(self):
        pub.main(self.args('--stage'));work=next(self.root.glob('limaffeine-publish-*'));raw=(work/'publication.json').read_bytes();r=json.loads(raw);return work,pub.sha(raw),r
    def test_stage_resume_and_repeat(self):
        work,digest,r=self.stage();self.assertEqual(self.remote.writes,[]);self.assertEqual(self.remote.stable_refs(),r['prior_refs']);self.assertEqual(r['deployment_sha256'],self.dep_sha)
        pub.main(self.args('--resume',str(work),'--receipt-sha256',digest));self.assertEqual(self.remote.writes,['create','upload','edit']);self.assertTrue(self.remote.exact_refs(r));self.assertGreaterEqual(self.check.call_count,7)
        pub.main(self.args('--resume',str(work),'--receipt-sha256',digest));self.assertEqual(self.remote.writes,['create','upload','edit'])
    def test_changed_proof_before_resume_no_push(self):
        work,digest,r=self.stage();self.check.return_value={'changed':True}
        with self.assertRaisesRegex(pub.Blocked,'Stage manifest/proof drift'):pub.main(self.args('--resume',str(work),'--receipt-sha256',digest))
        self.assertEqual(self.remote.stable_refs(),r['prior_refs']);self.assertEqual(self.remote.writes,[])
    def test_receipt_pin_mismatch_no_push(self):
        work,digest,r=self.stage()
        with self.assertRaisesRegex(pub.Blocked,'Stage receipt pin mismatch'):pub.main(self.args('--resume',str(work),'--receipt-sha256','b'*64))
        self.assertEqual(self.remote.stable_refs(),r['prior_refs']);self.assertEqual(self.remote.writes,[])
    def test_drift_immediately_before_push_blocks(self):
        work,digest,r=self.stage();self.check.side_effect=[self.proof,self.proof,{'changed':True}]
        with self.assertRaisesRegex(pub.Blocked,'Local proof changed'):pub.main(self.args('--resume',str(work),'--receipt-sha256',digest))
        self.assertEqual(self.remote.stable_refs(),r['prior_refs']);self.assertEqual(self.remote.writes,[])
    def test_drift_after_push_before_draft_blocks(self):
        work,digest,r=self.stage();self.check.side_effect=[self.proof,self.proof,self.proof,{'changed':True}]
        with self.assertRaisesRegex(pub.Blocked,'Local proof changed'):pub.main(self.args('--resume',str(work),'--receipt-sha256',digest))
        self.assertTrue(self.remote.exact_refs(r));self.assertEqual(self.remote.writes,[])


if __name__=='__main__':unittest.main()
