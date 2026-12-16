"""Publisher transport tests: local bare Git and synthetic GitHub only."""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from tools import publish_limaffeine as pub
from tools.check_release_delta import isolated_git_environment


def setUpModule():
    fixture = isolated_git_environment()
    fixture.__enter__()
    unittest.addModuleCleanup(fixture.__exit__, None, None, None)

from tools.build_release_zip import build
from tools import build_release_zip as builder
from tools.refresh_release_manifests import refresh
from okx_manager_version import RELEASE_VERSION
from okx_version import ENGINE_VERSION


class FakeRemote(pub.Remote):
    def __init__(self,m,bare):
        super().__init__(m);self.url=str(bare);self.release=None;self.uploaded=None;self.writes=[];self.corrupt=False
    def identity(self):return {'login':'igorauts','id':123}
    def releases(self):return [] if self.release is None else [self.release]
    def api(self,path,*args):
        if args:
            assert self.release is None and 'POST' in args
            self.writes.append('create'); self.release={'id':123,'tag_name':self.tag,'name':self.m['title'],'body':'notes','prerelease':False,'draft':True,'assets':[]}
        assert self.release is not None
        return self.release
    def gh(self,*args,**kw):
        assert '--repo' in args and args[args.index('--repo')+1]==self.repo
        op=args[1];self.writes.append(op) if op!='download' else None
        if op=='upload':
            self.uploaded=Path(args[3]).read_bytes();self.release['assets']=[{'name':self.asset,'id':222}]
        elif op=='download':
            (Path(args[args.index('--dir')+1])/self.asset).write_bytes(b'bad' if self.corrupt else self.uploaded)
        elif op=='edit':self.release['draft']=False
        else:raise AssertionError(op)

class ReleaseInventory(unittest.TestCase):
    """Exercise real Remote/command parsing, with captured gh-style output only."""
    def setUp(self):
        self.remote=pub.Remote({'repository':'igorauts/limaffeine','release':'0.1.0'})
        self.args=['gh','api','--hostname','github.com','--paginate','repos/igorauts/limaffeine/releases?per_page=100']
    def row(self,i,**changes):
        return dict({'id':i,'tag_name':f'v0.0.{i}','draft':False,'prerelease':False,'assets':[]},**changes)
    def read(self,raw,code=0):
        cp=pub.subprocess.CompletedProcess(self.args,code,raw,b'fixture stderr')
        with patch.object(pub.subprocess,'run',return_value=cp) as run:
            try:return self.remote.releases()
            finally:self.assertEqual(run.call_args.args[0],self.args)
    def test_empty(self):
        self.assertEqual(self.read(b'[]\n'),[])
    def test_multiple_pages_joined_by_gh(self):
        rows=[self.row(i) for i in range(1,101)]+[self.row(101,draft=True)]
        self.assertEqual(self.read(json.dumps(rows).encode()),rows)
    def test_draft_blocks_initial(self):
        with patch.object(self.remote,'identity'),patch.object(self.remote,'refs',return_value={}),patch.object(pub.subprocess,'run',return_value=pub.subprocess.CompletedProcess(self.args,0,json.dumps([self.row(1,draft=True)]).encode(),b'')):
            with self.assertRaisesRegex(pub.Blocked,'Repository not empty'):self.remote.initial()
    def test_empty_or_truncated_output_is_not_empty_inventory(self):
        for raw in (b'',b'[{"id":1}',b'[]garbage',b'[][]'):
            with self.subTest(raw=raw),self.assertRaises(ValueError):self.read(raw)
    def test_wrong_shape_or_missing_identity(self):
        for rows in ({'message':'Not Found'},None,[[]],[{}],[self.row(1,id=True)],[self.row(1,tag_name='')],[self.row(1,draft=None)],[self.row(1,prerelease='false')]):
            with self.subTest(rows=rows),self.assertRaisesRegex(pub.Blocked,'Invalid release inventory'):self.read(json.dumps(rows).encode())
    def test_duplicate_json_key_rejected(self):
        with self.assertRaisesRegex(pub.Blocked,'Duplicate JSON key'):self.read(b'[{"id":1,"id":2}]')
    def test_duplicate_release_id_rejected(self):
        with self.assertRaisesRegex(pub.Blocked,'Duplicate release IDs'):self.read(json.dumps([self.row(1),self.row(1,tag_name='other')]).encode())
    def test_partial_or_empty_output_with_gh_failure_rejected(self):
        for raw in (b'[]',b'[{"id":1}'):
            with self.subTest(raw=raw),self.assertRaisesRegex(pub.Blocked,'gh api failed'):
                self.read(raw,code=1)


class Transport(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.work=Path(self.tmp.name);bare=self.work/'bare.git'
        pub.command(['git','init','--bare','--initial-branch=main',bare])
        self.m={'repository':'igorauts/limaffeine','release':'1.2.3','title':'Test title'}
        self.remote=FakeRemote(self.m,bare)
        self.blobs={'README.md':(b'notes',0o644),'tools/x':(b'#!/bin/sh\n',0o755)}
        self.remote.initial()
        c,t=pub.stage_commit(self.work/'repo',self.blobs,'Test title',self.remote.tag,name='Synthetic',email='synthetic@example.invalid')
        self.asset=b'synthetic archive';(self.work/self.remote.asset).write_bytes(self.asset)
        self.receipt={'commit':c,'tag_oid':t,'asset_sha256':pub.sha(self.asset)}
    def test_initial_local_stage_and_modes(self):
        self.assertEqual(self.remote.refs(),{});self.assertEqual(self.remote.writes,[])
        pub.verify_stage(self.work/'repo',self.blobs,self.receipt['commit'],self.remote.tag,self.receipt['tag_oid'])
    def test_atomic_publish_and_idempotent_resume(self):
        self.remote.publish(self.work,self.receipt,'notes');self.assertTrue(self.remote.exact_refs(self.receipt));self.assertFalse(self.remote.release['draft'])
        self.assertEqual(self.remote.writes,['create','upload','edit'])
        self.remote.publish(self.work,self.receipt,'notes');self.assertEqual(self.remote.writes,['create','upload','edit'])
    def test_resume_after_atomic_push(self):
        pub.command(['git','push','--atomic',self.remote.url,'HEAD:refs/heads/main','refs/tags/'+self.remote.tag+':refs/tags/'+self.remote.tag],self.work/'repo')
        self.remote.publish(self.work,self.receipt,'notes');self.assertEqual(self.remote.writes,['create','upload','edit'])
    def test_corrupt_asset_keeps_draft_and_resume(self):
        self.remote.corrupt=True
        with self.assertRaisesRegex(pub.Blocked,'Remote asset SHA mismatch'):self.remote.publish(self.work,self.receipt,'notes')
        self.assertTrue(self.remote.release['draft']);self.assertEqual(self.remote.writes,['create','upload'])
        self.remote.corrupt=False;self.remote.publish(self.work,self.receipt,'notes');self.assertEqual(self.remote.writes,['create','upload','edit'])
    def test_unexpected_remote_ref_blocks(self):
        pub.command(['git','push',self.remote.url,'HEAD:refs/heads/other'],self.work/'repo')
        with self.assertRaisesRegex(pub.Blocked,'Unexpected remote refs'):self.remote.publish(self.work,self.receipt,'notes')
        self.assertEqual(self.remote.writes,[])
    def test_stage_drift_blocks(self):
        (self.work/'repo'/'README.md').write_bytes(b'drift')
        with self.assertRaisesRegex(pub.Blocked,'Stage tree drift'):pub.verify_stage(self.work/'repo',self.blobs,self.receipt['commit'],self.remote.tag,self.receipt['tag_oid'])
    def test_wrong_notes_blocks_resume(self):
        self.remote.publish(self.work,self.receipt,'notes');self.remote.release['body']='drift'
        with self.assertRaisesRegex(pub.Blocked,'Release identity mismatch'):self.remote.publish(self.work,self.receipt,'notes')
    def test_initial_refusal_after_publish(self):
        self.remote.publish(self.work,self.receipt,'notes')
        with self.assertRaisesRegex(pub.Blocked,'Repository not empty'):self.remote.initial()


class InitialLiveCLI(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name)
        bare=self.root/'bare.git';pub.command(['git','init','--bare','--initial-branch=main',bare])
        self.archive=self.root/'candidate.zip';self.archive.write_bytes(b'fixture candidate')
        self.m={'mode':'initial-live','repository':'igorauts/limaffeine','release':'0.1.0','engine':'0.1.0','parent':None,'title':'Initial','candidate_sha256':pub.sha(self.archive.read_bytes())}
        self.manifest=self.root/'manifest';self.manifest.write_text(json.dumps(self.m))
        self.blobs={'README.md':(b'notes',0o644)}
        self.proof={'mode':'initial-live','fleet':{'bot':{'MainPID':'5'}},'terminal':['old'],'R6':1,'funding':1}
        self.remote=FakeRemote(self.m,bare)
        from contextlib import ExitStack
        stack=ExitStack();self.addCleanup(stack.close)
        def mock(name,**kw):return stack.enter_context(patch.object(pub,name,**kw))
        mock('STAGE_ROOT',new=self.root);mock('guard_environment');mock('plan',return_value=(self.m,self.blobs,'notes'));mock('Remote',return_value=self.remote)
        self.check=mock('initial_live_proof',return_value=self.proof)
        self.empty=mock('installed_empty_proof',side_effect=AssertionError('wrong proof'))
        stack.enter_context(patch.object(pub.os,'geteuid',return_value=0))
        mock('private_directory',side_effect=lambda p,prefix:p);mock('private_read',side_effect=lambda p:pub.regular(p))
    def args(self,*args):return [*args,'--manifest',str(self.manifest),'--candidate',str(self.archive)]
    def stage(self):
        pub.main(self.args('--stage'));work=next(self.root.glob('limaffeine-publish-*'));raw=(work/'publication.json').read_bytes()
        self.assertEqual(self.remote.refs(),{});self.assertEqual(self.remote.writes,[]);self.assertEqual(json.loads(raw)['proof'],self.proof)
        return work,pub.sha(raw)
    def test_stage_resume_and_idempotence(self):
        work,digest=self.stage();args=self.args('--resume',str(work),'--receipt-sha256',digest)
        pub.main(args);pub.main(args)
        self.assertEqual(self.remote.writes,['create','upload','edit']);self.assertFalse(self.remote.release['draft']);self.assertGreaterEqual(self.check.call_count,7);self.empty.assert_not_called()
    def test_changed_fleet_blocks_resume(self):
        work,digest=self.stage();self.check.return_value={**self.proof,'fleet':{}}
        with self.assertRaisesRegex(pub.Blocked,'Stage manifest/proof drift'):
            pub.main(self.args('--resume',str(work),'--receipt-sha256',digest))
        self.assertEqual(self.remote.refs(),{});self.assertEqual(self.remote.writes,[])
    def test_drift_immediately_before_push(self):
        work,digest=self.stage();self.check.side_effect=[self.proof,self.proof,{'changed':True}]
        with self.assertRaisesRegex(pub.Blocked,'Local proof changed'):
            pub.main(self.args('--resume',str(work),'--receipt-sha256',digest))
        self.assertEqual(self.remote.refs(),{});self.assertEqual(self.remote.writes,[])
    def test_nonempty_repo_blocks_first_stage(self):
        other=self.root/'other';pub.stage_commit(other,self.blobs,'Other','v9.9.9',name='Fixture',email='fixture@example.invalid');pub.command(['git','push',self.remote.url,'HEAD:refs/heads/main'],other)
        with self.assertRaisesRegex(pub.Blocked,'Repository not empty'):pub.main(self.args('--stage'))
        self.assertEqual(self.remote.writes,[])
    def test_audit_has_no_remote(self):
        with patch.object(pub,'Remote') as remote:
            pub.main(self.args('--audit-active'));remote.assert_not_called()

class Contract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory();cls.addClassCleanup(cls.tmp.cleanup)
        # Initial-release tests must use an explicit initial source fixture even
        # when the package under test is a later maintenance release.
        source=Path(cls.tmp.name)/'initial-source'
        shutil.copytree(pub.SOURCE,source,ignore=shutil.ignore_patterns('__pycache__','.git'))
        manager=source/'okx_manager_version.py'
        manager.write_text(manager.read_text().replace('RELEASE_VERSION = '+repr(RELEASE_VERSION),'RELEASE_VERSION = '+repr(ENGINE_VERSION)).replace("RELEASE_KIND = 'maintenance'","RELEASE_KIND = 'engine'"))
        refresh(source,initial=True)
        with patch.object(builder,'SOURCE',source):cls.archive=build(Path(cls.tmp.name)/'candidate.zip')
        cls.digest=pub.sha(cls.archive.read_bytes())
        release,engine,cls.blobs=pub.package(cls.archive,cls.digest)
        cls.m={'schema':1,'repository':'igorauts/limaffeine','repository_id':1,'mode':'initial-empty','candidate_sha256':cls.digest,'release':release,'engine':engine,'title':'Synthetic release','notes_path':'README.md','notes_sha256':pub.sha(cls.blobs['README.md'][0]),'parent':None}
    def manifest(self,**changes):return json.dumps(dict(self.m,**changes)).encode()
    def test_manifest(self):self.assertEqual(pub.plan(self.manifest(),self.archive)[0],self.m)
    def test_old_repo_rejected(self):
        with self.assertRaisesRegex(pub.Blocked,'Unexpected publication target'):pub.plan(self.manifest(repository='igorauts/okxbot'),self.archive)
    def test_initial_live_manifest(self):
        self.assertEqual(pub.plan(self.manifest(mode='initial-live'),self.archive)[0]['mode'],'initial-live')
        with self.assertRaisesRegex(pub.Blocked,'Initial release history'):
            pub.plan(self.manifest(mode='initial-live',parent={}),self.archive)
    def test_wrong_sha(self):
        with self.assertRaisesRegex(pub.Blocked,'Candidate SHA mismatch'):pub.plan(self.manifest(candidate_sha256='0'*64),self.archive)
    def test_wrong_notes(self):
        with self.assertRaisesRegex(pub.Blocked,'Release notes pin mismatch'):pub.plan(self.manifest(notes_sha256='0'*64),self.archive)
    def test_initial_no_parent(self):
        with self.assertRaisesRegex(pub.Blocked,'Initial release history'):pub.plan(self.manifest(parent={}),self.archive)
    def test_active_requires_parent(self):
        with self.assertRaisesRegex(pub.Blocked,'Parent pin required'):pub.plan(self.manifest(mode='active-fleet'),self.archive)
    def test_initial_live_deployment_receipt_forbidden(self):
        with patch.object(pub,'guard_environment'),patch.object(pub,'plan',return_value=(dict(self.m,mode='initial-live'),{},'')),patch.object(pub,'initial_live_proof') as proof,patch.object(pub,'Remote') as remote,patch.object(pub.os,'geteuid',return_value=0):
            f=Path(self.tmp.name)/'manifest';f.write_text('{}')
            with self.assertRaisesRegex(pub.Blocked,'Initial publication does not use a deployment receipt'):
                pub.main(['--stage','--manifest',str(f),'--candidate',str(self.archive),'--deployment-receipt',str(f)])
            proof.assert_not_called();remote.assert_not_called()
    def test_duplicate_json(self):
        with self.assertRaisesRegex(pub.Blocked,'Duplicate JSON key'):pub.strict_json(b'{"mode":1,"mode":2}')
    def test_four_part_version(self):
        with self.assertRaisesRegex(pub.Blocked,'Invalid version'):pub.plan(self.manifest(release='1.2.3.4'),self.archive)
    def parent_fixture(self):
        r=self.m['release'];e=self.m['engine'];later='.'.join([*r.split('.')[:2],str(int(r.split('.')[-1])+1)])
        m=dict(self.m,mode='active-fleet',release=later,parent={'release':r,'commit':'a'*40,'asset_sha256':self.digest})
        return m,dict(self.blobs)
    def test_parent_maintenance_history(self):
        m,new=self.parent_fixture();new['README.md']=(b'updated',0o644)
        self.assertEqual(pub.parent_delta(m,self.archive,new)['changed'],['README.md'])
    def test_parent_engine_mutation_rejected(self):
        m,new=self.parent_fixture();data,mode=new['okx_bot.py'];new['okx_bot.py']=(data+b'# drift',mode)
        with self.assertRaisesRegex(pub.Blocked,'Maintenance engine bytes'):pub.parent_delta(m,self.archive,new)
    def test_parent_history_mutation_rejected(self):
        m,new=self.parent_fixture();raw,mode=new['engine_manifest.json'];v=json.loads(raw);v['engines'][m['engine']]['sha256']='0'*64;new['engine_manifest.json']=(json.dumps(v).encode(),mode)
        with self.assertRaisesRegex(pub.Blocked,'Published engine history'):pub.parent_delta(m,self.archive,new)
    def test_parent_historical_notes_mutation_rejected(self):
        m,new=self.parent_fixture();name=next(n for n in new if n.startswith('docs/history/'));new.pop(name)
        with self.assertRaisesRegex(pub.Blocked,'Protected historical file drift'):pub.parent_delta(m,self.archive,new)
    def test_parent_wrong_asset_rejected(self):
        m,new=self.parent_fixture();m['parent']['asset_sha256']='0'*64
        with self.assertRaisesRegex(pub.Blocked,'Candidate SHA mismatch'):pub.parent_delta(m,self.archive,new)
    def test_no_active_bypass(self):
        with patch.object(pub,'guard_environment'),patch.object(pub,'plan',return_value=(dict(self.m,mode='active-fleet'),{},'')),patch.object(pub,'installed_empty_proof') as proof,patch.object(pub,'Remote') as remote,patch.object(pub.os,'geteuid',return_value=0):
            f=Path(self.tmp.name)/'manifest';f.write_text('{}')
            with self.assertRaisesRegex(pub.Blocked,'Pinned before-deployment receipt required'):pub.main(['--stage','--manifest',str(f),'--candidate',str(self.archive)])
            proof.assert_not_called();remote.assert_not_called()

class EmptyProof(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory();cls.addClassCleanup(cls.tmp.cleanup)
        archive=build(Path(cls.tmp.name)/'candidate.zip')
        _,_,cls.blobs=pub.package(archive,pub.sha(archive.read_bytes()))
    def setUp(self):
        self.tmp2=tempfile.TemporaryDirectory();self.addCleanup(self.tmp2.cleanup)
        self.root=Path(self.tmp2.name)
        inv=json.loads(self.blobs['install_manifest.json'][0]);plan=pub.file_plan(pub.SOURCE,inv)
        for name,(raw,mode) in plan.items():
            p=self.root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw);p.chmod(mode)
        (self.root/'var/lib/limaffeine/instances').mkdir()
        boot=self.root/'proc/sys/kernel/random/boot_id';boot.parent.mkdir(parents=True);boot.write_text('00000000-0000-0000-0000-000000000000')
        self.units='';self.active=None;self.reload=None
    def run_fake(self,args):
        self.assertEqual(args[0],'systemctl')
        if args[1] in ('list-units','list-unit-files'):return self.units
        unit=args[-1]
        return ('LoadState=loaded\nActiveState='+('active' if unit==self.active else 'inactive')+'\nUnitFileState=disabled\nFragmentPath='+str(self.root/'etc/systemd/system'/unit)+'\nNeedDaemonReload='+('yes' if unit==self.reload else 'no')+'\nMainPID=0\nControlPID=0\n')
    def prove(self):
        return pub.installed_empty_proof(self.blobs,self.root,self.run_fake)
    def test_empty_proof_no_secret_reads(self):
        original=pub.regular
        def read(p):
            self.assertNotIn(Path(p).name,('account.env','telegram.env'))
            return original(p)
        with patch.object(pub,'regular',side_effect=read):
            r=self.prove();self.assertEqual(r['instances'],0);self.assertEqual(r['R6'],'NOT_APPLICABLE_NO_BOTS')
    def test_nonempty_registry_blocks(self):
        (self.root/'var/lib/limaffeine/registry.json').write_text('{"bot": {}}')
        with self.assertRaisesRegex(pub.Blocked,'Installed bytes mismatch'):self.prove()
    def test_unregistered_instance_blocks(self):
        (self.root/'var/lib/limaffeine/instances'/'ghost').mkdir()
        with self.assertRaisesRegex(pub.Blocked,'Nonempty'):self.prove()
    def test_legacy_unit_blocks(self):
        self.units='okx-grid-bot.service disabled disabled'
        with self.assertRaisesRegex(pub.Blocked,'Unexpected product/legacy'):self.prove()
    def test_active_service_blocks(self):
        self.active='limaffeine-position-reader.service'
        with self.assertRaisesRegex(pub.Blocked,'Unit not inactive'):self.prove()
    def test_pending_daemon_reload_blocks(self):
        self.reload='limaffeine-position-reader.service'
        with self.assertRaisesRegex(pub.Blocked,'Unit not inactive'):self.prove()
    def test_installed_code_drift_blocks(self):
        p=self.root/'opt/limaffeine/shared/okx_bot.py';p.write_bytes(p.read_bytes()+b'\n# drift')
        with self.assertRaisesRegex(pub.Blocked,'Installed bytes mismatch'):self.prove()
    def test_extra_module_blocks(self):
        (self.root/'opt/limaffeine/shared/extra.py').write_text('pass')
        with self.assertRaisesRegex(pub.Blocked,'Unexpected installed code inventory'):self.prove()



class DocumentArchiveMigration(unittest.TestCase):
    """No network, systemd, deployment or real credentials."""
    def setUp(self):
        self.prior={n:(n.encode(),0o644) for n in pub.ARCHIVAL_MOVES}
        self.prior.update({'docs/history/README.md':(b'legacy',0o644),
                           'historical/__init__.py':(b'',0o644),
                           'CHANGELOG.md':(b'# Changelog\n\n## Limaffeine v0.1.2\n\nOriginal entry.\n\n## v0.7.92 legacy\n',0o644)})
        self.new=dict(self.prior)
        for old,new in pub.ARCHIVAL_MOVES.items():
            self.new[new]=self.new.pop(old)
        self.new[pub.ARCHIVAL_CHANGELOG]=self.prior['CHANGELOG.md']
        self.new['CHANGELOG.md']=(b'# Changelog\n\n## New release\n\n## Limaffeine v0.1.2\n\nOriginal entry.\n',0o644)
    def check(self,new):
        pub.validate_document_history(self.prior,new,pub.ARCHIVAL_PARENT_SHA256)
    def test_exact_migration(self):
        self.check(self.new)
    def test_missing_altered_executable_or_duplicated_move_blocks(self):
        for old,dest in pub.ARCHIVAL_MOVES.items():
            for kind in ('missing','bytes','mode','duplicate'):
                with self.subTest(old=old,kind=kind):
                    bad=dict(self.new)
                    if kind=='missing':bad.pop(dest)
                    elif kind=='bytes':bad[dest]=(b'drift',0o644)
                    elif kind=='mode':bad[dest]=(bad[dest][0],0o755)
                    else:bad[old]=self.prior[old]
                    with self.assertRaisesRegex(pub.Blocked,'Protected archival move drift'):
                        self.check(bad)
    def test_wrong_parent_disallows_migration(self):
        with self.assertRaises(pub.Blocked):
            pub.validate_document_history(self.prior,self.new,'0'*64)
    def test_existing_history_and_full_changelog_immutable(self):
        for n in (pub.ARCHIVAL_CHANGELOG,'docs/history/README.md','historical/__init__.py','CHANGELOG.md'):
            with self.subTest(path=n):
                bad=dict(self.new);bad[n]=(b'drift',0o644)
                with self.assertRaises(pub.Blocked):self.check(bad)
    def test_future_release_keeps_archived_history_and_append_only_log(self):
        pub.validate_document_history(self.new,self.new,'0'*64)
        for n in (pub.ARCHIVAL_CHANGELOG,'docs/releases/RELEASE_NOTES_V012.md','CHANGELOG.md'):
            with self.subTest(path=n):
                bad=dict(self.new);bad[n]=(b'drift',0o644)
                with self.assertRaises(pub.Blocked):
                    pub.validate_document_history(self.new,bad,'0'*64)
    def test_new_paths_match_both_package_gates(self):
        from tests.verify_release_asset import allowed_package_member as verify
        from okx_live_upgrade import allowed_package_member as stage
        for n in (*pub.ARCHIVAL_MOVES.values(),pub.ARCHIVAL_CHANGELOG,'docs/README.md'):
            self.assertTrue(verify(n) and stage(n),n)
        for n in ('docs/history/account.env','docs/releases/private.json','docs/releases/RELEASE_NOTES_V012.py','docs/releases/.hidden.md','docs/unknown.py','docs/history/../account.env'):
            self.assertFalse(verify(n) or stage(n),n)
    def test_documentation_template_matches_installer(self):
        from tools.install_limaffeine import ACCOUNT_TEMPLATE
        self.assertTrue((pub.SOURCE/'.env.example').read_bytes().endswith(ACCOUNT_TEMPLATE))

if __name__=='__main__':unittest.main()
