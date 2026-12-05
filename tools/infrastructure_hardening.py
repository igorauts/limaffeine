#!/usr/bin/env python3
"""Explicit opt-in, host-wide manual maintenance policy for Ubuntu/systemd.
No installs, upgrades, reboots or trading service restarts. Audit is default.
Not a security update replacement; administrators must patch manually.
"""
import argparse
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

APT_FILE = Path('etc/apt/apt.conf.d/99-limaffeine-manual-maintenance')
NR_FILE = Path('etc/needrestart/conf.d/99-limaffeine-manual-maintenance.conf')
APT_POLICY = {
    'APT::Periodic::Enable': '0',
    'APT::Periodic::Update-Package-Lists': '0',
    'APT::Periodic::Download-Upgradeable-Packages': '0',
    'APT::Periodic::Unattended-Upgrade': '0',
    'Unattended-Upgrade::Automatic-Reboot': 'false',
    'Unattended-Upgrade::Automatic-Reboot-WithUsers': 'false',
}
APT_BYTES = ('// Limaffeine: administrator-approved manual maintenance\n' +
             ''.join(f'{k} "{v}";\n' for k,v in APT_POLICY.items())).encode()
NR_BYTES = b"# Limaffeine: administrator-approved manual maintenance\n$nrconf{restart} = 'l';\n"
TIMERS = ('apt-daily.timer', 'apt-daily-upgrade.timer')
JOBS = ('apt-daily.service', 'apt-daily-upgrade.service')
CONFIRM = 'I-APPROVE-HOST-WIDE-MANUAL-MAINTENANCE'

class Blocked(RuntimeError):
    pass

class Host:
    def __init__(self, root=Path('/'), run=None):
        self.root = Path(root)
        self.run = run or self.command
        self.attempted = []

    @staticmethod
    def command(*args):
        env = {'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LC_ALL':'C',
               'SYSTEMD_PAGER':'cat','PAGER':'cat','SYSTEMD_COLORS':'0'}
        p = subprocess.run(args, env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=25, check=False)
        if p.returncode:
            raise Blocked(f'Command failed ({p.returncode}): {" ".join(args)}: {p.stderr.strip()[:500]}')
        return p.stdout

    def installed(self, package):
        # Enumerate database once per check; query errors must not look like absence.
        rows = self.run('dpkg-query','-W','-f=${Package}\t${Status}\n')
        return any(line == f'{package}\tinstall ok installed' or
                   line == f'{package}\thold ok installed' for line in rows.splitlines())

    def unit(self, name):
        out = self.run('systemctl','show','--property=LoadState,ActiveState,UnitFileState',name)
        fields = dict(line.split('=',1) for line in out.splitlines() if '=' in line)
        if fields.get('LoadState') not in ('loaded','masked','not-found') or 'ActiveState' not in fields:
            raise Blocked('Unknown systemd state: '+name)
        return fields

    def check_path(self, relative, expected):
        p = self.root / relative
        # Never write through a symlink or into an untrusted directory.
        for parent in (p.parent, *p.parent.parents):
            if parent == self.root.parent: break
            s = parent.lstat()
            if not stat.S_ISDIR(s.st_mode) or s.st_mode & 0o022 or s.st_uid != self.root.stat().st_uid:
                raise Blocked('Unsafe policy directory: '+str(parent))
            if parent == self.root: break
        try: s = p.lstat()
        except FileNotFoundError: return False
        if (not stat.S_ISREG(s.st_mode) or s.st_nlink != 1 or s.st_mode & 0o022
                or s.st_uid != self.root.stat().st_uid or p.read_bytes() != expected):
            raise Blocked('Foreign or unsafe policy file (not overwritten): '+str(p))
        return True

    def write_policy(self, relative, expected):
        if self.check_path(relative,expected): return
        p = self.root / relative
        self.attempted.append(str(relative))
        fd, name = tempfile.mkstemp(prefix='.limaffeine-', dir=p.parent)
        try:
            with os.fdopen(fd,'wb') as f:
                f.write(expected); f.flush(); os.fchmod(f.fileno(),0o644); os.fsync(f.fileno())
            # Atomic create only: never replace an existing administrator file.
            os.link(name,p)
        finally:
            os.unlink(name)
        if not self.check_path(relative,expected): raise Blocked('Policy write not verified')

    def needrestart_policy(self):
        # Standard Ubuntu configuration loads sorted conf.d/*.conf at the end.
        # Do not execute arbitrary Perl configuration in an audit.
        p = self.root / NR_FILE
        main = self.root / 'etc/needrestart/needrestart.conf'
        raw = main.read_text()
        if 'sort </etc/needrestart/conf.d/*.conf>' not in raw:
            raise Blocked('Unrecognized needrestart configuration loader; manual review required')
        later = [x.name for x in p.parent.glob('*.conf') if x.name > p.name]
        if later: raise Blocked('Later needrestart override requires manual review: '+', '.join(sorted(later)))
        return self.check_path(NR_FILE,NR_BYTES)

    def apt_policy(self):
        dump = self.run('apt-config','dump')
        values = {}
        for k,v in re.findall(r'^([^\s]+)\s+"([^"\n]*)";',dump,re.M):
            values[k.lower()] = v.lower()
        return all(values.get(k.lower()) == v for k,v in APT_POLICY.items())

    def snap_hold(self):
        text = self.run('snap','refresh','--time')
        return bool(re.search(r'^hold:\s+forever\s*$',text,re.M|re.I))

    def idle(self, snap):
        active = self.run('systemctl','list-units','--type=service',
                          '--state=active,activating,deactivating,reloading','--no-legend','--plain','--no-pager',
                          'limaffeine-grid-*.service','okx-grid-*.service')
        if active.strip(): raise Blocked('Trading services are not idle; use a maintenance window')
        for name in JOBS:
            if self.unit(name)['ActiveState'] != 'inactive':
                raise Blocked('APT maintenance job is not idle: '+name)
        # Non-mutating check for dpkg/apt locks held by a running process.
        # /proc/locks is not a lock acquisition or a guarantee against a later manual operation.
        locks = (self.root/'proc/locks').read_text()
        for name in ('var/lib/dpkg/lock','var/lib/dpkg/lock-frontend','var/lib/apt/lists/lock','var/cache/apt/archives/lock'):
            p=self.root/name
            if not p.exists(): continue
            s=p.stat(); key=f'{os.major(s.st_dev):02x}:{os.minor(s.st_dev):02x}:{s.st_ino}'
            if any(key.lower()==part.lower() for line in locks.splitlines() for part in line.split()):
                raise Blocked('Package manager lock held: '+name)
        if snap:
            changes=self.run('snap','changes').strip().splitlines()
            if changes and changes[0].lower().rstrip('.') != 'no changes found' and changes[0].split()[:2] != ['ID','Status']:
                raise Blocked('Unrecognized snap changes output')
            for line in changes[1:]:
                fields=line.split()
                if len(fields)<2 or fields[1] not in ('Done','Error','Undone'):
                    raise Blocked('Snap change is not idle: '+line[:150])

    @staticmethod
    def timer_masked(state):
        return state.get('LoadState')=='masked' and state.get('UnitFileState')=='masked'

    @classmethod
    def timer_ready(cls,state):
        return cls.timer_masked(state) and state.get('ActiveState')=='inactive'

    def inspect(self):
        print('[1/5] Platform and maintenance packages',flush=True)
        os_release=(self.root/'etc/os-release').read_text()
        if not re.search(r'^ID="?ubuntu"?$',os_release,re.M): raise Blocked('Only Ubuntu is supported by this policy')
        nr=self.installed('needrestart'); snap=self.installed('snapd')
        print(f'NEEDRESTART_INSTALLED={nr} SNAPD_INSTALLED={snap}',flush=True)
        print('[2/5] APT policy and timers',flush=True)
        owned=self.check_path(APT_FILE,APT_BYTES)
        apt=self.apt_policy()
        timers={name:self.unit(name) for name in TIMERS}
        timer_ok=all(self.timer_ready(x) for x in timers.values())
        for name,state in timers.items():
            print(f"APT_TIMER={name} LOAD={state['LoadState']} ACTIVE={state['ActiveState']} FILE={state.get('UnitFileState','unknown')}",flush=True)
        print(f'APT_MANAGED_FILE={owned} APT_EFFECTIVE={apt} APT_TIMERS_MASKED={timer_ok}',flush=True)
        print('[3/5] Needrestart configuration',flush=True)
        nr_ok=self.needrestart_policy() if nr else True
        print('NEEDRESTART_POLICY='+('CONFIGURED' if nr_ok and nr else 'ABSENT' if not nr else 'NOT_CONFIGURED'),flush=True)
        print('[4/5] Snap automatic refresh',flush=True)
        snap_ok=self.snap_hold() if snap else True
        print('SNAP_HOLD='+('FOREVER' if snap_ok and snap else 'ABSENT' if not snap else 'NOT_VERIFIED'),flush=True)
        print('[5/5] Maintenance activity',flush=True)
        self.idle(snap)
        print('MAINTENANCE_IDLE=YES',flush=True)
        return owned and apt and timer_ok and nr_ok and snap_ok, nr, snap

    def apply(self, approval):
        if approval != CONFIRM: raise Blocked('Explicit host-wide approval required')
        if self.root == Path('/') and os.geteuid()!=0: raise Blocked('Root required for apply')
        ok,nr,snap=self.inspect()
        if ok: return
        print('[apply 1/4] APT policy',flush=True)
        self.write_policy(APT_FILE,APT_BYTES)
        if not self.apt_policy(): raise Blocked('Effective APT policy differs; administrator override may exist')
        print('[apply 2/4] Mask and stop only APT timers',flush=True)
        for name in TIMERS:
            state=self.unit(name)
            if not self.timer_masked(state) or state['ActiveState'] not in ('inactive','failed'):
                self.attempted.append(name)
                self.run('systemctl','mask','--now',name)
                state=self.unit(name)
            if not self.timer_masked(state):
                raise Blocked('APT timer mask not verified: '+name)
            # systemd 259 can retain failed state after masking an active timer.
            # Clear only this already masked timer's failure state; never start it
            # or reset failures on services or other units.
            if state['ActiveState']=='failed':
                self.attempted.append(name+' reset-failed')
                self.run('systemctl','reset-failed',name)
                state=self.unit(name)
            if not self.timer_ready(state):
                raise Blocked('APT timer not masked and inactive: '+name)
        self.idle(snap)
        print('[apply 3/4] Needrestart list-only',flush=True)
        if nr: self.write_policy(NR_FILE,NR_BYTES)
        print('[apply 4/4] Hold automatic Snap refresh',flush=True)
        if snap and not self.snap_hold():
            self.attempted.append('snap global hold')
            self.run('snap','refresh','--hold=forever')
        ok,_,_=self.inspect()
        if not ok: raise Blocked('Postflight policy not verified')


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--apply',action='store_true',help='Apply host-wide policy; requires --approve')
    p.add_argument('--approve',help='Explicit approval token: '+CONFIRM)
    a=p.parse_args(argv)
    host=Host()
    try:
        if a.apply:
            host.apply(a.approve)
            print('INFRASTRUCTURE_POLICY=PASS')
        elif a.approve is not None:
            raise Blocked('--approve requires --apply')
        else:
            ok,_,_=host.inspect()
            print('INFRASTRUCTURE_POLICY='+('PASS' if ok else 'ACTION_REQUIRED'))
            return 0 if ok else 2
        return 0
    except (Blocked,OSError,subprocess.SubprocessError) as exc:
        print('INFRASTRUCTURE_POLICY=BLOCKED:',exc,file=sys.stderr)
        return 1
    finally:
        print('MUTATION_ATTEMPTS='+(', '.join(host.attempted) or 'NONE'),flush=True)
        print('PACKAGES_INSTALLED=NO REBOOT_REQUESTED=NO TRADING_RESTART_REQUESTED=NO',flush=True)
        if host.attempted: print('If blocked, partial policy changes may remain; inspect before retrying.',flush=True)

if __name__=='__main__': raise SystemExit(main())
