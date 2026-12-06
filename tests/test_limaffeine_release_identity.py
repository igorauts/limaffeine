"""First product identity, source/installed dependency and deployment pins.
All writes are isolated temporary fixtures; no credentials or systemd calls.
"""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from tools.refresh_release_manifests import refresh
from tools.export_component import export
from okx_dependency_attestation import verify
from okx_install_manifest import load
from okx_source_attestation import verify_bundle, verify_instance
from okx_version import ENGINE_VERSION
from okx_manager_version import RELEASE_VERSION
from okx_stats_ui import requires_structured_snapshot

ROOT=Path(__file__).resolve().parents[1]
ARCHITECTURE={'limaffeine_paths.py','limaffeine_credentials.py'}

def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def read(p):return json.loads(p.read_text())

class ReleaseIdentity(unittest.TestCase):
    def setUp(self):
        self.manifest=read(ROOT/'engine_manifest.json')
        self.inventory=load(ROOT,self.manifest)
        self.entry=self.manifest['engines'][ENGINE_VERSION]

    def source_copy(self,base):
        root=base/'source'
        shutil.copytree(ROOT,root,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        return root

    def test_all_architecture_files_are_pinned(self):
        self.assertLessEqual(ARCHITECTURE,set(self.entry['dependencies']))
        self.assertLessEqual(ARCHITECTURE,set(self.inventory['telegram']))
        self.assertLessEqual(ARCHITECTURE,set(self.inventory['funding']))
        self.assertEqual(verify(ROOT,self.manifest),len(self.manifest['source_modules_sha256']))
        self.assertEqual(verify_bundle(ROOT)['release_version'],RELEASE_VERSION)
        for name in ARCHITECTURE:
            self.assertEqual(self.entry['dependency_sha256'][name],digest(ROOT/name))
            self.assertEqual(self.inventory['component_sha256'][name],digest(ROOT/name))

    def test_new_instance_rejects_drift_in_both_foundations(self):
        with tempfile.TemporaryDirectory() as td:
            dest=Path(td)
            for name in self.inventory['engine']+['requirements.txt']:shutil.copy2(ROOT/name,dest/name)
            self.assertTrue(verify_instance(dest,ROOT))
            for name in sorted(ARCHITECTURE):
                p=dest/name;original=p.read_bytes();p.write_bytes(original+b'\n# drift\n')
                with self.assertRaisesRegex(RuntimeError,'SOURCE_PIN_MISMATCH'):verify_instance(dest,ROOT)
                p.write_bytes(original)
                p.unlink()
                with self.assertRaisesRegex(RuntimeError,'SOURCE_PIN_UNSAFE_OR_MISSING'):verify_instance(dest,ROOT)
                p.write_bytes(original)

    def test_deployment_drift_blocks_source_install(self):
        with tempfile.TemporaryDirectory() as td:
            root=self.source_copy(Path(td))
            for name in self.inventory['deployment_sha256']:
                p=root/name;raw=p.read_bytes();p.write_bytes(raw+b'\n# drift\n')
                with self.assertRaisesRegex(RuntimeError,'Deployment source drift'):load(root,self.manifest)
                p.write_bytes(raw)
            self.assertEqual(load(root,self.manifest),self.inventory)

    def test_funding_export_has_closed_local_imports(self):
        with tempfile.TemporaryDirectory() as td:
            out=export('funding',Path(td)/'funding')
            code='import sys; sys.path.insert(0,sys.argv[1]); import okx_funding_collector, okx_funding_view, limaffeine_credentials; print("FUNDING_IMPORT=PASS")'
            proc=subprocess.run([sys.executable,'-I','-B','-c',code,str(out)],capture_output=True,text=True,timeout=10,check=True,cwd=td)
            self.assertIn('FUNDING_IMPORT=PASS',proc.stdout)

    def test_unknown_legacy_financial_version_fails_closed(self):
        self.assertTrue(requires_structured_snapshot({'version':'99.99.99'},{'bot_version':'99.99.99'}))
        self.assertTrue(requires_structured_snapshot({'version':ENGINE_VERSION},{'bot_version':ENGINE_VERSION}))

    def test_generator_preserves_previous_engine_and_rejects_reuse(self):
        with tempfile.TemporaryDirectory() as td:
            base=Path(td);root=self.source_copy(base)
            previous=base/'published.json';shutil.copy2(root/'engine_manifest.json',previous)
            manager=root/'okx_manager_version.py'
            manager.write_text(manager.read_text().replace('RELEASE_VERSION = '+repr(RELEASE_VERSION),'RELEASE_VERSION = '+repr(ENGINE_VERSION)).replace("RELEASE_KIND = 'maintenance'","RELEASE_KIND = 'engine'"))
            with self.assertRaisesRegex(ValueError,'already exists'):refresh(root,previous)
            # Simulate a subsequent full release using temporary metadata, never
            # rewrite a published identity or touch any real runtime files.
            later='.'.join([*RELEASE_VERSION.split('.')[:2],str(int(RELEASE_VERSION.split('.')[2])+1)])
            for name in ('okx_version.py','okx_manager_version.py'):
                p=root/name;s=p.read_text().replace(repr(ENGINE_VERSION),repr(later));p.write_text(s)
            refresh(root,previous)
            new=read(root/'engine_manifest.json')
            self.assertEqual(new['engines'][ENGINE_VERSION],self.entry)
            self.assertEqual(new['current_version'],later)
            self.assertEqual(verify(root,new),len(new['source_modules_sha256']))
            self.assertEqual(load(root,new)['release_version'],later)

    def test_generator_maintenance_cannot_repin_changed_engine(self):
        with tempfile.TemporaryDirectory() as td:
            base=Path(td);root=self.source_copy(base)
            previous=base/'published.json';shutil.copy2(root/'engine_manifest.json',previous)
            later='.'.join([*RELEASE_VERSION.split('.')[:2],str(int(RELEASE_VERSION.split('.')[2])+1)])
            p=root/'okx_manager_version.py';p.write_text(p.read_text().replace(repr(RELEASE_VERSION),repr(later)).replace("RELEASE_KIND = 'engine'","RELEASE_KIND = 'maintenance'"))
            refresh(root,previous)
            self.assertEqual(read(root/'engine_manifest.json')['engines'][ENGINE_VERSION],self.entry)
            p=root/'limaffeine_paths.py';p.write_bytes(p.read_bytes()+b'\n# drift\n')
            with self.assertRaisesRegex(ValueError,'Maintenance changes published engine record'):refresh(root,previous)

if __name__=='__main__':unittest.main()
