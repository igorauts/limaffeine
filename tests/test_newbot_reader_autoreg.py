"""Offline-only new-bot Reader registration regressions: no OKX IO/systemctl/trades."""
import asyncio
import ast
import json
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, call
from types import SimpleNamespace

import okxbot
import limaffeine_paths as paths
from limaffeine_credentials import CredentialsUnavailable
from okx_position_reader_core import Registration, SharedReaderCore, RegistryError
from okx_position_reader_ipc import ReaderIPCServer

class BackgroundSystemd:
    """Simulate installed unit lifecycle; reject all unexpected service actions."""
    def __init__(self):
        self.states = {u: dict(Id=u,LoadState='loaded',NeedDaemonReload='no',
            ActiveState='inactive',SubState='dead',UnitFileState='disabled',MainPID='0')
            for u in okxbot.BACKGROUND_UNITS}
        self.actions=[]
        self.fail_start=set()
        self.fail_enable=set()
    def run(self,args,**kw):
        assert args[0]=='systemctl' and args[2] in self.states, args
        op,u=args[1:3];st=self.states[u]
        if op=='show':
            return SimpleNamespace(stdout='\n'.join(f'{k}={v}' for k,v in st.items()))
        self.actions.append((op,u))
        if op=='start':
            if u in self.fail_start: raise RuntimeError('synthetic start failure: '+u)
            assert st['ActiveState']!='active',args
            st.update(ActiveState='active',SubState='waiting' if u.endswith('.timer') else 'running',
                      MainPID='0' if u.endswith('.timer') else '123')
        elif op=='enable':
            if u in self.fail_enable:raise RuntimeError('synthetic enable failure: '+u)
            assert st['ActiveState']=='active',args
            st['UnitFileState']='enabled'
        else:raise AssertionError(args)


class NoQuota:
    def __init__(self):self.takes=0
    async def take(self, priority_supplier):self.takes+=1
class NoHTTP:
    def __init__(self):self.fetches=0
    async def fetch(self, insts):
        self.fetches+=1
        return {'code':'0','data':[{'instId':i,'pos':'1','posSide':'net'} for i in insts]}

class IPCRegistration(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.t=tempfile.TemporaryDirectory()
        self.path=Path(self.t.name);self.path.chmod(0o700)
        self.sock=self.path/'s.sock'
        self.quota=NoQuota();self.http=NoHTTP()
        self.core=SharedReaderCore([Registration('near','NEAR-USDT-SWAP')],self.http,self.quota,account_uid='FAKE_UID')
        self.entries=[Registration('near','NEAR-USDT-SWAP'), Registration('dood','DOOD-USDT-SWAP')]
        self.server=ReaderIPCServer(self.core,self.sock,registry_loader=lambda:self.entries)
        await self.server.start()
    async def asyncTearDown(self):
        await self.server.close();self.t.cleanup()
    async def cmd(self,op,inst='DOOD-USDT-SWAP',bot=None):
        r,w=await asyncio.open_unix_connection(str(self.sock))
        try:
            message={'schema':1,'op':op,'instrument':inst}
            if bot is not None:message['bot']=bot
            w.write((json.dumps(message)+'\n').encode());await w.drain()
            return json.loads(await asyncio.wait_for(r.readline(),2.5))
        finally:
            w.close();await w.wait_closed()
    async def test_readonly_register_before_first_get(self):
        self.assertNotIn('DOOD-USDT-SWAP',self.core.instruments)
        out=await self.cmd('refresh_registry')
        self.assertTrue(out['ok'],out)
        self.assertEqual(out['data']['instrument'],'DOOD-USDT-SWAP')
        self.assertEqual(self.http.fetches,0)
        self.assertEqual(self.quota.takes,0)
        self.assertIn('DOOD-USDT-SWAP',self.core.instruments)
        self.assertTrue((await self.cmd('refresh_registry'))['ok'])
        self.assertEqual(self.http.fetches,0)
    async def test_busy_fails_without_state_change(self):
        self.core._inflight=True
        try:
            out=await self.cmd('refresh_registry')
            self.assertFalse(out['ok'])
            self.assertNotIn('DOOD-USDT-SWAP',self.core.instruments)
        finally:self.core._inflight=False
        self.assertTrue((await self.cmd('refresh_registry'))['ok'])
    async def test_registry_duplicate_does_not_change_active_set(self):
        self.entries=[Registration('near','NEAR-USDT-SWAP'),Registration('bad','NEAR-USDT-SWAP')]
        reply=await self.cmd('refresh_registry')
        self.assertFalse(reply['ok'])
        self.assertEqual(self.core.instruments,('NEAR-USDT-SWAP',))
    async def test_unknown_not_falsely_acknowledged(self):
        reply=await self.cmd('refresh_registry','BTC-USDT-SWAP')
        self.assertFalse(reply['ok'])
        self.assertNotIn('BTC-USDT-SWAP',self.core.instruments)
    async def test_manager_sync_before_first_live_start(self):
        bot=self.path/'bot';bot.mkdir()
        account=self.path/'account.env'
        account.write_text('OKX_API_KEY=fake\nOKX_API_SECRET=fake\nOKX_API_PASSPHRASE=fake\nOKX_POSITION_READER_SOCKET='+str(self.sock)+'\n')
        account.chmod(0o600)
        # Patch only socket pathname; simulated setup uses fake credentials.
        with patch.object(paths,'ACCOUNT_ENV',account), \
             patch.object(okxbot,'READER_SOCKET',str(self.sock)), \
             patch.object(okxbot,'bot_path',return_value=bot):
            ready=await asyncio.to_thread(okxbot.reader_registration_ready,
                                           'dood',{'path':str(bot)},
                                           {'instrument':'DOOD-USDT-SWAP','live_trading':False},timeout_sec=3)
        self.assertTrue(ready)
        self.assertEqual(self.quota.takes,0)
        self.assertEqual(self.http.fetches,0)

    async def test_same_instrument_old_owner_is_not_new_owner(self):
        # Regression: cache contains the SAME pair but belongs to an archived
        # predecessor; a new clone must demand proof of its own registration.
        old=[Registration('near','NEAR-USDT-SWAP'),
             Registration('archived-dood','DOOD-USDT-SWAP')]
        self.core.replace_registrations(old)
        self.entries=[Registration('near','NEAR-USDT-SWAP'),
                      Registration('new-dood','DOOD-USDT-SWAP'),
                      Registration('archived-dood','DOOD-USDT-SWAP',True)]
        reply=await self.cmd('refresh_registry','DOOD-USDT-SWAP',bot='new-dood')
        self.assertTrue(reply['ok'],reply)
        self.assertEqual(reply['data']['bot'],'new-dood')
        self.assertIn('new-dood',[r.name for r in self.core.registrations])
        self.assertNotIn('archived-dood',[r.name for r in self.core.registrations])
        self.assertEqual(self.http.fetches,0)
        self.assertEqual(self.quota.takes,0)

    async def test_same_instrument_wrong_owner_fails_closed(self):
        self.core.replace_registrations([Registration('near','NEAR-USDT-SWAP'),
                                         Registration('old-dood','DOOD-USDT-SWAP')])
        self.entries=[Registration('near','NEAR-USDT-SWAP'),
                      Registration('old-dood','DOOD-USDT-SWAP')]
        reply=await self.cmd('refresh_registry','DOOD-USDT-SWAP',bot='unknown-dood')
        self.assertFalse(reply['ok'],reply)
        self.assertEqual(self.http.fetches,0)
        self.assertEqual(self.quota.takes,0)

    async def test_invalid_instrument_rejected(self):
        reply=await self.cmd('refresh_registry','DOGE-USDC-SWAP')
        self.assertFalse(reply['ok'])
        self.assertEqual(self.http.fetches,0)

class ManagerTemplate(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.master=self.root/'account.env'
        self.master.write_text('OKX_API_KEY=fake\nOKX_API_SECRET=fake\nOKX_API_PASSPHRASE=fake\nOKX_DEMO=0\nOKX_POSITION_READER_SOCKET='+str(paths.READER_SOCKET)+'\nOKX_POSITION_READER_QUOTA_SCHEDULING=priority\nOKX_POSITION_READER_PRIORITY_ACK=ALL_BOTS_PRIORITY_AWARE\n')
        self.master.chmod(0o600)
        self.patch=patch.object(paths,'ACCOUNT_ENV',self.master);self.patch.start()
        self.reader_patch=patch('okx_reader_diagnostics.reader_health',return_value={'scheduling':'priority'})
        self.reader_patch.start()
    def tearDown(self):
        self.reader_patch.stop();self.patch.stop();self.temp.cleanup()
    def test_clone_uses_master_not_archived_source_env(self):
        tree=ast.parse(Path(okxbot.__file__).read_text())
        fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='cmd_clone')
        literals=ast.unparse(fn)
        self.assertIn('validated_newbot_env',literals)
        self.assertNotIn("(source / '.env').read_bytes()",literals)
    def test_one_account_master_settings_used_without_copy(self):
        env,raw=okxbot.validated_newbot_env(self.master)
        self.assertIsNone(raw)
        self.assertEqual(env['OKX_POSITION_READER_QUOTA_SCHEDULING'],'priority')
        self.assertEqual(env['OKX_POSITION_READER_PRIORITY_ACK'],'ALL_BOTS_PRIORITY_AWARE')
    def test_alternative_credentials_fail_closed(self):
        other=self.root/'another.env';other.write_bytes(self.master.read_bytes());other.chmod(0o600)
        with self.assertRaises(CredentialsUnavailable):
            okxbot.validated_newbot_env(other)
    def test_missing_shared_reader_in_master_fails_closed(self):
        self.master.write_text('OKX_API_KEY=fake\nOKX_API_SECRET=fake\nOKX_API_PASSPHRASE=fake\n')
        with self.assertRaisesRegex(RuntimeError,'Shared Reader account template differs from running Reader; no new bot'):
            okxbot.validated_newbot_env(self.master)
    def test_cold_creation_blocks_with_menu_hint_without_service_action(self):
        reg=self.root/'registry.json';reg.write_text('{}')
        base=self.root/'instances';base.mkdir()
        with patch.object(okxbot,'BASE',base), patch.object(okxbot,'REGISTRY',reg), \
             patch.object(okxbot,'latest_engine'), patch('okx_reader_diagnostics.reader_health',return_value=None), \
             patch.object(okxbot,'run') as run, patch.object(okxbot.curses,'wrapper') as wizard:
            with self.assertRaisesRegex(RuntimeError,'Управление аккаунтом.*Запустить Reader'):
                okxbot.cmd_new(self.master)
            run.assert_not_called();wizard.assert_not_called()
            self.assertEqual(reg.read_text(),'{}')
            self.assertEqual([p.name for p in base.iterdir()],['.okxbot_registration.lock'])

    def reader_state(self, active='inactive', enabled='disabled', **extra):
        return dict(LoadState='loaded',ActiveState=active,UnitFileState=enabled,
                    NeedDaemonReload='no',MainPID='123' if active=='active' else '0',**extra)

    def test_explicit_menu_starts_reader_then_watchdog_and_enables_after_health(self):
        reg=self.root/'registry.json';reg.write_text('{}')
        inactive=self.reader_state();active=self.reader_state('active');enabled=self.reader_state('active','enabled')
        systemd=BackgroundSystemd();actions=[]
        with patch.object(okxbot,'REGISTRY',reg), patch.object(okxbot,'latest_engine'),              patch.object(okxbot,'reader_unit_state',side_effect=[inactive,active,enabled]),              patch.object(okxbot,'run') as run, patch('okx_reader_diagnostics.reader_health',return_value={'scheduling':'priority'}) as health:
            def dispatch(args, **kw):
                if args[1]=='enable': self.assertGreaterEqual(health.call_count,1)
                if args[2]==paths.READER_UNIT:actions.append(tuple(args[1:]))
                else:
                    self.assertEqual(actions,[('start',paths.READER_UNIT),('enable',paths.READER_UNIT)])
                    return systemd.run(args,**kw)
            run.side_effect=dispatch
            okxbot.cmd_reader_start()
            self.assertEqual(actions,[('start',paths.READER_UNIT),('enable',paths.READER_UNIT)])
            self.assertEqual(systemd.actions,[('start',paths.READER_WATCHDOG_UNIT),('enable',paths.READER_WATCHDOG_UNIT)])
            self.assertEqual(reg.read_text(),'{}')

    def test_already_healthy_enabled_reader_and_watchdog_no_restart(self):
        reg=self.root/'registry.json';reg.write_text('{}');systemd=BackgroundSystemd()
        systemd.states[paths.READER_WATCHDOG_UNIT].update(ActiveState='active',SubState='running',MainPID='123',UnitFileState='enabled')
        with patch.object(okxbot,'REGISTRY',reg), patch.object(okxbot,'latest_engine'),              patch.object(okxbot,'reader_unit_state',return_value=self.reader_state('active','enabled')),              patch.object(okxbot,'run',side_effect=systemd.run):
            okxbot.cmd_reader_start();self.assertEqual(systemd.actions,[])

    def test_watchdog_failure_is_visible_without_reader_restart(self):
        reg=self.root/'registry.json';reg.write_text('{}');systemd=BackgroundSystemd()
        systemd.fail_start.add(paths.READER_WATCHDOG_UNIT)
        with patch.object(okxbot,'REGISTRY',reg), patch.object(okxbot,'latest_engine'),              patch.object(okxbot,'reader_unit_state',return_value=self.reader_state('active','enabled')),              patch.object(okxbot,'run',side_effect=systemd.run):
            with self.assertRaisesRegex(RuntimeError,paths.READER_WATCHDOG_UNIT):okxbot.cmd_reader_start()
            self.assertEqual(systemd.actions,[('start',paths.READER_WATCHDOG_UNIT)])

    def test_bad_background_unit_fails_before_action(self):
        for key,value in [('Id','unexpected.service'),('LoadState','not-found'),('NeedDaemonReload','yes'),('UnitFileState','masked'),('ActiveState','activating')]:
            with self.subTest(key=key):
                systemd=BackgroundSystemd();unit=paths.FUNDING_TIMER;systemd.states[unit][key]=value
                with patch.object(okxbot,'run',side_effect=systemd.run):
                    with self.assertRaisesRegex(RuntimeError,unit):okxbot.ensure_background_unit(unit)
                self.assertEqual(systemd.actions,[])

    def test_active_but_disabled_timer_only_enables(self):
        systemd=BackgroundSystemd();unit=paths.FUNDING_TIMER
        systemd.states[unit].update(ActiveState='active',SubState='waiting')
        with patch.object(okxbot,'run',side_effect=systemd.run):
            okxbot.ensure_background_unit(unit);okxbot.ensure_background_unit(unit)
        self.assertEqual(systemd.actions,[('enable',unit)])

    def test_active_but_nonwaiting_timer_not_restarted_or_enabled(self):
        systemd=BackgroundSystemd();unit=paths.FUNDING_TIMER
        systemd.states[unit].update(ActiveState='active',SubState='elapsed')
        with patch.object(okxbot,'run',side_effect=systemd.run):
            with self.assertRaisesRegex(RuntimeError,unit):okxbot.ensure_background_unit(unit)
        self.assertEqual(systemd.actions,[])

    def test_failed_health_never_enables_or_restarts(self):
        reg=self.root/'registry.json';reg.write_text('{}')
        with patch.object(okxbot,'REGISTRY',reg), patch.object(okxbot,'latest_engine'), \
             patch.object(okxbot,'reader_unit_state',side_effect=[self.reader_state(),self.reader_state('active')]), \
             patch.object(okxbot,'run') as run, patch('okx_reader_diagnostics.reader_health',return_value=None), \
             patch.object(okxbot.time,'monotonic',side_effect=[0,21]):
            with self.assertRaisesRegex(RuntimeError,'Автозапуск не изменён'):
                okxbot.cmd_reader_start()
            run.assert_called_once_with(['systemctl','start',paths.READER_UNIT],timeout=45)

    def test_wrong_scheduling_never_enables(self):
        reg=self.root/'registry.json';reg.write_text('{}')
        with patch.object(okxbot,'REGISTRY',reg), patch.object(okxbot,'latest_engine'), \
             patch.object(okxbot,'reader_unit_state',return_value=self.reader_state('active')), \
             patch.object(okxbot,'run') as run, patch('okx_reader_diagnostics.reader_health',return_value={'scheduling':'mixed-fifo'}):
            with self.assertRaisesRegex(RuntimeError,'template differs'):
                okxbot.cmd_reader_start()
            run.assert_not_called()

    def test_missing_registry_or_invalid_credentials_block_before_systemctl(self):
        reg=self.root/'registry.json'
        with patch.object(okxbot,'REGISTRY',reg), patch.object(okxbot,'latest_engine'), \
             patch.object(okxbot,'reader_unit_state') as state, patch.object(okxbot,'run') as run:
            with self.assertRaisesRegex(RuntimeError,'Реестр Reader'):
                okxbot.cmd_reader_start()
            reg.write_text('{}');self.master.write_text('')
            with self.assertRaises(CredentialsUnavailable):okxbot.cmd_reader_start()
            state.assert_not_called();run.assert_not_called()

    def test_account_menu_dispatch_keeps_panic_and_reset_separate(self):
        with patch.object(okxbot,'_account_overview_data',side_effect=RuntimeError('fixture')), \
             patch.object(okxbot.curses,'wrapper',side_effect=lambda f:f(None)), \
             patch.object(okxbot.wizard,'menu',side_effect=[2,3,4,5]) as menu, \
             patch.object(okxbot,'cmd_reader_start') as reader, patch.object(okxbot,'cmd_account_reset') as reset, \
             patch.object(okxbot,'cmd_panic_all') as panic, patch.object(okxbot,'_pause_return'):
            okxbot.interactive_account_menu()
            reader.assert_called_once_with();reset.assert_called_once_with();panic.assert_called_once_with()
            self.assertEqual(menu.call_args.args[2][2],okxbot.READER_START_MENU)

    def test_cold_menu_then_new_reaches_wizard_without_trading(self):
        reg=self.root/'registry.json';reg.write_text('{}');base=self.root/'instances';base.mkdir()
        state=self.reader_state();ready=False;systemd=BackgroundSystemd();reader_actions=[]
        def dispatch(args, **kw):
            nonlocal state,ready
            if args[2]!=paths.READER_UNIT:return systemd.run(args,**kw)
            reader_actions.append(tuple(args[1:]))
            if args[1]=='start': state=self.reader_state('active');ready=True
            elif args[1]=='enable':
                self.assertTrue(ready);state=self.reader_state('active','enabled')
            else:self.fail('Unexpected systemctl action')
        def health(*args, **kw):return {'scheduling':'priority'} if ready else None
        with patch.object(okxbot,'BASE',base), patch.object(okxbot,'REGISTRY',reg), \
             patch.object(okxbot,'latest_engine'), patch.object(okxbot,'reader_unit_state',side_effect=lambda:state), \
             patch.object(okxbot,'run',side_effect=dispatch) as run, \
             patch('okx_reader_diagnostics.reader_health',side_effect=health), \
             patch.object(okxbot.curses,'wrapper',side_effect=lambda f:f(None)), \
             patch.object(okxbot.wizard,'wizard',return_value=None) as wizard, \
             patch.object(okxbot.wizard,'menu',side_effect=[2,5]), \
             patch.object(okxbot,'_account_overview_data',side_effect=RuntimeError('fixture')), \
             patch.object(okxbot,'_pause_return'), patch.object(okxbot.sys.stdin,'isatty',return_value=True), \
             patch.object(okxbot.sys.stdout,'isatty',return_value=True):
            with self.assertRaisesRegex(RuntimeError,'Управление аккаунтом'):okxbot.cmd_new(self.master)
            wizard.assert_not_called();run.assert_not_called()
            okxbot.interactive_account_menu()
            okxbot.cmd_new(self.master)
            wizard.assert_called_once()
            self.assertEqual(reader_actions,[('start',paths.READER_UNIT),('enable',paths.READER_UNIT)])
            self.assertEqual(systemd.actions,[('start',paths.READER_WATCHDOG_UNIT),('enable',paths.READER_WATCHDOG_UNIT)])
            self.assertEqual(reg.read_text(),'{}')

    def test_manager_start_has_pretrade_reader_sync(self):
        tree=ast.parse(Path(okxbot.__file__).read_text())
        fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='cmd_start')
        calls=[n for n in ast.walk(fn) if isinstance(n,ast.Call) and isinstance(n.func,ast.Name)]
        self.assertEqual(sum(n.func.id=='reader_registration_ready' for n in calls),2)

if __name__=='__main__': unittest.main()
