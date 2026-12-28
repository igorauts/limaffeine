#!/usr/bin/env python3
"""Fresh Ubuntu/systemd installation. No upgrade, credentials, or service activation.

Run only from a trusted, separately SHA256-verified release extraction. The
package and extracted files are rechecked before any host mutation.
"""
import argparse
from fnmatch import fnmatchcase
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import zipfile

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))

class Blocked(RuntimeError):
    pass


def digest(data):
    return hashlib.sha256(data).hexdigest()


def source_inventory(source, package, expected):
    # Caller must independently trust the ZIP digest and the script itself.
    if not re.fullmatch(r'[0-9a-f]{64}', expected) or digest(package.read_bytes()) != expected:
        raise Blocked('Release ZIP SHA256 mismatch')
    from tests.verify_release_asset import verify
    release, engine, _ = verify(package)
    with zipfile.ZipFile(package) as z:
        # Only an exact release extraction, not a checkout with extra executable files.
        if source.is_symlink() or any(p.is_symlink() for p in source.rglob('*')):
            raise Blocked('Unsafe source tree')
        if {p.relative_to(source).as_posix() for p in source.rglob('*') if p.is_file()} != set(z.namelist()):
            raise Blocked('Extracted source inventory mismatch')
        for info in z.infolist():
            p = source / info.filename
            if (p.is_symlink() or not p.is_file() or p.resolve() != source.resolve()/info.filename
                    or p.read_bytes() != z.read(info)):
                raise Blocked('Extracted source mismatch: '+info.filename)
    # No reliance on mutable source-only manifest paths beyond verified inventory.
    from okx_source_attestation import verify_bundle
    from okx_dependency_attestation import verify as verify_dependencies
    from okx_install_manifest import load
    manifest = json.loads((source/'engine_manifest.json').read_text())
    verify_bundle(source)
    verify_dependencies(source, manifest)
    inventory = load(source, manifest)
    if (inventory['release_version'], inventory['engine_version']) != (release, engine):
        raise Blocked('Release identity mismatch')
    return inventory


ACCOUNT_TEMPLATE = b'''# Fill in the three OKX credentials before activating account services.
OKX_API_KEY=
OKX_API_SECRET=
OKX_API_PASSPHRASE=
OKX_DEMO=0
# Official Limaffeine broker attribution; Limaffeine may receive a commission.
# To opt out, set OKX_BROKER_TAG= before starting trading.
OKX_BROKER_TAG=79a884cba418BCDE
OKX_POSITION_READER_SOCKET=/run/limaffeine/reader/positions.sock
OKX_POSITION_READER_QUOTA_SCHEDULING=priority
OKX_POSITION_READER_PRIORITY_ACK=ALL_BOTS_PRIORITY_AWARE
'''
TELEGRAM_TEMPLATE = b'TELEGRAM_BOT_TOKEN=\nTELEGRAM_CHAT_ID=\n'
ROOTS = ('opt/limaffeine', 'etc/limaffeine', 'var/lib/limaffeine',
         'run/limaffeine')
DIRS = ('opt/limaffeine/shared', 'opt/limaffeine/telegram', 'opt/limaffeine/funding',
        'etc/limaffeine', 'var/lib/limaffeine/instances', 'var/lib/limaffeine/account',
        'var/lib/limaffeine/funding', 'var/lib/limaffeine/reader',
        'var/lib/limaffeine/telegram', 'var/lib/limaffeine/upgrade-backups',
        'var/lib/limaffeine/logs', 'var/lib/limaffeine/logs/resources',
        'var/lib/limaffeine/logs/telegram-io', 'var/lib/limaffeine/logs/diagnostics')
UNIT_DIR='etc/systemd/system/'
UNITS = {
    'deploy/reader/limaffeine-position-reader.service': 'limaffeine-position-reader.service',
    'deploy/reader/limaffeine-position-reader-watchdog.service': 'limaffeine-position-reader-watchdog.service',
    'funding/systemd/limaffeine-funding-collector.service': 'limaffeine-funding-collector.service',
    'funding/systemd/limaffeine-funding-collector.timer': 'limaffeine-funding-collector.timer',
    'deploy/limaffeine-telegram-monitor.service': 'limaffeine-telegram-monitor.service',
    'deploy/limaffeine-vps-resource-collector.service': 'limaffeine-vps-resource-collector.service',
    'deploy/limaffeine-vps-resource-collector.timer': 'limaffeine-vps-resource-collector.timer',
}
DROPINS = {
    'limaffeine-grid-.service.d/05-quota-boot-safety.conf': 'deploy/reader/05-quota-boot-safety.conf',
    'limaffeine-position-reader.service.d/05-quota-boot-safety.conf': 'deploy/reader/05-quota-boot-safety.conf',
    'limaffeine-grid-.service.d/20-reader-alerts.conf': 'deploy/reader/20-reader-alerts.conf',
}
CLI_NAMES = ('lm','limaffeine')
PATTERNS = ('limaffeine-*.service','limaffeine-*.timer','observer-limaffeine-*',
            'okx-grid-*','okx-bot*.service','okx-position-reader*','okx-telegram-monitor*',
            'okx-funding*','observer-okx-grid-*','okx-vps-resource*')


def file_plan(source, inventory):
    plan = {}
    def put(dest, data, mode=0o600):
        if dest in plan: raise Blocked('Duplicate install target: '+dest)
        plan[dest] = data, mode
    def copy(dest, src, mode=0o600):
        put(dest,(source/src).read_bytes(),mode)
    for n in inventory['shared']:
        copy('opt/limaffeine/shared/'+n,n,0o700 if n=='okxbot.py' else 0o600)
    for n in inventory['telegram']:
        copy('opt/limaffeine/telegram/'+n,n)
    for n, src in inventory['funding'].items():
        copy('opt/limaffeine/funding/'+n,src)
    for dest,src in inventory['reader'].items():
        if plan.get('opt/limaffeine/shared/'+dest, (None,))[0] != (source/src).read_bytes():
            raise Blocked('Reader must agree with shared inventory')
    for src, dest in UNITS.items():
        copy(UNIT_DIR+dest,src,0o644)
    for dest, src in DROPINS.items():
        copy(UNIT_DIR+dest,src,0o644)
    copy('etc/tmpfiles.d/limaffeine.conf','deploy/limaffeine.tmpfiles.conf',0o644)
    for name in CLI_NAMES:
        copy('usr/local/bin/'+name,'deploy/limaffeine-cli',0o755)
    put('etc/limaffeine/account.env',ACCOUNT_TEMPLATE)
    put('etc/limaffeine/telegram.env',TELEGRAM_TEMPLATE)
    put('var/lib/limaffeine/registry.json',b'{}\n')
    return plan


class Installer:
    def __init__(self, root, plan, inventory, run=None, host=None):
        self.root = Path(root)
        self.plan = plan
        self.inventory = inventory
        self.run = run or self.command
        self.host = host
        self.attempted = []
        self.owner = self.root.stat().st_uid

    @staticmethod
    def command(*args, timeout=30):
        env = {'PATH':'/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin',
               'LC_ALL':'C','SYSTEMD_PAGER':'cat','PAGER':'cat','SYSTEMD_COLORS':'0',
               'DEBIAN_FRONTEND':'noninteractive','NEEDRESTART_MODE':'l',
               'PIP_CONFIG_FILE':'/dev/null','PIP_DISABLE_PIP_VERSION_CHECK':'1'}
        p = subprocess.run(args, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, check=False, timeout=timeout)
        if p.returncode:
            raise Blocked(f'Command failed: {args[0]} (exit {p.returncode}): {p.stderr[-1000:]}')
        return p.stdout

    def absent(self, name):
        p = self.root/name
        if p.exists() or p.is_symlink():
            raise Blocked('Existing destination (fresh install only): '+str(p))

    def directory(self, p):
        p = Path(p)
        s = p.lstat()
        if not stat.S_ISDIR(s.st_mode) or s.st_uid != self.owner or s.st_mode & 0o022:
            raise Blocked('Unsafe destination directory: '+str(p))

    def parents(self, name):
        p = (self.root/name).parent
        while p != self.root:
            if p.exists() or p.is_symlink(): self.directory(p)
            p = p.parent
        self.directory(self.root)

    def preflight(self, *, allow_unhardened=False, install_dependencies=False):
        print('[1/6] Platform and installation conflicts',flush=True)
        if self.root == Path('/') and os.geteuid() != 0: raise Blocked('Root required for host audit/install')
        if not re.search(r'^ID="?ubuntu"?$',(self.root/'etc/os-release').read_text(),re.M):
            raise Blocked('Ubuntu required')
        # Do not use systemctl is-system-running: degraded due to unrelated
        # units can still be valid. Require a functioning system manager.
        self.run('systemctl','show','-p','Version','--value')
        for kind, extra in (('list-unit-files',()),('list-units',('--all',))):
            # systemd 259 returns 1 for a filtered list-unit-files with no
            # matches. Enumerate without patterns, then filter names locally.
            # Any nonzero exit from the unfiltered query remains fatal.
            rows = self.run('systemctl',kind,*extra,'--no-legend','--plain','--no-pager')
            for line in rows.splitlines():
                fields = line.split()
                if fields and any(fnmatchcase(fields[0], pattern) for pattern in PATTERNS):
                    raise Blocked('Existing Limaffeine/legacy systemd units: '+kind+' '+fields[0])
        for name in ROOTS + ('root/okx','opt/okx-grid-live','opt/okx-funding',
                              'etc/okxbot','etc/okx-grid-monitor'):
            self.absent(name)
        for name in ('opt','etc','var/lib','run','etc/systemd/system','etc/tmpfiles.d','usr/local/bin'):
            self.directory(self.root/name)
        for name in ROOTS + tuple(self.plan):
            self.parents(name)
        for name in self.plan:
            self.absent(name)
        for name in DROPINS:
            self.absent(UNIT_DIR+str(Path(name).parent))
        # A foreign executable elsewhere on the normal system PATH also blocks
        # installation, rather than silently shadowing it with /usr/local/bin.
        for name in CLI_NAMES:
            for parent in ('usr/local/sbin','usr/local/bin','usr/sbin','usr/bin','sbin','bin'):
                self.absent(parent+'/'+name)
        print('[2/6] Host maintenance and dependencies',flush=True)
        ok,_,_ = self.host.inspect()
        if not ok and not allow_unhardened:
            raise Blocked('Manual-maintenance policy not verified; run hardening or explicitly --allow-unhardened')
        if not ok: print('WARNING: automatic host maintenance remains possible',flush=True)
        python='/usr/bin/python3'
        self.run(python,'-I','-B','-c','import curses, sqlite3, ssl, venv; import sys; assert sys.version_info >= (3, 10)')
        if not install_dependencies:
            self.run(python,'-I','-B','-c','import ensurepip')
        print('PREFLIGHT=PASS',flush=True)

    def mkdir(self, name):
        p = self.root/name
        if p.exists():
            self.directory(p); return
        self.parents(name)
        self.attempted.append(name)
        p.mkdir(mode=0o700)

    def create(self, name, data, mode):
        self.parents(name)
        p=self.root/name
        self.attempted.append(name)
        fd=os.open(p, os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW, mode)
        with os.fdopen(fd,'wb') as f:
            os.fchmod(f.fileno(),mode)
            f.write(data); f.flush(); os.fsync(f.fileno())

    def verify_files(self):
        for name,(data,mode) in self.plan.items():
            p=self.root/name
            s=p.lstat()
            if (not stat.S_ISREG(s.st_mode) or stat.S_IMODE(s.st_mode)!=mode
                    or s.st_uid!=self.owner or s.st_nlink!=1 or p.read_bytes()!=data):
                raise Blocked('Installed file mismatch: '+name)

    def apply(self, *, install_dependencies=False, allow_unhardened=False):
        self.preflight(allow_unhardened=allow_unhardened,install_dependencies=install_dependencies)
        if install_dependencies:
            print('[3/6] Install OS dependencies (explicitly authorized)',flush=True)
            self.attempted.append('APT packages (not rolled back)')
            self.run('apt-get','update',timeout=180)
            self.run('apt-get','install','-y','--no-install-recommends','python3-venv','ca-certificates',timeout=240)
            # Recheck host maintenance state after package installation.
            self.preflight(allow_unhardened=allow_unhardened)
        else: print('[3/6] OS dependencies already present',flush=True)
        print('[4/6] Private directories, attested code and Python environment',flush=True)
        for name in ROOTS[:-1]: self.mkdir(name)
        for name in DIRS: self.mkdir(name)
        for name in DROPINS:
            parent=UNIT_DIR+str(Path(name).parent)
            self.mkdir(parent)
            # systemd drop-ins are public system configuration, not secret dirs.
            (self.root/parent).chmod(0o755)
        # No unit or CLI writes until runtime and venv are prepared.
        for name,(data,mode) in self.plan.items():
            if not name.startswith((UNIT_DIR,'etc/tmpfiles.d/','usr/local/bin/')):
                self.create(name,data,mode)
        venv=self.root/'opt/limaffeine/venv'
        self.attempted.append('opt/limaffeine/venv')
        self.run('/usr/bin/python3','-I','-B','-m','venv',str(venv),timeout=120)
        py=str(venv/'bin/python')
        self.run(py,'-I','-B','-m','pip','--isolated','install','--no-input','--retries','1',
                 '--timeout','20','-r',str(self.root/'opt/limaffeine/shared/requirements.txt'),timeout=180)
        self.run(py,'-I','-B','-m','pip','check',timeout=30)
        self.run(py,'-I','-B','-c','import websocket, curses, ssl, sqlite3',timeout=30)
        print('[5/6] Install inactive systemd definitions and CLI',flush=True)
        for name,(data,mode) in self.plan.items():
            if name.startswith((UNIT_DIR,'etc/tmpfiles.d/')): self.create(name,data,mode)
        self.run('systemd-tmpfiles','--create',str(self.root/'etc/tmpfiles.d/limaffeine.conf'))
        for name in ('run/limaffeine','run/limaffeine/locks'):
            self.directory(self.root/name)
            if stat.S_IMODE((self.root/name).stat().st_mode)!=0o700:
                raise Blocked('Runtime directory mode mismatch: '+name)
        self.run('systemd-analyze','verify',*(str(self.root/UNIT_DIR/n) for n in UNITS.values()),timeout=60)
        self.attempted.append('systemctl daemon-reload')
        self.run('systemctl','daemon-reload',timeout=60)
        print('[6/6] Verify installed runtime and inactive units',flush=True)
        for n in UNITS.values():
            out=self.run('systemctl','show','--no-pager','-p','LoadState','-p','ActiveState','-p','UnitFileState','-p','FragmentPath',n)
            fields=dict(x.split('=',1) for x in out.splitlines() if '=' in x)
            if (fields.get('LoadState')!='loaded' or fields.get('ActiveState')!='inactive'
                    or fields.get('UnitFileState') not in ('disabled','static')
                    or fields.get('FragmentPath')!=str(self.root/UNIT_DIR/n)):
                raise Blocked('Unexpected installed unit status: '+n)
        manager=str(self.root/'opt/limaffeine/shared/okxbot.py')
        version=self.run(py,'-B','-E','-s',manager,'--version').strip()
        if version != f"Limaffeine {self.inventory['release_version']} (engine {self.inventory['engine_version']})":
            raise Blocked('Installed CLI identity mismatch')
        self.run(py,'-B','-E','-s',manager,'--help')
        for name,(data,mode) in self.plan.items():
            if name.startswith('usr/local/bin/'): self.create(name,data,mode)
        self.verify_files()
        for name in CLI_NAMES:
            if self.run(str(self.root/'usr/local/bin'/name),'--version').strip()!=version:
                raise Blocked('Installed launcher identity mismatch: '+name)
        print('Broker attribution: Limaffeine may receive a commission from tagged OKX trades.\nTo opt out, set OKX_BROKER_TAG= in /etc/limaffeine/account.env before starting trading.',flush=True)
        print('FRESH_INSTALL=PASS',flush=True)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--package',type=Path,required=True)
    p.add_argument('--sha256',required=True,help='Independently trusted release digest')
    p.add_argument('--apply',action='store_true',help='Install new product files and reload systemd; never start units')
    p.add_argument('--install-dependencies',action='store_true',help='Also run apt-get update/install; requires --apply')
    p.add_argument('--allow-unhardened',action='store_true',help='Explicitly accept automatic OS maintenance risk')
    a=p.parse_args(argv)
    installer=None
    try:
        if a.install_dependencies and not a.apply: raise Blocked('--install-dependencies requires --apply')
        print('SOURCE_ATTESTATION',flush=True)
        inventory=source_inventory(SOURCE,a.package,a.sha256)
        from infrastructure_hardening import Host
        installer=Installer(Path('/'),file_plan(SOURCE,inventory),inventory,host=Host())
        if a.apply:
            installer.apply(install_dependencies=a.install_dependencies,allow_unhardened=a.allow_unhardened)
        else:
            installer.preflight(allow_unhardened=a.allow_unhardened)
            print('FRESH_INSTALL_AUDIT=PASS (no writes)')
        return 0
    except (Blocked,RuntimeError,OSError,ValueError,subprocess.SubprocessError) as e:
        print('FRESH_INSTALL=BLOCKED:',e,file=sys.stderr,flush=True)
        return 1
    finally:
        print('MUTATION_ATTEMPTS='+(', '.join(installer.attempted) if installer and installer.attempted else 'NONE'),flush=True)
        if installer and installer.attempted:
            print('If blocked, partial installation may remain. Do not retry over it; inspect listed paths.',flush=True)
        print('SERVICE_START_REQUESTED=NO SERVICE_ENABLE_REQUESTED=NO OKX_API_CALLS=NO',flush=True)

if __name__=='__main__': raise SystemExit(main())
