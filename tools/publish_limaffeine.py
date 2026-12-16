#!/usr/bin/env python3
"""Manifest-driven release transport. Active releases require deployment proof.

Never installs, starts, restarts, or trades. Stage is read-only remotely;
resume is the explicit publication action. No automatic remote repair/force.
"""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import tempfile
import time
import zipfile

sys.dont_write_bytecode = True
SOURCE = Path(__file__).resolve().parents[1]
STAGE_ROOT = Path('/srv')
sys.path.insert(0, str(SOURCE))
from tests.verify_release_asset import verify
from tools.install_limaffeine import file_plan, UNITS, PATTERNS

class Blocked(RuntimeError):
    pass


def require(ok, message):
    if not ok:
        raise Blocked(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def regular(path):
    path = Path(path)
    require(stat.S_ISREG(path.lstat().st_mode), 'Not regular: '+str(path))
    return path.read_bytes()


def strict_json(data):
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, 'Duplicate JSON key: '+key)
            result[key] = value
        return result
    return json.loads(data, object_pairs_hook=pairs)


def digest_field(value):
    return isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value) is not None


def version_tuple(value):
    require(isinstance(value, str) and re.fullmatch(r'(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)', value), 'Invalid version')
    return tuple(map(int, value.split('.')))


def package(path, expected):
    require(digest_field(expected) and sha(regular(path)) == expected, 'Candidate SHA mismatch')
    release, engine, _ = verify(path)
    with zipfile.ZipFile(path) as z:
        infos = z.infolist()
        require(sum(i.file_size for i in infos) <= 80_000_000, 'ZIP total size')
        result = {}
        for i in infos:
            n = i.filename
            p = PurePosixPath(n)
            require(p.as_posix() == n and not p.is_absolute() and '..' not in p.parts and not any(x in ('.git','.env','state','logs','__pycache__') for x in p.parts), 'Unsafe ZIP path: '+n)
            require(not n.endswith(('.key','.pem','.sqlite','.sqlite3','.db','.pyc','.gpg')) and p.name not in ('account.env','telegram.env','.okxbot_account.env','github-token.txt','config.json'), 'Private ZIP path: '+n)
            mode = (i.external_attr >> 16) & 0o7777
            require(mode in (0o644,0o755), 'Unexpected ZIP mode: '+n)
            result[n] = (z.read(i), mode)
    require(not any(str(p) in result for n in result for p in PurePosixPath(n).parents if str(p) != '.'), 'ZIP file/directory collision')
    return release, engine, result


def plan(raw, archive):
    m = strict_json(raw)
    require(isinstance(m, dict) and set(m) == {'schema','repository','repository_id','mode','candidate_sha256','release','engine','title','notes_path','notes_sha256','parent'}, 'Publication manifest fields')
    require(m['schema'] == 1 and m['repository'] == 'igorauts/limaffeine', 'Unexpected publication target')
    require(type(m['repository_id']) is int and m['repository_id'] > 0, 'Repository ID required')
    require(m['mode'] in ('initial-empty','initial-live','active-fleet'), 'Publication proof mode')
    require(version_tuple(m['release']) >= version_tuple(m['engine']), 'Version order')
    require(isinstance(m['title'],str) and m['title'].strip() and '\n' not in m['title'] and len(m['title']) <= 200, 'Title invalid')
    require(isinstance(m['notes_path'],str) and m['notes_path'].endswith('.md') and digest_field(m['notes_sha256']), 'Notes identity')
    release, engine, blobs = package(archive,m['candidate_sha256'])
    require((release,engine)==(m['release'],m['engine']), 'Candidate identity')
    require(m['notes_path'] in blobs and sha(blobs[m['notes_path']][0]) == m['notes_sha256'], 'Release notes pin mismatch')
    notes = blobs[m['notes_path']][0].decode('utf-8')
    require(bool(notes.strip()), 'Missing release notes')
    history = strict_json(blobs['engine_manifest.json'][0])['engines']
    if m['mode'] in ('initial-empty','initial-live'):
        require(m['parent'] is None and release==engine and set(history)=={engine}, 'Initial release history must be empty before current engine')
    else:
        # Do not allow a later release to bypass active proof via an empty manifest.
        p=m['parent']
        require(isinstance(p,dict) and set(p)=={'release','commit','asset_sha256'}, 'Parent pin required')
        require(version_tuple(p['release'])<version_tuple(release) and re.fullmatch(r'[0-9a-f]{40}',p['commit']) and digest_field(p['asset_sha256']), 'Invalid parent pins')
    return m, blobs, notes



# One-time archival migration from the published v0.1.2 asset only.
# These historical names and digest are immutable migration evidence, not a
# runtime release selector. No arbitrary relocation or deletion is allowed.
ARCHIVAL_PARENT_SHA256 = 'd5c6cc71970f24ba9c0f01c415679693a992b31c22c2582961d56ad761aba0b6'
ARCHIVAL_MOVES = {
    'REFACTOR_COMPATIBILITY.md': 'docs/history/REFACTOR_COMPATIBILITY.md',
    'RELEASE_NOTES_FUNDING.md': 'docs/history/RELEASE_NOTES_FUNDING.md',
    'RELEASE_NOTES_TELEGRAM_FUNDING.md': 'docs/history/RELEASE_NOTES_TELEGRAM_FUNDING.md',
    'RELEASE_NOTES_V010.md': 'docs/releases/RELEASE_NOTES_V010.md',
    'RELEASE_NOTES_V011.md': 'docs/releases/RELEASE_NOTES_V011.md',
    'RELEASE_NOTES_V012.md': 'docs/releases/RELEASE_NOTES_V012.md',
    'RELEASE_NOTES_V0781.md': 'docs/history/RELEASE_NOTES_V0781.md',
    'RELEASE_NOTES_V0782.md': 'docs/history/RELEASE_NOTES_V0782.md',
    'RELEASE_NOTES_V0783.md': 'docs/history/RELEASE_NOTES_V0783.md',
    'RELEASE_NOTES_V0785.md': 'docs/history/RELEASE_NOTES_V0785.md',
    'RELEASE_NOTES_V0786.md': 'docs/history/RELEASE_NOTES_V0786.md',
    'RELEASE_NOTES_V0787.md': 'docs/history/RELEASE_NOTES_V0787.md',
    'RELEASE_NOTES_V0788.md': 'docs/history/RELEASE_NOTES_V0788.md',
    'RELEASE_NOTES_V0789.md': 'docs/history/RELEASE_NOTES_V0789.md',
    'RELEASE_NOTES_V0790.md': 'docs/history/RELEASE_NOTES_V0790.md',
    'RELEASE_NOTES_V0791.md': 'docs/history/RELEASE_NOTES_V0791.md',
    'RELEASE_NOTES_V0792.md': 'docs/history/RELEASE_NOTES_V0792.md',
    'SAFETY_REVIEW.md': 'docs/history/SAFETY_REVIEW.md',
    'V0735_LIVE_RELEASE_NOTES_RU.md': 'docs/history/V0735_LIVE_RELEASE_NOTES_RU.md',
    'V0735_OFFLINE_RELEASE_NOTES_RU.md': 'docs/history/V0735_OFFLINE_RELEASE_NOTES_RU.md',
    'V0786_MAINTENANCE_OFFLINE.md': 'docs/history/V0786_MAINTENANCE_OFFLINE.md',
    'V_NEXT_OFFLINE_CANDIDATE.md': 'docs/history/V_NEXT_OFFLINE_CANDIDATE.md',
    'FOUR_CHANGES_TEST_SHA256.json': 'docs/history/FOUR_CHANGES_TEST_SHA256.json',
}
ARCHIVAL_CHANGELOG = 'docs/history/CHANGELOG_V012_ORIGINAL.md'


def validate_document_history(prior, new, parent_sha256):
    migration = parent_sha256 == ARCHIVAL_PARENT_SHA256
    if migration:
        for old_path, new_path in ARCHIVAL_MOVES.items():
            require(old_path in prior and new_path not in prior and
                    old_path not in new and new.get(new_path)==prior[old_path],
                    'Protected archival move drift: '+old_path)
        require(ARCHIVAL_CHANGELOG not in prior and
                new.get(ARCHIVAL_CHANGELOG)==prior['CHANGELOG.md'],
                'Protected original changelog drift')
    for n in prior:
        if n.startswith(('docs/history/','docs/releases/','historical/','RELEASE_NOTES','V0735_')):
            if migration and n in ARCHIVAL_MOVES:
                continue # already checked exact destination, bytes and mode above
            require(new.get(n)==prior[n],'Protected historical file drift: '+n)
    oldlog=prior['CHANGELOG.md'][0];newlog=new['CHANGELOG.md'][0]
    if migration:
        marker=b'## v0.7.92 '
        require(oldlog.count(marker)==1 and oldlog.startswith(b'# Changelog\n\n'),
                'Historical changelog boundary drift')
        retained=oldlog.removeprefix(b'# Changelog\n\n').split(marker,1)[0].rstrip()+b'\n'
        require(newlog.endswith(retained),'Retained Limaffeine changelog drift')
    else:
        require(newlog.endswith(oldlog.removeprefix(b'# Changelog\n\n')),'Historical changelog drift')


def parent_delta(m, parent_archive, new):
    """Offline parent identity/history gate; no network or deployment actions.

    The exact delta must be reviewed as part of a stage receipt. Historical
    engine records are immutable even when the current engine advances.
    """
    p=m['parent'];require(m['mode']=='active-fleet' and isinstance(p,dict),'Parent mode required')
    release, engine, prior=package(parent_archive,p['asset_sha256'])
    require(release==p['release'] and version_tuple(release)<version_tuple(m['release']),'Parent release identity')
    old_manifest=strict_json(prior['engine_manifest.json'][0]);new_manifest=strict_json(new['engine_manifest.json'][0])
    old=old_manifest['engines'];fresh=new_manifest['engines']
    require(all(fresh.get(v)==record for v,record in old.items()),'Published engine history drift')
    require(old_manifest['current_version']==engine and new_manifest['current_version']==m['engine'],'Current engine identity')
    if m['engine']==engine:
        require(fresh==old,'Maintenance engine history drift')
        require(all(new[n]==prior[n] for n in [old[engine]['file'],*old[engine]['dependencies']]),'Maintenance engine bytes/modes drift')
    else:
        require(version_tuple(m['engine'])>version_tuple(engine) and m['release']==m['engine'] and set(fresh)-set(old)=={m['engine']},'Engine release history progression')
    validate_document_history(prior,new,p['asset_sha256'])
    return {'added':sorted(set(new)-set(prior)),'removed':sorted(set(prior)-set(new)),
            'changed':sorted(n for n in set(prior)&set(new) if prior[n]!=new[n])}


def command(args, cwd=None, timeout=120, raw=False, allow=False):
    # Never emit command output/stderr on errors: it might contain credentials.
    env=dict(os.environ, LC_ALL='C', GIT_TERMINAL_PROMPT='0', SYSTEMD_PAGER='cat', PAGER='cat', GH_PROMPT_DISABLED='1')
    cp=subprocess.run([str(a) for a in args], cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    if allow: return cp
    require(cp.returncode==0, f'{args[0]} {args[1]} failed (exit {cp.returncode})')
    return cp.stdout if raw else cp.stdout.decode().strip()


def guard_environment(cwd=None):
    blocked={'GIT_DIR','GIT_WORK_TREE','GIT_INDEX_FILE','GIT_COMMON_DIR','GIT_OBJECT_DIRECTORY','GIT_ALTERNATE_OBJECT_DIRECTORIES','GIT_CONFIG_PARAMETERS','GIT_CONFIG_COUNT','GIT_CONFIG','GIT_CONFIG_SYSTEM','GIT_CONFIG_GLOBAL','GIT_CONFIG_NOSYSTEM','GIT_NAMESPACE','GIT_REPLACE_REF_BASE','GIT_SSH','GIT_SSH_COMMAND','GIT_EXEC_PATH','GH_HOST','GH_REPO'}
    require(not any(k in blocked or k.startswith(('GIT_CONFIG_KEY_','GIT_CONFIG_VALUE_')) for k in os.environ), 'Unexpected Git/GH environment overrides')
    cp=command(['git','config','--get-regexp',r'^url\..*\.(insteadof|pushinsteadof)$'],cwd=cwd,allow=True)
    require(cp.returncode==1 and not cp.stdout, 'Git URL rewriting or configuration error')


def tree(repo, ref):
    out={}
    for row in command(['git','ls-tree','-rz',ref],repo,raw=True).split(b'\0'):
        if not row: continue
        meta,name=row.split(b'\t',1)
        mode,kind,oid=meta.decode().split()
        require(kind=='blob', 'Non-blob Git entry')
        out[name.decode()]=(command(['git','cat-file','blob',oid],repo,raw=True),0o755 if mode=='100755' else 0o644)
        require(mode in ('100644','100755'), 'Unexpected Git mode')
    return out


def stage_commit(repo, blobs, title, tag, *, name, email):
    command(['git','init','--initial-branch=main',repo])
    require(not command(['git','status','--porcelain'],repo), 'Dirty new repo')
    for key,value in [('user.name',name),('user.email',email),('credential.https://github.com.helper','')]:
        command(['git','config','--local',key,value],repo)
    command(['git','config','--local','--add','credential.https://github.com.helper','!gh auth git-credential'],repo)
    for n,(data,mode) in blobs.items():
        p=repo/n; p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes(data); p.chmod(mode)
    command(['git','add','-f','--',*sorted(blobs)],repo)
    for mode,flag in [(0o644,'-x'),(0o755,'+x')]:
        names=[n for n in sorted(blobs) if blobs[n][1]==mode]
        if names:command(['git','update-index','--chmod='+flag,'--',*names],repo)
    # Initial release includes historical text with pre-existing whitespace;
    # exact blob comparison is the authority (no formatting edits).
    require(tree(repo,command(['git','write-tree'],repo))==blobs,'Git index/ZIP mismatch')
    command(['git','commit','-m',title],repo)
    commit=command(['git','rev-parse','HEAD'],repo)
    command(['git','tag','-a',tag,'-m',title,commit],repo)
    tag_oid=command(['git','rev-parse',tag],repo)
    verify_stage(repo,blobs,commit,tag,tag_oid)
    return commit,tag_oid


def verify_stage(repo,blobs,commit,tag,tag_oid):
    g=lambda *a:command(['git',*a],repo)
    require(g('rev-parse','HEAD')==commit and g('rev-parse',tag)==tag_oid and g('cat-file','-t',tag_oid)=='tag' and g('rev-parse',tag+'^{}')==commit,'Stage refs drift')
    require(g('rev-list','--parents','-n','1',commit)==commit,'Initial commit must have no parent')
    require(not g('status','--porcelain','--untracked-files=all') and tree(repo,commit)==blobs,'Stage tree drift')


def stage_descendant(repo, url, prior, blobs, title, tag, parent, *, name, email):
    """Stage only verified ZIP delta, preserving unrelated parent tracked files."""
    command(['git','clone','--no-checkout',url,repo],timeout=300)
    g=lambda *a:command(['git',*a],repo)
    require(g('rev-parse','refs/remotes/origin/main')==parent,'Clone parent drift')
    g('checkout','-B','main',parent)
    require(not g('status','--porcelain','--untracked-files=all'),'Dirty parent checkout')
    original=tree(repo,parent)
    require(all(original.get(n)==v for n,v in prior.items()),'Parent Git/ZIP mismatch')
    extras={n:v for n,v in original.items() if n not in prior}
    require(not set(extras)&set(blobs),'Candidate collides with unrelated tracked path')
    expected={**extras,**blobs}
    require(not any(str(p) in expected for n in expected for p in PurePosixPath(n).parents if str(p)!='.'),'Git file/directory collision')
    for key,value in [('user.name',name),('user.email',email),('credential.https://github.com.helper','')]:
        g('config','--local',key,value)
    g('config','--local','--add','credential.https://github.com.helper','!gh auth git-credential')
    removed=sorted(set(prior)-set(blobs))
    changed=sorted(n for n in blobs if prior.get(n)!=blobs[n])
    require(removed or changed,'Empty release delta')
    if removed:g('rm','--',*removed)
    for n in changed:
        data,mode=blobs[n];p=repo/n
        require(p.resolve()==p,'Unsafe checkout path: '+n)
        p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data);p.chmod(mode)
    if changed:g('add','-f','--',*changed)
    for mode,flag in [(0o644,'-x'),(0o755,'+x')]:
        names=[n for n in changed if blobs[n][1]==mode]
        if names:g('update-index','--chmod='+flag,'--',*names)
    require(tree(repo,g('write-tree'))==expected,'Descendant Git index/ZIP mismatch')
    g('diff','--cached','--check')
    g('commit','-m',title);commit=g('rev-parse','HEAD')
    g('tag','-a',tag,'-m',title,commit);oid=g('rev-parse',tag)
    verify_descendant(repo,prior,blobs,parent,commit,tag,oid)
    return commit,oid


def verify_descendant(repo,prior,blobs,parent,commit,tag,tag_oid):
    g=lambda *a:command(['git',*a],repo)
    require(g('rev-parse','HEAD')==commit and g('rev-parse',tag)==tag_oid and g('cat-file','-t',tag_oid)=='tag' and g('rev-parse',tag+'^{}')==commit,'Stage refs drift')
    require(g('rev-list','--parents','-n','1',commit)==commit+' '+parent,'Wrong descendant parent')
    original=tree(repo,parent)
    require(all(original.get(n)==v for n,v in prior.items()),'Parent Git/ZIP mismatch')
    extras={n:v for n,v in original.items() if n not in prior}
    require(not set(extras)&set(blobs),'Candidate collides with unrelated tracked path')
    require(not g('status','--porcelain','--untracked-files=all') and tree(repo,commit)=={**extras,**blobs},'Descendant tree drift')
    return True


def verify_source(blobs, source):
    for n,(data,mode) in blobs.items():
        p=source/n
        require(p.resolve()==p and regular(p)==data and stat.S_IMODE(p.stat().st_mode)==mode,
                'Publisher source extraction differs: '+n)


def installed_runtime_proof(blobs, root=Path('/'), *, empty=False, source=None):
    # No secret content read. Attest immutable runtime and, for empty mode, the registry.
    owner=0 if root==Path('/') else root.stat().st_uid
    inv=strict_json(blobs['install_manifest.json'][0])
    # Use the independently verified source extraction to compute expected install destinations.
    source=SOURCE if source is None else source
    verify_source(blobs,source)
    expected=file_plan(source,inv)
    for n,(data,mode) in expected.items():
        p=root/n
        st=p.lstat()
        actual_mode=stat.S_IMODE(st.st_mode)
        mode_ok=actual_mode==mode if empty or n.startswith('etc/limaffeine/') or not n.startswith('opt/limaffeine/') else actual_mode in (mode, 0o755 if mode==0o700 else 0o644)
        require(p.resolve()==p and stat.S_ISREG(st.st_mode) and st.st_uid==owner and mode_ok,'Unsafe installed file: '+n)
        for parent in p.parents:
            if parent==root:break
            d=parent.lstat(); require(stat.S_ISDIR(d.st_mode) and d.st_uid==owner and not d.st_mode&0o022,'Unsafe installed parent: '+str(parent))
        if n in ('etc/limaffeine/account.env','etc/limaffeine/telegram.env') or (not empty and n=='var/lib/limaffeine/registry.json'):continue
        require(regular(p)==data,'Installed bytes mismatch: '+n)
    for name in ('shared','telegram','funding'):
        directory=root/'opt/limaffeine'/name
        files={p.relative_to(root).as_posix() for p in directory.iterdir()}
        require(files=={n for n in expected if n.startswith('opt/limaffeine/'+name+'/')},'Unexpected installed code inventory: '+name)
    return expected


def installed_empty_proof(blobs, root=Path('/'), run=command):
    installed_runtime_proof(blobs,root,empty=True)
    owner=0 if root==Path('/') else root.stat().st_uid
    instances=root/'var/lib/limaffeine/instances'
    st=instances.lstat()
    require(stat.S_ISDIR(st.st_mode) and st.st_uid==owner and not st.st_mode&0o022 and not list(instances.iterdir()),'Nonempty or unsafe instance directory')
    expected_units=set(UNITS.values())
    for args in [('list-unit-files',),('list-units','--all')]:
        rows=run(['systemctl',*args,'--no-legend','--plain','--no-pager',*PATTERNS])
        require({line.split()[0] for line in rows.splitlines() if line.split()}<=expected_units,'Unexpected product/legacy unit')
    for unit in sorted(expected_units):
        fields=dict(line.split('=',1) for line in run(['systemctl','show','--no-pager','-p','LoadState','-p','ActiveState','-p','UnitFileState','-p','FragmentPath','-p','NeedDaemonReload','-p','MainPID','-p','ControlPID',unit]).splitlines() if '=' in line)
        require(fields.get('LoadState')=='loaded' and fields.get('ActiveState')=='inactive' and fields.get('UnitFileState') in ('disabled','static') and fields.get('FragmentPath')==str(root/'etc/systemd/system'/unit) and fields.get('NeedDaemonReload')=='no' and (not unit.endswith('.service') or (fields.get('MainPID')=='0' and fields.get('ControlPID')=='0')),'Unit not inactive/verified: '+unit)
    # No registry or fleet evidence is invented.
    return {'mode':'initial-empty','instances':0,'units':sorted(expected_units),'boot_id':regular(root/'proc/sys/kernel/random/boot_id').decode().strip() if root!=Path('/') else (root/'proc/sys/kernel/random/boot_id').read_text().strip(),'R6':'NOT_APPLICABLE_NO_BOTS','funding':'NOT_APPLICABLE_NO_BOTS'}


def runtime_origin(pid, directory, script):
    proc=Path('/proc')/pid
    return (Path(os.readlink(proc/'cwd')).resolve()==directory
            and os.fsencode(str(directory/script)) in (proc/'cmdline').read_bytes().split(b'\0')[1:])


def registered_instance_inventory(base):
    """The persistent registration flock is not a bot or an unknown directory."""
    base=Path(base)
    st=base.lstat()
    require(base.resolve()==base and stat.S_ISDIR(st.st_mode) and st.st_uid==os.geteuid() and not st.st_mode&0o022,'Unsafe instance directory')
    entries=set(base.iterdir())
    lock=base/'.okxbot_registration.lock'
    if lock in entries:
        st=lock.lstat()
        require(stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid() and stat.S_IMODE(st.st_mode)==0o600 and st.st_nlink==1 and st.st_size==0,'Unsafe registration lock')
        entries.remove(lock)
    return entries


def current_fleet_proof(blobs, *, source=None, initial=False):
    """Read-only current-state proof, NOT a pre/post deployment receipt.

    Kept separate from authorization: do not use this alone to publish an
    subsequent release. It cannot establish pre-upgrade process identity.
    Initial LIVE publication has no previously published parent to deploy from.
    """
    import limaffeine_paths as paths
    import okx_live_upgrade as upgrade
    import okx_panic_cleanup as cleanup
    from okx_position_reader_watchdog import ipc_ok
    from okx_stats_ui import read_stats_record, validate_financial_snapshot, require_fresh_snapshot
    from okx_ui import installed_engine_version
    from okx_funding_view import TERMINAL_REPORT_DEADLINE_MS
    import time
    source=SOURCE if source is None else source
    installed_runtime_proof(blobs,source=source)
    require(TERMINAL_REPORT_DEADLINE_MS==90000,'Funding deadline drift')
    manifest=strict_json(blobs['engine_manifest.json'][0])
    registry_bytes=regular(paths.REGISTRY);registry=strict_json(registry_bytes)
    require(isinstance(registry,dict) and registry,'Nonempty fleet registry required')
    expected={}
    for entry in registry.values():
        require(isinstance(entry,dict),'Malformed registry entry')
        unit=entry['service']+'.service';root=Path(entry['path'])
        require(paths.GRID_UNIT_RE.fullmatch(unit) and root.parent==paths.INSTANCES and root.resolve()==root and unit==paths.grid_service(root.name)+'.service' and unit not in expected,'Invalid registry unit/root')
        expected[unit]=(root,entry)
    instance_roots={root for root,_ in expected.values()}
    require(registered_instance_inventory(paths.INSTANCES)==instance_roots,'Instance/registry inventory mismatch')
    fixed=set(UNITS.values())
    observers={paths.observer_unit(u.removesuffix('.service'),kind) for u in expected for kind in ('combined','burst','execution')}
    allowed=fixed|set(expected)|observers
    def inventory():
        names=set()
        for args in [('list-unit-files',),('list-units','--all')]:
            rows=command(['systemctl',*args,'--no-legend','--plain','--no-pager',*PATTERNS])
            names.update(line.split()[0] for line in rows.splitlines() if line.split())
        require(names<=allowed and fixed|set(expected)<=names,'Unknown/missing product unit')
        return names
    def props(unit):
        keys=('LoadState','ActiveState','SubState','NeedDaemonReload','FragmentPath','UnitFileState','DropInPaths')
        if unit.endswith('.service'):
            keys+=('Type','MainPID','ControlPID','InvocationID','ExecMainStartTimestampMonotonic','NRestarts','Result','WorkingDirectory','Restart')
        if initial and unit.endswith('.timer'):
            keys+=('InvocationID',)
        p=upgrade.systemd_properties(unit,*keys)
        require(p['LoadState']=='loaded' and p['NeedDaemonReload']=='no' and p['FragmentPath']==str(paths.SYSTEMD_DIR/unit),'Unverified systemd unit: '+unit)
        return p
    def snapshot():
        names=inventory();out={}
        for u in sorted(names):
            p=props(u)
            if not u.endswith('.service'):continue
            if p['ActiveState']=='active' and p['SubState']=='running' and p['Type']!='oneshot':
                require(int(p['MainPID'])>0 and p['NRestarts']=='0' and p['Result']=='success' and p['InvocationID'] and p['ControlPID']=='0' and int(p['ExecMainStartTimestampMonotonic'])>0,'Unhealthy service: '+u)
                out[u]={k:p[k] for k in ('MainPID','InvocationID','ExecMainStartTimestampMonotonic','Restart','UnitFileState')}
            elif u in expected or u in observers:
                require(p['ActiveState']=='inactive' and p['MainPID']=='0' and p['ControlPID']=='0','Transitional/failed trading service: '+u)
        return out
    names=inventory();fleet=snapshot();require(paths.READER_UNIT in fleet and paths.TELEGRAM_UNIT in fleet,'Reader/Telegram not running')
    require(props(paths.FUNDING_TIMER)['ActiveState']=='active','Funding timer inactive')
    require(props(paths.FUNDING_UNIT)['Result']=='success','Funding service failure')
    def initial_background():
        if not initial:return {}
        require(paths.READER_WATCHDOG_UNIT in fleet,'Reader Watchdog not running')
        result={}
        for u in (paths.FUNDING_TIMER,'limaffeine-vps-resource-collector.timer'):
            p=props(u)
            require(p['ActiveState']=='active' and p['UnitFileState']=='enabled' and p['InvocationID'],'Inactive/disabled collector timer: '+u)
            # SubState may legitimately change at each scheduled tick.
            result[u]={k:p[k] for k in ('ActiveState','UnitFileState','InvocationID','FragmentPath','DropInPaths')}
        require(props('limaffeine-vps-resource-collector.service')['Result']=='success','Resource collector failure')
        return result
    background=initial_background()
    require(ipc_ok(),'Reader IPC failure')
    for unit,directory,script in ((paths.READER_UNIT,paths.SHARED_CODE,'okx_position_reader_service.py'),(paths.TELEGRAM_UNIT,paths.TELEGRAM_CODE,'okx_telegram_monitor.py')):
        pid=fleet[unit]['MainPID']
        require(props(unit)['WorkingDirectory']==str(directory) and runtime_origin(pid,directory,script),'Runtime process origin mismatch: '+unit)
    upgrade.STAGE=source
    upgrade.verify_quota_boot_barriers()
    cleanup.SOURCE=paths.SHARED_CODE
    active={};terminal=[];engines={}
    for unit,(root,entry) in sorted(expected.items()):
        p=props(unit);require(p['WorkingDirectory']==str(root),'WorkingDirectory drift: '+unit)
        require(root.is_dir() and (root/'state').resolve()==root/'state' and (root/'state').is_dir(),'Unsafe instance state: '+unit)
        cfg=strict_json(regular(root/'config.json'));state=strict_json(regular(root/'state/bot_state.json'))
        if unit not in fleet:
            require(upgrade.terminal_disabled(root,entry,p),'Nonterminal stopped instance: '+unit)
            phase=entry.get('terminal_phase') if entry.get('retired') is True else None
            if phase not in ('PANIC_DONE','RETIRED'):phase=state.get('terminal_mode')
            if phase not in ('PANIC_DONE','RETIRED'):phase=strict_json(regular(root/'state/control_ack.json')).get('phase')
            require(phase in ('PANIC_DONE','RETIRED') and cleanup.confirmed_terminal(root)==phase,'Terminal phase unavailable/unattested')
            for observer in cleanup.owned_observers(root,unit.removesuffix('.service'),paths.SYSTEMD_DIR,phase):
                op=props(observer);guard=paths.SYSTEMD_DIR/(observer+'.d')/cleanup.GUARD_NAME
                require(regular(guard).decode()==cleanup.guard_text(phase) and op['ActiveState']=='inactive' and op['UnitFileState']=='disabled' and op['MainPID']=='0' and op['ControlPID']=='0' and str(guard) in op['DropInPaths'].split(),'Terminal observer not guarded')
                events=Path('/sys/fs/cgroup/system.slice')/observer/'cgroup.events'
                require(not events.exists() or 'populated 1' not in events.read_text().splitlines(),'Terminal observer cgroup populated')
            terminal.append(unit);continue
        v=cfg['version'];require(v in manifest['engines'] and state['version']==v,'Engine metadata drift: '+unit)
        if initial:require(v==manifest['current_version'],'Initial LIVE requires current engine: '+unit)
        require(installed_engine_version(root,p,source/'engine_manifest.json')=='v'+v,'Engine source/runtime drift: '+unit)
        require(cfg['partial_buy_timeout_sec']==5 and str(cfg['partial_buy_distance_steps'])=='3' and cfg['partial_buy_policy_revision']==2,'Partial policy drift: '+unit)
        require(cleanup.owned_observers(root,unit.removesuffix('.service'),paths.SYSTEMD_DIR,'PANIC_DONE')==[paths.observer_unit(unit.removesuffix('.service'),'combined')] and paths.observer_unit(unit.removesuffix('.service'),'combined') in fleet,'Observer missing: '+unit)
        h=strict_json(regular(root/'state/runtime_stats.json'));now=time.time()
        require(0<=now-float(h['last'])<=30,'Stale heartbeat: '+unit)
        stats=read_stats_record(root);_,_,generated=validate_financial_snapshot(root,cfg['instrument'],stats,now=now)
        require_fresh_snapshot(generated,now)
        require(now-float(generated)<=time.monotonic()-int(p['ExecMainStartTimestampMonotonic'])/1e6,'Pre-start financial snapshot: '+unit)
        active[unit]=(root,cfg)
        engines[unit]={'version':v,'instrument':cfg['instrument']}
    require(active,'No active trading proofs')
    funding_readonly_proof(paths.FUNDING_DB,active)
    require(snapshot()==fleet and inventory()==names and regular(paths.REGISTRY)==registry_bytes and registered_instance_inventory(paths.INSTANCES)==instance_roots,'Fleet/registry drift during proof')
    result={'mode':'active-fleet-current-state-only','boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),'registry_sha256':sha(registry_bytes),'fleet':fleet,'R6':len(active),'funding':len(active),'terminal':terminal,'units':sorted(names),'active_engines':engines}
    if initial:
        require(initial_background()==background,'Collector timer drift during proof')
        result.update(mode='initial-live',collector_timers=background)
    return result


def initial_live_proof(blobs):
    # The first publication has no published parent; all active engines must
    # attest to the candidate, and the same proof must survive Stage/Resume.
    return current_fleet_proof(blobs,initial=True)


def funding_readonly_proof(dbpath, active):
    import sqlite3
    from contextlib import closing
    from okx_funding_ledger import creation_ms, terminal_env_token
    require(active,'No active Funding proofs')
    p=Path(dbpath);st=p.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid() and not st.st_mode&0o022 and p.resolve()==p,'Unsafe Funding ledger')
    # WAL readers may require an existing shared-memory sidecar; never create
    # one from a publisher. Refuse a missing sidecar rather than alter state.
    wal=Path(str(p)+'-wal'); shm=Path(str(p)+'-shm')
    if os.path.lexists(wal):
        require(shm.is_file() and not shm.is_symlink(),'Funding WAL shared memory unavailable')
        for sidecar in (wal,shm):
            st=sidecar.lstat();require(stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid() and not st.st_mode&0o022,'Unsafe Funding sidecar')
    with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True,timeout=5)) as db:
        db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
        require(db.execute('PRAGMA quick_check').fetchall()==[('ok',)],'Funding ledger integrity')
        for unit,(root,cfg) in active.items():
            inst=cfg['instrument'];created=creation_ms(cfg['created_at'])
            proof=db.execute('SELECT env_token,synced_ms,covered_until_ms,amount,last_bill_ms FROM terminal_live_proof WHERE bot_id=? AND inst_id=? AND created_ms=?',(root.name,inst,created)).fetchone()
            snap=db.execute('SELECT amount,last_bill_ms,synced_ms,complete FROM snapshot WHERE inst_id=? AND created_ms=?',(inst,created)).fetchone()
            require(proof and snap and proof[0]==terminal_env_token(root) and snap[3]==1 and proof[3]==snap[0] and proof[4]==snap[1] and proof[1]==snap[2] and proof[2]<=proof[1],'Funding proof mismatch: '+unit)
    return len(active)



# Shared maintenance and engine rollouts have separate deployment contracts.
# A current snapshot alone is never sufficient.
def maintenance_parent(m, parent_archive, blobs):
    verify_source(blobs,SOURCE)
    delta=parent_delta(m,parent_archive,blobs)
    _,engine,prior=package(parent_archive,m['parent']['asset_sha256'])
    require(m['engine']==engine,'ACTIVE_ENGINE_ROLLOUT_PROOF_NOT_IMPLEMENTED')
    # Do not authorize maintenance that requires restarting a component or
    # modifying deployment units, dependencies, or launchers. Compare the
    # actual install destinations, not just a list of source filenames.
    with tempfile.TemporaryDirectory(prefix='limaffeine-parent-proof-') as tmp:
        source=Path(tmp)
        for n,(data,mode) in prior.items():
            p=source/n;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data);p.chmod(mode)
        before=file_plan(source,strict_json(prior['install_manifest.json'][0]))
        after=file_plan(SOURCE,strict_json(blobs['install_manifest.json'][0]))
    changed={n for n in set(before)|set(after) if before.get(n)!=after.get(n)}
    require(all(n.startswith('opt/limaffeine/shared/') for n in changed),
            'Component/system configuration change requires separate deployment proof')
    for name in ('requirements.txt','okx_position_reader_service.py','okx_position_reader_watchdog.py','okx_position_reader_ipc.py'):
        require(prior.get(name)==blobs.get(name),'Reader/dependency change requires separate deployment proof: '+name)
    return prior,delta


def engine_release(m):
    return m['release']==m['engine']


def reader_dependencies(blobs):
    # Conservative closure of local static imports, including function-local
    # imports. A Reader change needs its own restart contract, not this one.
    pending=['okx_position_reader_service.py','okx_position_reader_watchdog.py']
    seen=set()
    while pending:
        name=pending.pop()
        if name in seen:continue
        seen.add(name)
        for node in ast.walk(ast.parse(blobs[name][0],filename=name)):
            names=([a.name for a in node.names] if isinstance(node,ast.Import) else
                   [node.module] if isinstance(node,ast.ImportFrom) and node.module else [])
            for module in names:
                dep=module.split('.')[0]+'.py'
                if dep in blobs and dep not in seen:pending.append(dep)
    return seen


def engine_parent(m,parent_archive,blobs):
    verify_source(blobs,SOURCE)
    delta=parent_delta(m,parent_archive,blobs)
    _,old_engine,prior=package(parent_archive,m['parent']['asset_sha256'])
    require(engine_release(m) and version_tuple(m['engine'])>version_tuple(old_engine),'New engine required')
    with tempfile.TemporaryDirectory(prefix='limaffeine-parent-proof-') as tmp:
        source=Path(tmp)
        for n,(data,mode) in prior.items():
            p=source/n;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data);p.chmod(mode)
        before=file_plan(source,strict_json(prior['install_manifest.json'][0]))
        after=file_plan(SOURCE,strict_json(blobs['install_manifest.json'][0]))
    changed={n for n in set(before)|set(after) if before.get(n)!=after.get(n)}
    require(all(n.startswith(('opt/limaffeine/shared/','opt/limaffeine/telegram/')) for n in changed),
            'Engine rollout requires separate component/system deployment proof')
    for name in reader_dependencies(prior)|reader_dependencies(blobs)|{'requirements.txt'}:
        require(prior.get(name)==blobs.get(name),'Reader/dependency change requires separate deployment proof: '+name)
    manifest=strict_json(blobs['engine_manifest.json'][0])
    require(manifest['engines'][m['engine']].get('telegram_shared_reload_required') is True,
            'Engine rollout requires native Telegram shared reload gate')
    return prior,delta


def deployment_parent(m,parent_archive,blobs):
    return (engine_parent if engine_release(m) else maintenance_parent)(m,parent_archive,blobs)


def private_directory(path, prefix, parent=None):
    parent=STAGE_ROOT if parent is None else parent
    require(path.is_absolute() and path.parent==parent and path.name.startswith(prefix) and path.resolve()==path,'Unsafe receipt/stage path')
    st=path.lstat()
    require(stat.S_ISDIR(st.st_mode) and st.st_uid==os.geteuid() and stat.S_IMODE(st.st_mode)==0o700,'Unsafe receipt/stage ownership/mode')
    return path


def private_read(path, *, native=False):
    st=path.lstat()
    # Native updater records may be 0644 inside a root-only 0700 backup.
    # The external deployment/stage receipts must themselves be 0600.
    mask=0o022 if native else 0o077
    require(path.resolve()==path and stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid() and not st.st_mode&mask and st.st_nlink==1,'Unsafe private receipt: '+str(path))
    return regular(path)


def receipt_write(path, record):
    data=(json.dumps(record,sort_keys=True,indent=2)+'\n').encode()
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as f:
        f.write(data);f.flush();os.fsync(f.fileno())
    fd=os.open(path.parent,os.O_DIRECTORY|os.O_RDONLY)
    try:os.fsync(fd)
    finally:os.close(fd)
    return sha(data)


def capture_before(raw,m,blobs,parent_archive):
    require(m['mode']=='active-fleet','Active deployment manifest required')
    verify_source(blobs,SOURCE)
    prior,_=deployment_parent(m,parent_archive,blobs)
    with tempfile.TemporaryDirectory(prefix='limaffeine-parent-proof-') as tmp:
        source=Path(tmp)
        for n,(data,mode) in prior.items():
            p=source/n;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data);p.chmod(mode)
        proof=current_fleet_proof(prior,source=source)
    # The capture completes BEFORE the native shared install attempt.
    record={'schema':1,'mode':('active-engine-before' if engine_release(m) else 'active-maintenance-before'),'manifest_sha256':sha(raw),
            'candidate_sha256':m['candidate_sha256'],'parent':m['parent'],
            'captured_us':time.monotonic_ns()//1000,'proof':proof}
    work=Path(tempfile.mkdtemp(prefix='limaffeine-deploy-',dir=STAGE_ROOT))
    digest=receipt_write(work/'before.json',record)
    print('DEPLOYMENT_RECEIPT='+str(work/'before.json'),flush=True)
    print('DEPLOYMENT_SHA256='+digest,flush=True)
    print('BEFORE_DEPLOYMENT_CAPTURE_PASS GITHUB_WRITES=NO LIVE_WRITES=NO',flush=True)
    return record


def read_before(path,digest,raw,m):
    require(path is not None and path.name=='before.json' and digest_field(digest),'Pinned before-deployment receipt required')
    private_directory(path.parent,'limaffeine-deploy-')
    data=private_read(path)
    require(sha(data)==digest,'Deployment receipt pin mismatch')
    r=strict_json(data)
    require(set(r)=={'schema','mode','manifest_sha256','candidate_sha256','parent','captured_us','proof'} and r['schema']==1 and r['mode']==('active-engine-before' if engine_release(m) else 'active-maintenance-before') and r['manifest_sha256']==sha(raw) and r['candidate_sha256']==m['candidate_sha256'] and r['parent']==m['parent'],'Deployment receipt identity mismatch')
    require(type(r['captured_us']) is int and 0<r['captured_us']<=time.monotonic_ns()//1000,'Invalid capture timestamp')
    return r


def native_activation(blobs,before,backups=None):
    import limaffeine_paths as paths
    import okx_live_upgrade as upgrade
    backups=paths.UPGRADE_BACKUPS if backups is None else backups
    boot=upgrade.boot_id();require(boot==before['proof']['boot_id'],'Deployment rebooted; capture invalid')
    require(backups.resolve()==backups and backups.is_dir() and backups.stat().st_uid==os.geteuid() and not backups.stat().st_mode&0o077,'Unsafe upgrade backup root')
    attempts=[]
    for d in backups.glob('*-shared'):
        require(d.resolve()==d and d.is_dir() and d.stat().st_uid==os.geteuid() and not d.stat().st_mode&0o077,'Unsafe shared backup directory')
        a=d/'attempt.json'
        if not os.path.lexists(a):continue
        attempt=strict_json(private_read(a,native=True))
        if attempt['boot_id']!=boot:continue
        stamp=attempt['monotonic_us']
        require(type(stamp) is int and 0<stamp<=time.monotonic_ns()//1000,'Invalid native attempt timestamp')
        attempts.append((stamp,d))
    require(attempts,'No native shared deployment attempt')
    stamp,d=max(attempts,key=lambda row:row[0]);require(sum(s==stamp for s,_ in attempts)==1,'Ambiguous native shared attempt')
    require(stamp>before['captured_us'],'Shared deployment not after capture')
    require(private_read(d/'complete',native=True)==b'Shared runtime updated, no trading services changed\n','Native shared transaction incomplete')
    activation_raw=private_read(d/'activation.json',native=True);activation=strict_json(activation_raw)
    require(set(activation)=={'manifest_sha256','boot_id','monotonic_us'} and activation['boot_id']==boot and activation['manifest_sha256']==sha(blobs['engine_manifest.json'][0]) and type(activation['monotonic_us']) is int and stamp<=activation['monotonic_us']<=time.monotonic_ns()//1000,'Native activation mismatch')
    return {'backup':d.name,'attempt_us':stamp,'activation':activation,'activation_sha256':sha(activation_raw)}


def maintenance_proof(blobs,before):
    activation=native_activation(blobs,before)
    current=current_fleet_proof(blobs)
    require(current==before['proof'],'Protected fleet/registry/terminal identities changed since capture')
    require(native_activation(blobs,before)==activation,'Native deployment changed during audit')
    return {'mode':'active-maintenance-no-restart','current':current,'activation':activation}


def native_rollout_records(before,blobs,backups=None):
    import limaffeine_paths as paths
    backups=paths.UPGRADE_BACKUPS if backups is None else backups
    require(backups.resolve()==backups and backups.is_dir() and backups.stat().st_uid==os.geteuid() and not backups.stat().st_mode&0o077,'Unsafe rollout backup root')
    rows=[]
    for d in backups.glob('*-rollout-*'):
        require(d.resolve()==d and d.is_dir() and d.stat().st_uid==os.geteuid() and not d.stat().st_mode&0o077,'Unsafe rollout directory')
        raw=private_read(d/'attempt.json');a=strict_json(raw)
        require(set(a)=={'schema','kind','unit','boot_id','candidate_sha256','manifest_sha256','old_engine','new_engine','instrument','before','started_us'} and a['schema']==1,'Invalid native rollout attempt')
        if a['boot_id']!=before['proof']['boot_id']:continue
        stamp=a['started_us']
        require(type(stamp) is int and 0<stamp<=time.monotonic_ns()//1000,'Invalid rollout timestamp')
        if stamp<=before['captured_us']:continue
        require(d.name.endswith('-rollout-'+a['unit']) and a['candidate_sha256']==before['candidate_sha256'] and a['manifest_sha256']==sha(blobs['engine_manifest.json'][0]),'Native rollout candidate/unit mismatch')
        c_raw=private_read(d/'complete.json');c=strict_json(c_raw)
        require(set(c)=={'schema','attempt_sha256','after','completed_us','audit'} and c['schema']==1 and c['attempt_sha256']==sha(raw),'Native rollout completion mismatch')
        require(type(c['completed_us']) is int and stamp<c['completed_us']<=time.monotonic_ns()//1000,'Invalid rollout completion timestamp')
        rows.append({'directory':d.name,'attempt':a,'complete':c,'complete_sha256':sha(c_raw)})
    return sorted(rows,key=lambda r:r['attempt']['started_us'])


def verify_engine_transitions(before,current,activation,rows,target):
    import limaffeine_paths as paths
    old=before['proof']
    require(set(old)==set(current) and all(old[k]==current[k] for k in old if k not in ('fleet','active_engines')),'Fleet inventory/registry/boot changed during engine rollout')
    old_eng=old['active_engines'];new_eng=current['active_engines']
    require(old_eng and set(old_eng)==set(new_eng) and all(paths.GRID_UNIT_RE.fullmatch(u) for u in old_eng),'Active engine inventory changed')
    require(all(new_eng[u]=={'version':target,'instrument':old_eng[u]['instrument']} and version_tuple(old_eng[u]['version'])<version_tuple(target) for u in old_eng),'Incomplete or unexpected engine rollout')
    wanted=set(old_eng)|{paths.TELEGRAM_UNIT}
    require(set(old['fleet'])==set(current['fleet']) and wanted<=set(old['fleet']),'Protected service inventory changed')
    require(all(old['fleet'][u]==current['fleet'][u] for u in old['fleet'] if u not in wanted),'Non-rollout protected service changed')
    require(len(rows)==len(wanted) and {r['attempt']['unit'] for r in rows}==wanted,'Missing, duplicate or unexpected native rollout receipt')
    require(rows[0]['attempt']['unit']==paths.TELEGRAM_UNIT,'Telegram reload must precede bot rollout')
    prev=activation['activation']['monotonic_us'];btc_seen=False
    for row in rows:
        a=row['attempt'];c=row['complete'];u=a['unit']
        require(a['started_us']>prev,'Overlapping or out-of-order rollout attempts')
        prev=c['completed_us'];b=old['fleet'][u];end=current['fleet'][u]
        require(a['before']==b and c['after']==end,'Native rollout service identity mismatch: '+u)
        require(b['MainPID']!=end['MainPID'] and b['InvocationID']!=end['InvocationID'] and a['started_us']<int(end['ExecMainStartTimestampMonotonic'])<=prev and all(b[k]==end[k] for k in ('Restart','UnitFileState')),'Rollout transition invalid: '+u)
        require(a['new_engine']==target,'Rollout target mismatch: '+u)
        if u==paths.TELEGRAM_UNIT:
            require(a['kind']=='telegram' and a['old_engine'] is None and a['instrument'] is None and c['audit'] is None,'Invalid Telegram rollout receipt')
        else:
            meta=old_eng[u]
            require(a['kind']=='engine' and a['old_engine']==meta['version'] and a['instrument']==meta['instrument'] and c['audit'] in ('STRICT','ISOLATED'),'Engine audit/identity mismatch: '+u)
            btc=meta['instrument'].startswith('BTC-')
            require(not btc_seen or btc,'BTC must be last in rollout')
            btc_seen|=btc
    return {'mode':'active-engine-sequential','current':current,'activation':activation,'transitions':rows}


def engine_rollout_proof(blobs,before):
    import okx_live_upgrade as upgrade
    activation=native_activation(blobs,before)
    rows=native_rollout_records(before,blobs)
    current=current_fleet_proof(blobs)
    target=strict_json(blobs['engine_manifest.json'][0])['current_version']
    result=verify_engine_transitions(before,current,activation,rows,target)
    upgrade.verify_telegram_after_shared()
    require(native_activation(blobs,before)==activation and native_rollout_records(before,blobs)==rows and current_fleet_proof(blobs)==current,'Deployment changed during rollout audit')
    return result


class Remote:
    def __init__(self,m):
        self.m=m;self.repo=m['repository'];self.url='https://github.com/'+self.repo+'.git';self.tag='v'+m['release'];self.asset='limaffeine_v'+m['release']+'_final.zip'
    def gh(self,*args,**kw):return command(['gh',*args],**kw)
    def api(self,path,*args):return strict_json(self.gh('api','--hostname','github.com',path,*args))
    def identity(self):
        user=self.api('user');r=self.api('repos/'+self.repo)
        require(user['login']==self.repo.split('/')[0] and r['id']==self.m['repository_id'] and r['full_name']==self.repo and not r['archived'] and not r['fork'] and not r['private'] and r['default_branch']=='main','GitHub repository/identity mismatch')
        return user
    def refs(self):
        rows=command(['git','ls-remote',self.url]);return {ref:oid for oid,ref in (line.split() for line in rows.splitlines())}
    def releases(self):
        # Authenticated list includes drafts. gh joins REST array pages with
        # --paginate (including gh 2.46); no --slurp or extra jq dependency.
        releases=strict_json(self.gh('api','--hostname','github.com','--paginate','repos/'+self.repo+'/releases?per_page=100'))
        require(isinstance(releases,list) and all(
            isinstance(r,dict) and type(r.get('id')) is int and r['id']>0
            and isinstance(r.get('tag_name'),str) and bool(r['tag_name'])
            and type(r.get('draft')) is bool and type(r.get('prerelease')) is bool
            for r in releases),'Invalid release inventory')
        require(len({r['id'] for r in releases})==len(releases),'Duplicate release IDs in inventory')
        return releases
    def initial(self):
        self.identity();require(not self.refs() and not self.releases(),'Repository not empty')
    def stable_refs(self):
        refs=self.refs();refs.pop('HEAD',None);return refs
    def parent_preflight(self):
        self.identity();p=self.m['parent'];refs=self.stable_refs();tag='refs/tags/v'+p['release']
        require(refs.get('refs/heads/main')==p['commit'] and refs.get(tag+'^{}',refs.get(tag))==p['commit'],'Remote parent drift')
        require('refs/tags/'+self.tag not in refs and 'refs/tags/'+self.tag+'^{}' not in refs,'New tag already exists')
        releases=self.releases();matches=[r for r in releases if r['tag_name']=='v'+p['release']]
        require(len(matches)==1 and not matches[0]['draft'] and not matches[0]['prerelease'],'Parent release absent/unpublished')
        require(not any(r['tag_name']==self.tag for r in releases),'New release already exists')
        require(self.api('repos/'+self.repo+'/releases/latest')['id']==matches[0]['id'],'Parent not latest release')
        return refs, matches[0]
    def download_parent(self,work,blobs):
        refs,release=self.parent_preflight();p=self.m['parent'];asset='limaffeine_v'+p['release']+'_final.zip'
        require(len(release['assets'])==1 and release['assets'][0]['name']==asset,'Parent asset inventory')
        directory=work/'parent';directory.mkdir()
        self.gh('release','download','v'+p['release'],'--repo',self.repo,'--pattern',asset,'--dir',str(directory),timeout=300)
        path=directory/asset
        delta=parent_delta(self.m,path,blobs)
        require(self.parent_preflight()[0]==refs,'Remote refs changed during parent download')
        return refs,delta,path
    def exact_refs(self,r):
        expected={**r.get('prior_refs',{}),'refs/heads/main':r['commit'],'refs/tags/'+self.tag:r['tag_oid'],'refs/tags/'+self.tag+'^{}':r['commit']}
        return self.stable_refs()==expected
    def check_release_inventory(self,r):
        releases=self.releases()
        if self.m.get('parent'):
            historical=[x for x in releases if x['tag_name']!=self.tag]
            require(sorted((x['tag_name'],x['id']) for x in historical)==[tuple(x) for x in r['prior_releases']],'Historical release inventory drift')
            releases=[x for x in releases if x['tag_name']==self.tag]
        require(len(releases)<=1 and all(x['tag_name']==self.tag for x in releases),'Unexpected release inventory')
        return releases
    def publish(self,work,r,notes, *, recheck=lambda:None):
        self.identity(); refs=self.stable_refs()
        if refs==r.get('prior_refs',{}):
            if self.m.get('parent'):
                require(self.parent_preflight()[0]==refs,'Remote parent refs changed')
                require(sorted((x['tag_name'],x['id']) for x in self.releases())==[tuple(x) for x in r['prior_releases']],'Historical release inventory drift')
            else:self.initial()
            # Explicit URL, no force or origin mutation.
            guard_environment(work/'repo')
            recheck()
            command(['git','push','--atomic',self.url,'HEAD:refs/heads/main','refs/tags/'+self.tag+':refs/tags/'+self.tag],work/'repo',timeout=300)
        require(self.exact_refs(r),'Unexpected remote refs; inspect, never force')
        print('GITHUB_ATOMIC_MAIN_TAG=PASS',flush=True)
        releases=self.check_release_inventory(r)
        if not releases:
            recheck()
            # Explicit draft via API. If interrupted, resume discovers it by tag.
            release=self.api('repos/'+self.repo+'/releases','--method','POST','-f','tag_name='+self.tag,'-f','target_commitish='+r['commit'],'-f','name='+self.m['title'],'-f','body='+notes,'-F','draft=true','-F','prerelease=false')
        else:release=releases[0]
        rid=release['id'];require(type(rid) is int and rid>0,'Invalid release ID')
        endpoint='repos/'+self.repo+'/releases/'+str(rid)
        def check(d):
            require(d['id']==rid and d['tag_name']==self.tag and d['name']==self.m['title'] and d['body'].replace('\r\n','\n').strip()==notes.replace('\r\n','\n').strip() and not d['prerelease'],'Release identity mismatch')
            require(len(d['assets'])<=1 and all(a['name']==self.asset for a in d['assets']),'Unexpected release assets')
        release=self.api(endpoint);check(release)
        if not release['assets']:
            require(release['draft'],'Published release missing asset; refuse mutation')
            recheck()
            self.gh('release','upload',self.tag,str(work/self.asset),'--repo',self.repo,timeout=300)
        with tempfile.TemporaryDirectory(prefix='remote-verify-',dir=work) as tmp:
            self.gh('release','download',self.tag,'--repo',self.repo,'--pattern',self.asset,'--dir',tmp,timeout=300)
            require(sha(regular(Path(tmp)/self.asset))==r['asset_sha256'],'Remote asset SHA mismatch')
        release=self.api(endpoint);check(release);require(len(release['assets'])==1,'Asset not present')
        if release['draft']:
            self.identity();require(self.exact_refs(r),'Remote refs drift before release activation');self.check_release_inventory(r)
            recheck()
            self.gh('release','edit',self.tag,'--repo',self.repo,'--draft=false','--latest')
        final=self.api(endpoint);check(final);self.check_release_inventory(r)
        require(not final['draft'] and len(final['assets'])==1 and self.api('repos/'+self.repo+'/releases/latest')['id']==rid and self.exact_refs(r),'Final remote verification failure')
        with tempfile.TemporaryDirectory(prefix='remote-final-',dir=work) as tmp:
            self.gh('release','download',self.tag,'--repo',self.repo,'--pattern',self.asset,'--dir',tmp,timeout=300)
            require(sha(regular(Path(tmp)/self.asset))==r['asset_sha256'],'Final remote asset SHA mismatch; do not republish')
        print('REMOTE_PUBLICATION_VERIFIED=PASS',flush=True)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    g=p.add_mutually_exclusive_group(required=True);g.add_argument('--stage',action='store_true');g.add_argument('--resume',type=Path);g.add_argument('--audit-active',action='store_true');g.add_argument('--capture-before',action='store_true')
    p.add_argument('--manifest',required=True,type=Path);p.add_argument('--candidate',required=True,type=Path);p.add_argument('--receipt-sha256')
    p.add_argument('--parent-candidate',type=Path);p.add_argument('--deployment-receipt',type=Path);p.add_argument('--deployment-sha256')
    a=p.parse_args(argv)
    require(os.geteuid()==0,'Run on verified VPS as root')
    os.umask(0o077);guard_environment()
    raw=regular(a.manifest);m,blobs,notes=plan(raw,a.candidate)
    if a.audit_active:
        require(m['mode'] in ('initial-live','active-fleet') and not any((a.receipt_sha256,a.parent_candidate,a.deployment_receipt,a.deployment_sha256)),'Active audit requires initial-live or active-fleet manifest, no receipt')
        result=(initial_live_proof if m['mode']=='initial-live' else current_fleet_proof)(blobs)
        print(json.dumps(result,sort_keys=True,indent=2),flush=True)
        print('CURRENT_FLEET_AUDIT_PASS PUBLICATION_AUTHORIZED=NO',flush=True);return
    if a.capture_before:
        require(a.parent_candidate is not None and not any((a.receipt_sha256,a.deployment_receipt,a.deployment_sha256)),'Capture requires parent ZIP only')
        capture_before(raw,m,blobs,a.parent_candidate);return
    require(a.parent_candidate is None,'Parent ZIP argument is for capture only')
    active=m['mode']=='active-fleet'
    if active:
        require(a.deployment_receipt is not None and digest_field(a.deployment_sha256),'Pinned before-deployment receipt required')
        before=read_before(a.deployment_receipt,a.deployment_sha256,raw,m)
        check=lambda:(engine_rollout_proof if engine_release(m) else maintenance_proof)(blobs,before)
    else:
        require(not any((a.deployment_receipt,a.deployment_sha256)),'Initial publication does not use a deployment receipt')
        check=lambda:(initial_live_proof if m['mode']=='initial-live' else installed_empty_proof)(blobs)
    proof=check()
    def recheck():
        require(check()==proof,'Local proof changed')
    remote=Remote(m)
    print(('LOCAL_ENGINE_ROLLOUT_PROOF=PASS' if engine_release(m) else 'LOCAL_MAINTENANCE_PROOF=PASS') if active else ('LOCAL_INITIAL_LIVE_PROOF=PASS' if m['mode']=='initial-live' else 'LOCAL_EMPTY_FLEET_PROOF=PASS R6=NOT_APPLICABLE FUNDING=NOT_APPLICABLE'),flush=True)
    if a.stage:
        require(a.receipt_sha256 is None,'Receipt pin is only for resume')
        user=remote.identity()
        work=Path(tempfile.mkdtemp(prefix='limaffeine-publish-',dir=STAGE_ROOT))
        print('PUBLICATION_STAGE='+str(work),flush=True)
        asset=work/remote.asset;asset.write_bytes(regular(a.candidate))
        require(sha(regular(asset))==m['candidate_sha256'],'Candidate changed during staging')
        r={'manifest_sha256':sha(raw),'asset_sha256':m['candidate_sha256'],'proof':proof,'deployment_sha256':a.deployment_sha256}
        identity={'name':user['login'],'email':f"{user['id']}+{user['login']}@users.noreply.github.com"}
        if active:
            refs,delta,parent_path=remote.download_parent(work,blobs)
            prior,verified_delta=deployment_parent(m,parent_path,blobs)
            require(delta==verified_delta,'Parent delta drift')
            prior_releases=sorted((x['tag_name'],x['id']) for x in remote.releases())
            commit,tag_oid=stage_descendant(work/'repo',remote.url,prior,blobs,m['title'],remote.tag,m['parent']['commit'],**identity)
            require(remote.parent_preflight()[0]==refs and sorted((x['tag_name'],x['id']) for x in remote.releases())==prior_releases,'Parent refs/release inventory changed during staging')
            r.update(prior_refs=refs,prior_releases=prior_releases,delta=delta)
        else:
            remote.initial();commit,tag_oid=stage_commit(work/'repo',blobs,m['title'],remote.tag,**identity);remote.initial()
        recheck();r.update(commit=commit,tag_oid=tag_oid)
        print('RECEIPT_SHA256='+receipt_write(work/'publication.json',r),flush=True)
        print('STAGE_PASS GITHUB_WRITES=NO',flush=True);return
    work=private_directory(a.resume,'limaffeine-publish-')
    data=private_read(work/'publication.json');require(digest_field(a.receipt_sha256) and sha(data)==a.receipt_sha256,'Stage receipt pin mismatch')
    r=strict_json(data);require(r['manifest_sha256']==sha(raw) and r['asset_sha256']==m['candidate_sha256'] and r['proof']==proof and r['deployment_sha256']==a.deployment_sha256,'Stage manifest/proof drift')
    require(sha(regular(work/remote.asset))==r['asset_sha256'],'Stage asset drift')
    if active:
        parent=work/'parent'/('limaffeine_v'+m['parent']['release']+'_final.zip')
        prior,delta=deployment_parent(m,parent,blobs)
        require(delta==r['delta'],'Stage parent delta drift')
        verify_descendant(work/'repo',prior,blobs,m['parent']['commit'],r['commit'],remote.tag,r['tag_oid'])
    else:verify_stage(work/'repo',blobs,r['commit'],remote.tag,r['tag_oid'])
    recheck();remote.publish(work,r,notes,recheck=recheck)
    try:recheck()
    except Exception:
        print('REMOTE_PUBLICATION_ALREADY_VERIFIED=YES LOCAL_POSTFLIGHT=BLOCKED; DO NOT REPUBLISH',flush=True);raise
    print(('ENGINE_RELEASE_PASS' if engine_release(m) else 'MAINTENANCE_RELEASE_PASS') if active else 'INITIAL_RELEASE_PASS',flush=True)

if __name__=='__main__':
    try:main()
    except Exception as exc:
        print('PUBLICATION_BLOCKED: '+str(exc),file=sys.stderr,flush=True)
        print('If resume attempted: inspect remote refs/release and stage before retry; never force.',file=sys.stderr,flush=True)
        sys.exit(1)
