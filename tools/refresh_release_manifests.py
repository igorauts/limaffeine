#!/usr/bin/env python3
"""Refresh OFFLINE draft pins. Never deploys or publishes a release.

Published engine records are immutable: supply the trusted previous manifest
for subsequent releases. First release has an explicitly empty history.
The inventories are reviewed inputs, not inferred from arbitrary dependencies.
"""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]

def metadata(path):
    result = {}
    for stmt in ast.parse(path.read_text()).body:
        if isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Constant):
            for target in stmt.targets:
                if isinstance(target, ast.Name):
                    result[target.id] = stmt.value.value
    return result

def digest(root, name):
    p = root / name
    if p.is_symlink() or not p.is_file() or p.resolve() != root.resolve() / name:
        raise ValueError('Unsafe or missing source: ' + name)
    return hashlib.sha256(p.read_bytes()).hexdigest()

def encoded(value):
    return (json.dumps(value, indent=2, sort_keys=True) + '\n').encode()

def refresh(root, previous=None, *, initial=False):
    root = Path(root)
    if initial == (previous is not None):
        raise ValueError('Choose initial or trusted previous manifest')
    engine_meta = metadata(root / 'okx_version.py')
    manager_meta = metadata(root / 'okx_manager_version.py')
    engine = engine_meta['ENGINE_VERSION']; release = manager_meta['RELEASE_VERSION']
    for v in (engine, release):
        if not isinstance(v, str) or not re.fullmatch(r'\d+\.\d+\.\d+', v):
            raise ValueError('Invalid version')
    kind = manager_meta['RELEASE_KIND']
    if not ((kind == 'engine' and release == engine) or (kind == 'maintenance' and tuple(map(int, release.split('.'))) > tuple(map(int, engine.split('.'))))):
        raise ValueError('Invalid release identity')
    if engine_meta['RELEASE_VERSION'] != engine or engine_meta['RELEASE_KIND'] != 'engine':
        raise ValueError('Invalid engine metadata')
    history = {} if initial else json.loads(Path(previous).read_text())['engines']
    if initial and kind != 'engine':
        raise ValueError('Initial release must be full engine release')
    if not initial and kind == 'engine' and engine in history:
        raise ValueError('Published engine identity already exists')
    if not initial and kind == 'engine' and any(tuple(map(int, engine.split('.'))) <= tuple(map(int, v.split('.'))) for v in history):
        raise ValueError('Engine version must advance')
    if kind == 'maintenance' and engine not in history:
        raise ValueError('Maintenance engine not published')
    install = json.loads((root / 'install_manifest.json').read_text())
    deps = sorted(set(install['engine']) - {'okx_bot.py'})
    if not {'limaffeine_paths.py','limaffeine_credentials.py'} <= set(deps):
        raise ValueError('Missing engine architecture dependencies')
    current = json.loads((root / 'engine_manifest.json').read_text())
    template = current['engines'][current['current_version']]
    entry = dict(template, file='okx_bot.py', dependencies=deps,
                 dependency_sha256={n:digest(root,n) for n in deps}, sha256=digest(root,'okx_bot.py'))
    if kind == 'maintenance' and entry != history[engine]:
        raise ValueError('Maintenance changes published engine record')
    install.update(engine_version=engine, release_version=release)
    install['component_sha256'] = {src:digest(root,src) for group in ('reader','funding') for src in install[group].values()}
    install['deployment_sha256'] = {n:digest(root,n) for n in install['deployment_sha256']}
    pins = {p.name:digest(root,p.name) for p in sorted(root.glob('*.py'))}
    meta = {'engine_manifest.json','requirements.txt','okx_source_bundle.json','install_manifest.json'}
    if set(install['engine']) != set(deps)|{'okx_bot.py'} or not set(install['engine'])|meta <= set(install['shared']):
        raise ValueError('Incomplete engine inventory')
    if (set(install['shared'])-meta)|set(install['source_only']) != set(pins) or set(install['shared']) & set(install['source_only']):
        raise ValueError('Root source classification mismatch')
    if not set(install['telegram']) <= set(install['shared']):
        raise ValueError('Telegram inventory mismatch')
    install_bytes=encoded(install)
    manifest = dict(current, current_version=engine, engines={**history,engine:entry}, source_modules_sha256=pins, install_manifest_sha256=hashlib.sha256(install_bytes).hexdigest(), schema_version=engine_meta['STATE_SCHEMA'])
    manifest_bytes=encoded(manifest)
    required = set(deps)|{'okx_bot.py','okxbot.py','okx_setup.py','okx_version.py','okx_manager_version.py','okx_source_attestation.py','engine_manifest.json','requirements.txt','okx_start_audit.py'}
    bundle = json.loads((root/'okx_source_bundle.json').read_text())
    bundle.update(engine_dependencies=deps, engine_version=engine, release_version=release, state_schema=engine_meta['STATE_SCHEMA'], files={n:(hashlib.sha256(manifest_bytes).hexdigest() if n=='engine_manifest.json' else digest(root,n)) for n in required})
    # All outputs are draft metadata, not a signature or publication authorization.
    for name,data in [('install_manifest.json',install_bytes),('engine_manifest.json',manifest_bytes),('okx_source_bundle.json',encoded(bundle))]:
        (root/name).write_bytes(data)
    print('DRAFT_MANIFESTS_REFRESHED',release,engine,'engine_files',len(deps)+1,'root_modules',len(pins))

if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument('--initial',action='store_true')
    group.add_argument('--previous-manifest',type=Path)
    a=p.parse_args();refresh(ROOT,a.previous_manifest,initial=a.initial)
