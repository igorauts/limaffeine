"""A8.2 isolated descendant Git and read-only Funding checks."""
import json
import sqlite3
import tempfile
import time
from contextlib import ExitStack, closing
import unittest
from pathlib import Path
from unittest.mock import patch
from tools import publish_limaffeine as pub
from tools.check_release_delta import isolated_git_environment


def setUpModule():
    fixture = isolated_git_environment()
    fixture.__enter__()
    unittest.addModuleCleanup(fixture.__exit__, None, None, None)



class Descendant(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name)
        self.bare=self.root/'bare.git';pub.command(['git','init','--bare','--initial-branch=main',self.bare])
        self.prior={'README.md':(b'old\n',0o644),'remove':(b'gone\n',0o644),'mode':(b'unchanged\n',0o644)}
        self.extra={'unrelated':(b'keep\n',0o644)}
        repo=self.root/'old';self.parent,self.oldtag=pub.stage_commit(repo,{**self.prior,**self.extra},'Parent','v1.0.0',name='Fixture',email='fixture@example.invalid')
        pub.command(['git','push','--atomic',self.bare,'HEAD:refs/heads/main','refs/tags/v1.0.0'],repo)
        self.new={'README.md':(b'new\n',0o644),'mode':(b'unchanged\n',0o755),'add':(b'added\n',0o644)}
    def stage(self,prior=None,new=None,parent=None):
        return pub.stage_descendant(self.root/'next',self.bare,self.prior if prior is None else prior,self.new if new is None else new,'Next','v1.0.1',parent or self.parent,name='Fixture',email='fixture@example.invalid')
    def test_descendant_exact_tree_and_parent(self):
        c,t=self.stage();self.assertTrue(pub.verify_descendant(self.root/'next',self.prior,self.new,self.parent,c,'v1.0.1',t))
        self.assertEqual(pub.tree(self.root/'next',c),{**self.extra,**self.new})
        self.assertEqual(pub.command(['git','rev-parse','main'],self.bare),self.parent)
        pub.command(['git','push','--atomic',self.bare,'HEAD:refs/heads/main','refs/tags/v1.0.1'],self.root/'next')
        self.assertEqual(pub.command(['git','rev-parse','main'],self.bare),c)
        self.assertEqual(pub.command(['git','rev-parse','v1.0.0'],self.bare),self.oldtag)
    def test_markdown_whitespace_blocks_real_descendant(self):
        bad={**self.new,'README.md':(b'new  \n',0o644)}
        with self.assertRaisesRegex(pub.Blocked,'git diff failed'):
            self.stage(new=bad)
        self.assertEqual(pub.command(['git','rev-parse','main'],self.bare),self.parent)
    def test_isolated_environment_restores_and_guard_remains_strict(self):
        import os
        with patch.dict(os.environ,{'GIT_CONFIG_COUNT':'1','GIT_CONFIG_KEY_0':'core.filemode',
                                   'GIT_CONFIG_VALUE_0':'false','GH_HOST':'invalid.example',
                                   'GH_TOKEN':'synthetic-not-a-token','GITHUB_TOKEN':'synthetic'}):
            before=dict(os.environ)
            with self.assertRaisesRegex(pub.Blocked,'Unexpected Git/GH'):
                pub.guard_environment(self.root)
            with isolated_git_environment():
                self.assertFalse(any(k in os.environ for k in ('GIT_CONFIG_COUNT','GH_HOST','GH_TOKEN','GITHUB_TOKEN')))
                self.assertEqual(os.environ['GIT_ALLOW_PROTOCOL'],'file')
                pub.guard_environment(self.root)
            self.assertEqual(dict(os.environ),before)
    def test_isolated_environment_restores_after_error(self):
        import os
        before=dict(os.environ)
        with self.assertRaisesRegex(RuntimeError,'fixture failure'):
            with isolated_git_environment():
                raise RuntimeError('fixture failure')
        self.assertEqual(dict(os.environ),before)
    def test_parent_zip_bytes_rejected(self):
        with self.assertRaisesRegex(pub.Blocked,'Parent Git/ZIP mismatch'):self.stage(prior={**self.prior,'mode':(b'bad',0o644)})
    def test_parent_zip_mode_rejected(self):
        with self.assertRaisesRegex(pub.Blocked,'Parent Git/ZIP mismatch'):self.stage(prior={**self.prior,'mode':(b'unchanged\n',0o755)})
    def test_extra_collision_rejected(self):
        with self.assertRaisesRegex(pub.Blocked,'collides'):self.stage(new={**self.new,'unrelated':(b'bad',0o644)})
    def test_parent_ref_drift_rejected(self):
        with self.assertRaisesRegex(pub.Blocked,'Clone parent drift'):self.stage(parent='0'*40)
    def test_resume_tree_drift_rejected(self):
        c,t=self.stage();(self.root/'next'/'README.md').write_text('drift')
        with self.assertRaisesRegex(pub.Blocked,'Descendant tree drift'):pub.verify_descendant(self.root/'next',self.prior,self.new,self.parent,c,'v1.0.1',t)


class Funding(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name);self.db=self.root/'ledger.sqlite'
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute('CREATE TABLE terminal_live_proof(bot_id,inst_id,created_ms,env_token,synced_ms,covered_until_ms,amount,last_bill_ms)')
            db.execute('CREATE TABLE snapshot(inst_id,created_ms,amount,last_bill_ms,synced_ms,complete)')
            db.execute('INSERT INTO terminal_live_proof VALUES(?,?,?,?,?,?,?,?)',('btc','BTC-USDT-SWAP',1700000000000,'fixture',1700000010000,1700000010000,'1.25',1700000005000))
            db.execute('INSERT INTO snapshot VALUES(?,?,?,?,?,?)',('BTC-USDT-SWAP',1700000000000,'1.25',1700000005000,1700000010000,1))
        self.active={'limaffeine-grid-btc.service':(self.root/'btc',{'instrument':'BTC-USDT-SWAP','created_at':1700000000})}
    def prove(self):
        with patch('okx_funding_ledger.terminal_env_token',return_value='fixture'):
            return pub.funding_readonly_proof(self.db,self.active)
    def test_readonly_funding(self):
        before=self.db.read_bytes();self.assertEqual(self.prove(),1);self.assertEqual(self.db.read_bytes(),before)
    def test_no_active_proof(self):
        with self.assertRaisesRegex(pub.Blocked,'No active Funding'):pub.funding_readonly_proof(self.db,{})
    def test_missing_proof(self):
        with closing(sqlite3.connect(self.db)) as db, db:db.execute('DELETE FROM terminal_live_proof')
        with self.assertRaisesRegex(pub.Blocked,'Funding proof mismatch'):self.prove()
    def test_incomplete_snapshot(self):
        with closing(sqlite3.connect(self.db)) as db, db:db.execute('UPDATE snapshot SET complete=0')
        with self.assertRaisesRegex(pub.Blocked,'Funding proof mismatch'):self.prove()
    def test_wrong_credential_identity(self):
        with closing(sqlite3.connect(self.db)) as db, db:db.execute("UPDATE terminal_live_proof SET env_token='different'")
        with self.assertRaisesRegex(pub.Blocked,'Funding proof mismatch'):self.prove()
    def test_future_coverage(self):
        with closing(sqlite3.connect(self.db)) as db, db:db.execute('UPDATE terminal_live_proof SET covered_until_ms=synced_ms+1')
        with self.assertRaisesRegex(pub.Blocked,'Funding proof mismatch'):self.prove()
    def test_wal_without_shm_refused(self):
        Path(str(self.db)+'-wal').write_bytes(b'synthetic')
        with self.assertRaisesRegex(pub.Blocked,'WAL shared memory unavailable'):self.prove()




class CurrentAudit(unittest.TestCase):
    def setUp(self):
        import limaffeine_paths as paths
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name)
        self.base=self.root/'instances';self.bot=self.base/'btc';state=self.bot/'state';state.mkdir(parents=True)
        self.unit='limaffeine-grid-btc.service';self.obs='observer-limaffeine-grid-btc-combined.service'
        self.reg=self.root/'registry.json';self.reg.write_text(json.dumps({'BTC':{'service':self.unit.removesuffix('.service'),'path':str(self.bot)}}))
        self.cfg={'version':'0.1.0','instrument':'BTC-USDT-SWAP','created_at':1700000000,'partial_buy_timeout_sec':5,'partial_buy_distance_steps':3,'partial_buy_policy_revision':2}
        (self.bot/'config.json').write_text(json.dumps(self.cfg));(state/'bot_state.json').write_text('{"version":"0.1.0"}');(state/'runtime_stats.json').write_text(json.dumps({'last':time.time()}))
        self.blobs={'engine_manifest.json':(b'{"current_version":"0.1.0","engines":{"0.1.0":{}}}',0o644)}
        self.active={self.unit,self.obs,paths.READER_UNIT,paths.TELEGRAM_UNIT}
        self.names=set(pub.UNITS.values())|{self.unit,self.obs};self.paths=paths
        self.reload=None;self.bad_restart=None;self.lost=None;self.tick=0;self.funding=True;self.resource=False;self.timer_invocation='a'*32;self.extra_props={}
        self.stack=ExitStack();self.addCleanup(self.stack.close)
        def mock(name,**kw):return self.stack.enter_context(patch(name,**kw))
        for name,value in [('REGISTRY',self.reg),('INSTANCES',self.base)]:mock('limaffeine_paths.'+name,new=value)
        mock('tools.publish_limaffeine.installed_runtime_proof',return_value={})
        mock('tools.publish_limaffeine.command',side_effect=self.command)
        mock('okx_live_upgrade.systemd_properties',side_effect=self.props)
        self.quota=mock('okx_live_upgrade.verify_quota_boot_barriers')
        # restore globals which the audit sets before calling native helpers
        mock('okx_live_upgrade.STAGE',new=None);mock('okx_panic_cleanup.SOURCE',new=Path('/tmp'))
        self.ipc=mock('okx_position_reader_watchdog.ipc_ok',return_value=True)
        self.origin=mock('tools.publish_limaffeine.runtime_origin',return_value=True)
        self.engine=mock('okx_ui.installed_engine_version',return_value='v0.1.0')
        self.owned=mock('okx_panic_cleanup.owned_observers',return_value=[self.obs])
        mock('okx_stats_ui.read_stats_record',return_value={})
        self.r6=mock('okx_stats_ui.validate_financial_snapshot',return_value=({}, {}, time.time()-1))
        self.fresh=mock('okx_stats_ui.require_fresh_snapshot')
        self.money=mock('tools.publish_limaffeine.funding_readonly_proof',return_value=1)
    def command(self,args):
        self.assertEqual(args[0],'systemctl');return '\n'.join(sorted(self.names))
    def props(self,unit,*keys):
        self.tick+=1;running=unit in self.active;paths=self.paths
        wd={paths.READER_UNIT:paths.SHARED_CODE,paths.TELEGRAM_UNIT:paths.TELEGRAM_CODE,self.unit:self.bot}.get(unit,self.bot)
        p={'LoadState':'loaded','ActiveState':'active' if running or unit==paths.FUNDING_TIMER and self.funding or unit=='limaffeine-vps-resource-collector.timer' and self.resource else 'inactive','SubState':'running' if running else 'dead','NeedDaemonReload':'yes' if unit==self.reload else 'no','FragmentPath':str(paths.SYSTEMD_DIR/unit),'UnitFileState':'enabled','DropInPaths':'','Type':'simple','MainPID':'10' if running else '0','ControlPID':'0','InvocationID':self.timer_invocation if unit.endswith('.timer') else 'changed' if self.lost==unit and self.tick>30 else 'a'*32,'ExecMainStartTimestampMonotonic':str(int((time.monotonic()-10)*1e6)),'NRestarts':'1' if unit==self.bad_restart else '0','Result':'success','WorkingDirectory':str(wd),'Restart':'on-failure'}
        # Fixed start timestamp across reads.
        if not hasattr(self,'stamp'):self.stamp=p['ExecMainStartTimestampMonotonic']
        p['ExecMainStartTimestampMonotonic']=self.stamp
        p.update(self.extra_props.get(unit,{}))
        return {k:p[k] for k in keys}
    def prove(self):return pub.current_fleet_proof(self.blobs)
    def test_current_fleet_proof(self):
        result=self.prove();self.assertEqual(result['R6'],1);self.assertEqual(result['funding'],1);self.assertEqual(result['mode'],'active-fleet-current-state-only');self.quota.assert_called_once();self.fresh.assert_called_once()
    def enable_initial(self):
        self.active.add(self.paths.READER_WATCHDOG_UNIT);self.resource=True
    def test_initial_live_with_registration_lock(self):
        self.enable_initial();lock=self.base/'.okxbot_registration.lock';lock.touch(mode=0o600);before=lock.stat()
        result=pub.initial_live_proof(self.blobs)
        self.assertEqual(result['mode'],'initial-live');self.assertEqual(result['R6'],1);self.assertEqual(len(result['collector_timers']),2)
        self.assertEqual(lock.stat().st_ino,before.st_ino);self.assertEqual(lock.read_bytes(),b'')
    def test_unsafe_registration_lock(self):
        self.enable_initial();lock=self.base/'.okxbot_registration.lock';lock.symlink_to(self.reg)
        with self.assertRaisesRegex(pub.Blocked,'Unsafe registration lock'):pub.initial_live_proof(self.blobs)
    def test_unknown_instance_directory_blocks(self):
        self.enable_initial();(self.base/'unknown').mkdir()
        with self.assertRaisesRegex(pub.Blocked,'Instance/registry inventory mismatch'):pub.initial_live_proof(self.blobs)
    def terminal_fixture(self):
        from okx_version import STATE_SCHEMA
        import okx_panic_cleanup as cleanup
        # Keep the genuine terminal-state/engine predicate. Earlier candidates
        # share the pinned main engine but may have older dependency bytes.
        old=self.base/'older';state=old/'state';state.mkdir(parents=True)
        unit='limaffeine-grid-older.service';obs='observer-limaffeine-grid-older-combined.service'
        reg=json.loads(self.reg.read_bytes());reg['older']={'service':unit.removesuffix('.service'),'path':str(old)};self.reg.write_text(json.dumps(reg))
        self.names.update((unit,obs))
        self.extra_props[unit]={'WorkingDirectory':str(old),'UnitFileState':'disabled'}
        units=self.root/'systemd';units.mkdir();self.stack.enter_context(patch('limaffeine_paths.SYSTEMD_DIR',units))
        guard=units/(obs+'.d')/cleanup.GUARD_NAME;guard.parent.mkdir();guard.write_text(cleanup.guard_text('PANIC_DONE'))
        self.extra_props[obs]={'UnitFileState':'disabled','DropInPaths':str(guard)}
        self.owned.side_effect=lambda root,*args:[obs] if root==old else [self.obs]
        (old/'okx_bot.py').write_bytes((pub.SOURCE/'okx_bot.py').read_bytes())
        (old/'okx_api.py').write_text('# old dependency, never upgrade or execute archive\n')
        (old/'config.json').write_text(json.dumps({'version':'0.1.0','instrument':'BTC-USDT-SWAP'}))
        (state/'control.json').write_text('{"mode":"PANIC"}')
        (state/'control_ack.json').write_text('{"mode":"PANIC","phase":"PANIC_DONE","remaining_position":"0"}')
        (state/'bot_state.json').write_text(json.dumps({'version':'0.1.0','instrument':'BTC-USDT-SWAP','schema_version':STATE_SCHEMA,'terminal_mode':'PANIC_DONE','terminal_snapshot':{'mode':'PANIC_DONE','position_contracts':'0'}}))
        return old,unit,obs
    def test_initial_live_mixed_terminal_archive(self):
        self.enable_initial();old,unit,obs=self.terminal_fixture()
        before={p.relative_to(old):p.read_bytes() for p in old.rglob('*') if p.is_file()}
        result=pub.initial_live_proof(self.blobs)
        self.assertEqual(result['terminal'],[unit]);self.assertEqual(result['R6'],1)
        self.engine.assert_called_once();self.assertEqual(set(self.money.call_args.args[1]),{self.unit})
        self.assertEqual(before,{p.relative_to(old):p.read_bytes() for p in old.rglob('*') if p.is_file()})
    def test_initial_live_unconfirmed_archive_blocks(self):
        self.enable_initial();old,unit,obs=self.terminal_fixture()
        (old/'state/control_ack.json').write_text('{"mode":"PANIC","phase":"PANIC_DONE","remaining_position":"1"}')
        with self.assertRaisesRegex(pub.Blocked,'Terminal phase unavailable/unattested'):pub.initial_live_proof(self.blobs)
    def test_initial_live_enabled_terminal_observer_blocks(self):
        self.enable_initial();old,unit,obs=self.terminal_fixture();self.extra_props[obs]['UnitFileState']='enabled'
        with self.assertRaisesRegex(pub.Blocked,'Terminal observer not guarded'):pub.initial_live_proof(self.blobs)
    def test_initial_watchdog_required(self):
        self.resource=True
        with self.assertRaisesRegex(pub.Blocked,'Reader Watchdog'):pub.initial_live_proof(self.blobs)
    def test_initial_resource_timer_required(self):
        self.active.add(self.paths.READER_WATCHDOG_UNIT)
        with self.assertRaisesRegex(pub.Blocked,'Inactive/disabled collector timer'):pub.initial_live_proof(self.blobs)
    def test_initial_timer_identity_change_blocks(self):
        self.enable_initial()
        def change(*args):self.timer_invocation='b'*32;return 1
        self.money.side_effect=change
        with self.assertRaisesRegex(pub.Blocked,'Collector timer drift'):pub.initial_live_proof(self.blobs)
    def test_initial_old_active_engine_blocks(self):
        self.enable_initial();self.blobs['engine_manifest.json']=(b'{"current_version":"0.1.1","engines":{"0.1.0":{},"0.1.1":{}}}',0o644)
        with self.assertRaisesRegex(pub.Blocked,'Initial LIVE requires current engine'):pub.initial_live_proof(self.blobs)
    def test_initial_funding_mismatch_blocks(self):
        self.enable_initial();self.money.side_effect=pub.Blocked('Funding proof mismatch')
        with self.assertRaisesRegex(pub.Blocked,'Funding proof mismatch'):pub.initial_live_proof(self.blobs)
    def test_unknown_legacy_unit(self):
        self.names.add('okx-grid-legacy.service')
        with self.assertRaisesRegex(pub.Blocked,'Unknown/missing'):self.prove()
    def test_reader_ipc_blocks(self):
        self.ipc.return_value=False
        with self.assertRaisesRegex(pub.Blocked,'Reader IPC'):self.prove()
    def test_runtime_origin_blocks(self):
        self.origin.return_value=False
        with self.assertRaisesRegex(pub.Blocked,'Runtime process origin'):self.prove()
    def test_funding_timer_blocks(self):
        self.funding=False
        with self.assertRaisesRegex(pub.Blocked,'Funding timer'):self.prove()
    def test_engine_drift_blocks(self):
        self.engine.return_value='не определена'
        with self.assertRaisesRegex(pub.Blocked,'Engine source/runtime drift'):self.prove()
    def test_stale_r6_blocks(self):
        self.fresh.side_effect=ValueError('Financial statistics stale')
        with self.assertRaisesRegex(ValueError,'Financial statistics stale'):self.prove()
    def test_automatic_restart_blocks(self):
        self.bad_restart=self.unit
        with self.assertRaisesRegex(pub.Blocked,'Unhealthy service'):self.prove()
    def test_registry_change_during_proof(self):
        def mutate(*args):self.reg.write_text('{}');return 1
        self.money.side_effect=mutate
        with self.assertRaisesRegex(pub.Blocked,'Fleet/registry drift'):self.prove()
    def test_audit_cli_does_not_construct_remote(self):
        manifest=self.root/'manifest';manifest.write_text('{}')
        with patch.object(pub,'guard_environment'),patch.object(pub,'plan',return_value=({'mode':'active-fleet'},self.blobs,'')),patch.object(pub,'current_fleet_proof',return_value={'mode':'fixture'}),patch.object(pub,'Remote') as remote,patch.object(pub.os,'geteuid',return_value=0):
            pub.main(['--audit-active','--manifest',str(manifest),'--candidate',str(manifest)]);remote.assert_not_called()




class DescendantRemote(unittest.TestCase):
    setUp=Descendant.setUp
    stage=Descendant.stage
    def test_parent_remote_transport(self):
        self._remote_roundtrip(False)
    def test_historical_release_drift_before_push(self):
        self._remote_roundtrip(True)
    def _remote_roundtrip(self,drift):
        c,t=self.stage()
        work=self.root/'work';work.mkdir();(self.root/'next').rename(work/'repo')
        parent={'id':1,'tag_name':'v1.0.0','draft':False,'prerelease':False,'assets':[{'name':'limaffeine_v1.0.0_final.zip'}]}
        class Remote(pub.Remote):
            def __init__(inner):
                super().__init__({'repository':'igorauts/limaffeine','release':'1.0.1','title':'Next','parent':{'release':'1.0.0','commit':self.parent,'asset_sha256':'0'*64}})
                inner.url=str(self.bare);inner.old=parent;inner.new=None;inner.writes=[];inner.asset_bytes=None
            def identity(inner):return {'login':'igorauts','id':123}
            def releases(inner):return [inner.old]+([inner.new] if inner.new else [])
            def api(inner,path,*args):
                if args:
                    self.assertIn('POST',args);inner.writes.append('create')
                    inner.new={'id':2,'tag_name':inner.tag,'name':'Next','body':'notes','draft':True,'prerelease':False,'assets':[]};return inner.new
                if path.endswith('/latest'):return inner.new if inner.new and not inner.new['draft'] else inner.old
                return inner.new
            def gh(inner,*args,**kwargs):
                self.assertEqual(args[args.index('--repo')+1],inner.repo)
                op=args[1]
                if op=='upload':inner.writes.append(op);inner.asset_bytes=Path(args[3]).read_bytes();inner.new['assets']=[{'name':inner.asset}]
                elif op=='download':(Path(args[args.index('--dir')+1])/inner.asset).write_bytes(inner.asset_bytes)
                elif op=='edit':inner.writes.append(op);inner.new['draft']=False
                else:raise AssertionError(op)
        remote=Remote();before,rel=remote.parent_preflight();self.assertEqual(rel,parent)
        asset=b'synthetic next zip';(work/remote.asset).write_bytes(asset)
        receipt={'commit':c,'tag_oid':t,'asset_sha256':pub.sha(asset),'prior_refs':before,'prior_releases':[['v1.0.0',1]]}
        if drift:
            remote.old={**parent,'id':99}
            with self.assertRaisesRegex(pub.Blocked,'Historical release inventory drift'):remote.publish(work,receipt,'notes')
            self.assertEqual(remote.stable_refs(),before);self.assertEqual(remote.writes,[]);return
        remote.publish(work,receipt,'notes');self.assertTrue(remote.exact_refs(receipt));self.assertEqual(remote.writes,['create','upload','edit'])
        self.assertEqual(remote.old,parent)
        remote.publish(work,receipt,'notes');self.assertEqual(remote.writes,['create','upload','edit'])

if __name__=='__main__':unittest.main()
