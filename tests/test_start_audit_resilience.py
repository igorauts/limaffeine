"""Actual manager + isolated audit child, with a synthetic instance engine.
No exchange, systemd, credentials, production paths, or real sleeping.
"""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import okxbot as manager
import okx_start_audit as runner

ROOT = Path(__file__).resolve().parents[1]

# Uses the original Reader exception classes copied below, not a textual
# imitation. Synthetic engine has no network or trading capabilities.
ENGINE = """import os, json, sys
from pathlib import Path
from okx_position_reader_client import PositionReaderUnavailable, PositionReaderEmpty
AUDIT = os.getenv('OKX_GRID_AUDIT') == 'READ_ONLY'
LIVE = False
STATS_ONLY = TERMINAL_ONLY = False
ENV = {'OKX_POSITION_READER_SOCKET': '/unused/fixture.sock'}
class ExchangeTemporary(RuntimeError): pass
class RateLimitedError(ExchangeTemporary): pass
class ExchangeUnresolved(RuntimeError): pass
class API:
    def req(self, method, route):
        with open('rest.jsonl', 'a') as f:
            f.write(json.dumps([method,route])+'\\n')
        return []
A = API()
def main():
    assert AUDIT and not LIVE
    assert sys.argv == [str(Path(__file__))]
    attempts=Path('attempts')
    n=int(attempts.read_text()) if attempts.exists() else 0
    attempts.write_text(str(n+1))
    scenario=json.loads(Path('scenario.json').read_text())
    mode=scenario[min(n,len(scenario)-1)]
    if mode == 'pass':
        A.req('GET','/api/v5/account/config')
        return
    if mode == 'direct':
        A.req('GET','/api/v5/account/positions?instId=O-USDT-SWAP')
    if mode == 'post':
        A.req('POST','/api/v5/trade/order')
    if mode == 'exit0':
        sys.exit(0)
    if mode == 'exit75':
        sys.exit(75)
    if mode == 'interrupt':
        raise KeyboardInterrupt
    if mode == 'mismatch':
        raise ExchangeUnresolved('coverage mismatch')
    if mode == 'unknown_temp':
        raise ExchangeTemporary('unclassified condition')
    if mode == 'zero':
        raise ExchangeTemporary('zero unproved') from PositionReaderEmpty('zero')
    if mode == 'rate':
        raise RateLimitedError('GET rate limit')
    if mode == 'get_transport':
        raise ExchangeTemporary('GET transport') from ConnectionResetError()
    if mode == 'local_io':
        raise ExchangeTemporary('local IO') from PermissionError()
    raise ExchangeTemporary('generic Reader error') from PositionReaderUnavailable('fixture',reason=mode)
"""


class StartupResilience(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        (self.root/'okx_bot.py').write_text(ENGINE)
        for filename in ('okx_position_reader_client.py','okx_position_reader_core.py',
                         'limaffeine_paths.py','okx_positions_priority.py'):
            shutil.copy2(ROOT/filename, self.root/filename)
        (self.root/'.venv/bin').mkdir(parents=True)
        (self.root/'.venv/bin/python').symlink_to(sys.executable)
        self.entry={'path':str(self.root),'service':'limaffeine-grid-fixture'}
        self.stack.enter_context(patch.object(manager,'bot_path',return_value=self.root))
        self.stdout=io.StringIO()
        self.stack.enter_context(contextlib.redirect_stdout(self.stdout))
        self.children=[]
        self.calls=[]
        self.delays=[]

        def run(args, **kw):
            self.calls.append((args,kw))
            self.assertEqual(args[-2], str(ROOT/'okx_start_audit.py'))
            self.assertEqual(args[1:4], ['-I','-B','-u'])
            self.assertEqual({k:v for k,v in kw['env'].items() if k.startswith('OKX_GRID_')},
                             {'OKX_GRID_AUDIT':'READ_ONLY'})
            result = subprocess.run(args,capture_output=True,text=True,**kw)
            self.children.append(result)
            return result
        self.stack.enter_context(patch.object(manager,'run',side_effect=run))
        # Patch only the manager's binding, never the shared time module used by subprocess.
        self.stack.enter_context(patch.object(manager,'time',Mock(wraps=manager.time)))
        self.stack.enter_context(patch.object(manager.time,'sleep',side_effect=self.delays.append))

    def scenario(self,*modes):
        (self.root/'scenario.json').write_text(json.dumps(modes))

    def attempt_count(self):
        return int((self.root/'attempts').read_text()) if (self.root/'attempts').exists() else 0

    def test_incident_then_full_audit_success(self):
        self.scenario('okx_error','pass')
        with patch.dict(os.environ,{'OKX_GRID_LIVE':'CONFIRM','OKX_GRID_STATS':'ONCE',
               'OKX_GRID_ISOLATION_AUDIT':'1','OKX_GRID_DETACH_RESUME_AUDIT':'1'}):
            manager.audit_entry(self.entry)
        self.assertEqual(self.attempt_count(),2)
        self.assertEqual(self.delays,[2])
        self.assertEqual([r.returncode for r in self.children],[75,0])
        self.assertIn('reason=reader_upstream_unverified',self.children[0].stderr)
        self.assertIn('восстановлена',self.stdout.getvalue())
        self.assertEqual((self.root/'rest.jsonl').read_text().splitlines(),
                         ['["GET", "/api/v5/account/config"]'])

    def test_third_attempt_success(self):
        self.scenario('ipc_timeout','quota_timeout','pass')
        manager.audit_entry(self.entry)
        self.assertEqual([r.returncode for r in self.children],[76,77,0])
        self.assertEqual(self.delays,[2,4])

    def test_exhausted_no_fourth_attempt(self):
        self.scenario('okx_rate_limit')
        with self.assertRaisesRegex(RuntimeError,'Бот не запущен'):
            manager.audit_entry(self.entry)
        self.assertEqual(self.attempt_count(),3)
        self.assertEqual(self.delays,[2,4])
        self.assertEqual([r.returncode for r in self.children],[78]*3)
        self.assertFalse((self.root/'rest.jsonl').exists())

    def test_invalid_zero_rejected_without_retry(self):
        self.scenario('zero','pass')
        with self.assertRaisesRegex(RuntimeError,'Бот не запущен'):
            manager.audit_entry(self.entry)
        self.assertEqual(self.attempt_count(),1)
        self.assertIn('reader_zero_unproven',self.children[0].stderr)
        self.assertEqual(self.delays,[])

    def test_logical_and_unknown_errors_never_retry(self):
        for mode in ('invalid_request','snapshot_rejected','reader_rejected',
                     'unknown_reason','mismatch','unknown_temp','local_io'):
            with self.subTest(mode=mode):
                (self.root/'attempts').unlink(missing_ok=True)
                self.scenario(mode,'pass')
                with self.assertRaisesRegex(RuntimeError,'Бот не запущен'):
                    manager.audit_entry(self.entry)
                self.assertEqual(self.attempt_count(),1)
                self.assertEqual(self.children[-1].returncode,1)
        self.assertEqual(self.delays,[])

    def test_direct_get_and_post_forbidden_before_api(self):
        for mode in ('direct','post'):
            with self.subTest(mode=mode):
                (self.root/'attempts').unlink(missing_ok=True)
                self.scenario(mode,'pass')
                with self.assertRaisesRegex(RuntimeError,'Бот не запущен'):
                    manager.audit_entry(self.entry)
                self.assertEqual(self.attempt_count(),1)
                self.assertIn('forbids exchange writes and direct position GET',self.children[-1].stderr)
                self.assertFalse((self.root/'rest.jsonl').exists())
        self.assertFalse(self.delays)

    def test_arbitrary_exit_and_interrupt_do_not_authorize_start(self):
        for mode in ('exit0','exit75','interrupt'):
            with self.subTest(mode=mode):
                (self.root/'attempts').unlink(missing_ok=True)
                self.scenario(mode,'pass')
                with self.assertRaisesRegex(RuntimeError,'Бот не запущен'):
                    manager.audit_entry(self.entry)
                self.assertEqual(self.attempt_count(),1)
                self.assertNotIn(self.children[-1].returncode, (0,*runner.RETRY_REASONS))
        self.assertEqual(self.delays,[])

    def test_get_transport_and_rate_recover(self):
        self.scenario('get_transport','rate','pass')
        manager.audit_entry(self.entry)
        self.assertEqual([r.returncode for r in self.children],[79,79,0])
        self.assertEqual(self.delays,[2,4])

    def test_total_budget_no_retry_when_delay_would_exceed_it(self):
        self.scenario('okx_error','pass')
        with patch.object(manager.time,'monotonic',side_effect=[0,0,179]):
            with self.assertRaisesRegex(RuntimeError,'Бот не запущен'):
                manager.audit_entry(self.entry)
        self.assertEqual(self.attempt_count(),1)
        self.assertEqual(self.delays,[])

    def test_subprocess_timeout_fails_closed(self):
        with patch.object(manager,'run',side_effect=subprocess.TimeoutExpired('fixture',180)) as run:
            with self.assertRaisesRegex(RuntimeError,'Время проверки'):
                manager.audit_entry(self.entry)
        run.assert_called_once()
        self.assertEqual(self.delays,[])

    def test_cmd_start_exhausted_audits_never_ask_or_activate(self):
        self.scenario('okx_error')
        cfg=self.root/'config.json'
        original=json.dumps({'instrument':'O-USDT-SWAP','live_trading':False,
                             'grid_step':'0.005','take_profit':'0.005'})
        cfg.write_text(original)
        with contextlib.ExitStack() as stack:
            for k,v in dict(find_entry=lambda n:('fixture',self.entry),
                  unit_name=lambda e:'limaffeine-grid-fixture.service',
                  instance_terminal=lambda e:False,control_desired=lambda e:'RUN',
                  service_running=lambda u:False,account_soft_active=lambda:False,
                  scan_other_live_same_instrument=lambda *a:None,
                  reader_registration_ready=lambda *a:None).items():
                stack.enter_context(patch.object(manager,k,v))
            confirm=stack.enter_context(patch.object(manager,'_read_start_confirmation'))
            background=stack.enter_context(patch.object(manager,'ensure_background_unit'))
            with self.assertRaisesRegex(RuntimeError,'Бот не запущен'):
                manager.cmd_start('fixture')
            confirm.assert_not_called();background.assert_not_called()
        self.assertEqual(cfg.read_text(),original)
        self.assertEqual(self.attempt_count(),3)
        self.assertEqual(len(self.calls),3)  # only strictly read-only audit children

    def test_cmd_start_recovery_still_requires_confirmation(self):
        self.scenario('okx_error','pass')
        cfg=self.root/'config.json'
        original=json.dumps({'instrument':'O-USDT-SWAP','live_trading':False,
                             'grid_step':'0.005','take_profit':'0.005'})
        cfg.write_text(original)
        with contextlib.ExitStack() as stack:
            for k,v in dict(find_entry=lambda n:('fixture',self.entry),
                  unit_name=lambda e:'limaffeine-grid-fixture.service',
                  instance_terminal=lambda e:False,control_desired=lambda e:'RUN',
                  service_running=lambda u:False,account_soft_active=lambda:False,
                  scan_other_live_same_instrument=lambda *a:None,
                  reader_registration_ready=lambda *a:None).items():
                stack.enter_context(patch.object(manager,k,v))
            confirm=stack.enter_context(patch.object(manager,'_read_start_confirmation',return_value=False))
            background=stack.enter_context(patch.object(manager,'ensure_background_unit'))
            manager.cmd_start('fixture')
            confirm.assert_called_once_with('fixture');background.assert_not_called()
        self.assertEqual(cfg.read_text(),original)
        self.assertEqual(self.attempt_count(),2)
        self.assertEqual(len(self.calls),2)


if __name__ == '__main__':
    unittest.main()
