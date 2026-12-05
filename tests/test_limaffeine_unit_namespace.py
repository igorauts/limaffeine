"""Offline checks for service identity and old-project conflict detection."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import limaffeine_paths as p
import okxbot as m
import okx_instance_discovery as d
import okx_panic_all as panic
import okx_observers as observers
import okx_position_reader_service as reader
import okx_position_reader_watchdog as watchdog
import okx_live_upgrade as upgrade
ROOT=Path(__file__).resolve().parents[1]
class UnitNamespace(unittest.TestCase):
    def test_canonical_names(self):
        service=p.grid_service('example-01')
        self.assertEqual(service,'limaffeine-grid-example-01')
        self.assertEqual(m.unit_name({'service':service}),service+'.service')
        self.assertEqual(observers.unit_name(service,'combined'),'observer-'+service+'-combined.service')
        self.assertEqual(p.GRID_DROPIN,'limaffeine-grid-.service.d')
        self.assertEqual(watchdog.UNIT,p.READER_UNIT)
        self.assertEqual(upgrade.TELEGRAM_UNIT,p.TELEGRAM_UNIT)
        self.assertEqual(m.TELEGRAM_MONITOR_UNIT,p.TELEGRAM_UNIT)
    def test_reject_foreign_or_unsafe_dispatch(self):
        for service in ('okx-grid-example','okx-bot01','limaffeine-position-reader','limaffeine-grid-../x'):
            with self.assertRaises(ValueError): m.unit_name({'service':service})
            with self.assertRaises(ValueError): observers.unit_name(service,'combined')
        for slug in ('../x','a b','A',''):
            with self.assertRaises(ValueError):p.grid_service(slug)
    def test_unit_templates_agree(self):
        rd=ROOT/'deploy/reader'; fd=ROOT/'funding/systemd'
        self.assertTrue((rd/p.READER_UNIT).is_file())
        self.assertIn('After='+p.READER_UNIT+'\n',(rd/p.READER_WATCHDOG_UNIT).read_text())
        self.assertTrue((fd/p.FUNDING_UNIT).is_file())
        self.assertIn('Unit='+p.FUNDING_UNIT+'\n',(fd/p.FUNDING_TIMER).read_text())
        self.assertIn(p.GRID_DROPIN,(rd/'05-quota-boot-safety.conf').read_text())
        self.assertIn('--service limaffeine-grid-example',m.unit_text(Path('/tmp/example'),'okx_bot.py','Example'))
        self.assertFalse(list(rd.glob('okx-*.service')))
        self.assertFalse(list(fd.glob('okx-*.service')))
    def test_unknown_active_old_and_new_block_discovery(self):
        with tempfile.TemporaryDirectory() as td:
            base=Path(td);(base/'registry.json').write_text('{}')
            for unit in ('okx-grid-foreign.service','okx-bot01.service','limaffeine-grid-unknown.service'):
                for state in ('active','activating','reloading'):
                    with self.subTest(unit=unit,state=state),self.assertRaisesRegex(d.DiscoveryError,'Unregistered active'):
                        d.discover_single_account(base,base,systemd_listing=f'{unit} loaded {state} running')
    def test_old_namespace_not_adopted_as_new(self):
        with tempfile.TemporaryDirectory() as td:
            base=Path(td);(base/'registry.json').write_text(json.dumps({'old':{'service':'okx-grid-old','path':str(base/'old')}}))
            with self.assertRaisesRegex(d.DiscoveryError,'Invalid instance unit'):
                d.discover_single_account(base,base,systemd_listing='')
    def test_panic_blocks_unknown_old_active_before_dispatch(self):
        with tempfile.TemporaryDirectory() as td:
            base=Path(td);reg=base/'registry.json';reg.write_text('{}')
            for unit in ('okx-grid-foreign.service','okx-bot01.service'):
                with patch.object(panic.subprocess,'run',return_value=subprocess.CompletedProcess([],0,f'{unit} loaded active running','')) as run:
                    with self.assertRaisesRegex(RuntimeError,'Unknown active legacy'):panic.survey(base,reg,base)
                    self.assertEqual(run.call_count,1)
                    self.assertIn(p.LEGACY_GRID_GLOB,run.call_args.args[0])
    def test_reader_rejects_foreign_unit_before_systemctl(self):
        with patch.object(reader.subprocess,'run') as run:
            self.assertFalse(reader._terminal_unit_inactive('okx-grid-old'))
            self.assertFalse(reader._terminal_unit_inactive('limaffeine-grid-../bad'))
            run.assert_not_called()
    def test_registered_new_unit_discovery(self):
        with tempfile.TemporaryDirectory() as td:
            base=Path(td);root=base/'example';root.mkdir()
            (root/'config.json').write_text(json.dumps({'instrument':'BTC-USDT-SWAP','version':'0.7.91'}))
            service=p.grid_service('example');unit=service+'.service'
            (base/unit).touch();(base/'registry.json').write_text(json.dumps({'Example':{'service':service,'path':str(root)}}))
            with patch.object(d,'_require_api_key'):
                result=d.discover_single_account(base,base,systemd_listing=f'{unit} loaded active running')
            self.assertEqual([(x.service,x.root,x.systemd_state) for x in result],[(unit,root,'active')])
if __name__=='__main__':unittest.main()
