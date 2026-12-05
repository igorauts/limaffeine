"""Offline filesystem contract. Never touches production directories or invokes systemd."""
import ast
from pathlib import Path
import tempfile
import unittest
import limaffeine_paths as p
import okxbot as manager
import okx_live_upgrade as upgrade
import rollout_preflight as rollout
import okx_position_reader_client as client
import okx_position_reader_watchdog as watchdog
import okx_reader_diagnostics as diag
import okx_emergency_gate as emergency
import okx_funding_view as funding
import okx_telegram_delivery as delivery
import okx_panic_cleanup as cleanup

ROOT=Path(__file__).resolve().parents[1]
class Layout(unittest.TestCase):
    def test_account_durable_and_emergency_separate(self):
        for path in (p.POSITIONS_GATE,p.FILLS_GATE,p.SOFT_LATCH):
            self.assertEqual(path.parent,p.ACCOUNT_STATE)
        self.assertEqual(manager.ACCOUNT_SOFT_LATCH,p.SOFT_LATCH)
        self.assertEqual(rollout.QUOTAS,{'OKX_ACCOUNT_POSITIONS_GATE_PATH':p.POSITIONS_GATE,'OKX_FILL_HISTORY_GATE_PATH':p.FILLS_GATE})
        self.assertEqual(emergency.EmergencyPositionsGate.DEFAULT_PATH,p.EMERGENCY_GATE)
        self.assertEqual(p.EMERGENCY_GATE.parent,p.LOCKS)
    def test_all_reader_endpoints(self):
        self.assertEqual(client.READER_SYSTEMD_SOCKET,p.READER_SOCKET)
        for module in (manager,watchdog,diag):
            self.assertEqual(getattr(module,'READER_SOCKET',getattr(module,'SOCKET',None)),str(p.READER_SOCKET))
        text=(ROOT/'deploy/reader/limaffeine-position-reader.service').read_text()
        for value in (p.READER_SOCKET,p.REGISTRY,p.ACCOUNT_ENV,p.POSITIONS_GATE,p.SHARED_CODE): self.assertIn(str(value),text)
        self.assertIn('RuntimeDirectory=limaffeine/reader\n',text)
        self.assertIn(str(p.READER_SOCKET),(ROOT/'deploy/reader/20-reader-alerts.conf').read_text())
    def test_registry_and_instance_roots(self):
        self.assertEqual(manager.BASE,p.INSTANCES)
        self.assertEqual(manager.REGISTRY,p.REGISTRY)
        self.assertEqual(cleanup.BOT_ROOT,p.INSTANCES)
        self.assertEqual(upgrade.BASE,p.INSTANCES)
        self.assertEqual(p.registry_for(p.INSTANCES),p.REGISTRY)
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(p.registry_for(Path(d)),Path(d)/'registry.json')
    def test_independent_code_roots(self):
        self.assertEqual(upgrade.SHARED,p.SHARED_CODE)
        self.assertEqual(upgrade.TELEGRAM_ROOT,p.TELEGRAM_CODE)
        self.assertEqual(upgrade.FUNDING_ROOT,p.FUNDING_CODE)
        self.assertEqual(len({p.SHARED_CODE,p.TELEGRAM_CODE,p.FUNDING_CODE}),3)
        self.assertEqual(upgrade.BACKUPS,p.UPGRADE_BACKUPS)
    def test_persistent_views(self):
        self.assertEqual(delivery.STATE_PATH,p.TELEGRAM_SNAPSHOT)
        self.assertEqual(funding.TERMINAL_DB,p.FUNDING_DB)
        self.assertEqual(watchdog.STATE,p.WATCHDOG_STATE)
        text=(ROOT/'funding/systemd/limaffeine-funding-collector.service').read_text()
        for value in (p.FUNDING_CODE,p.INSTANCES,p.REGISTRY,p.FUNDING): self.assertIn(str(value),text)
        self.assertNotIn('EnvironmentFile=',text)
    def test_shared_boot_directory_not_reader_owned(self):
        text=(ROOT/'deploy/limaffeine.tmpfiles.conf').read_text()
        for directory in (p.RUN,p.LOCKS):self.assertIn(f'd {directory} 0700 root root -',text)
        self.assertEqual(watchdog.LOCK.parent,p.LOCKS)
        self.assertEqual(upgrade.LOCK.parent,p.LOCKS)
    def test_no_old_paths_in_runtime_python_literals(self):
        old=('/root/okx','/opt/okx','/etc/okx','/srv/okx','/var/lib/okxbot','/run/okx','/run/lock/okxbot','.okxbot_registry.json')
        for file in list(ROOT.glob('*.py'))+list((ROOT/'funding').glob('*.py')):
            tree=ast.parse(file.read_text())
            for node in ast.walk(tree):
                if isinstance(node,ast.Constant) and isinstance(node.value,str):
                    self.assertFalse(any(x in node.value for x in old),(file.name,node.lineno,node.value[:100]))
if __name__=='__main__':unittest.main()
