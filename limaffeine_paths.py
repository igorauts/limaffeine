"""Limaffeine filesystem contract. No I/O or environment fallback at import."""
from pathlib import Path
import re

OPT = Path('/opt/limaffeine')
ETC = Path('/etc/limaffeine')
STATE = Path('/var/lib/limaffeine')
RUN = Path('/run/limaffeine')
# Root-run diagnostics must not traverse a group-writable /var/log parent.
LOG = STATE / 'logs'
CLI = Path('/usr/local/bin/lm')
CLI_ALIAS = Path('/usr/local/bin/limaffeine')
ACCOUNT_ENV = ETC / 'account.env'
TELEGRAM_ENV = ETC / 'telegram.env'
INSTANCES = STATE / 'instances'
REGISTRY = STATE / 'registry.json'
FUNDING = STATE / 'funding'
ACCOUNT_STATE = STATE / 'account'
READER_STATE = STATE / 'reader'
TELEGRAM_STATE = STATE / 'telegram'
READER_SOCKET = RUN / 'reader' / 'positions.sock'
LOCKS = RUN / 'locks'
SYSTEMD_DIR = Path('/etc/systemd/system')
GRID_PREFIX = 'limaffeine-grid-'
READER_UNIT = 'limaffeine-position-reader.service'
TELEGRAM_UNIT = 'limaffeine-telegram-monitor.service'
FUNDING_UNIT = 'limaffeine-funding-collector.service'
FUNDING_TIMER = 'limaffeine-funding-collector.timer'
READER_WATCHDOG_UNIT = 'limaffeine-position-reader-watchdog.service'
GRID_GLOB = GRID_PREFIX + '*.service'
GRID_SERVICE_RE = re.compile(re.escape(GRID_PREFIX) + r'[a-z0-9-]+\Z')
GRID_UNIT_RE = re.compile(GRID_SERVICE_RE.pattern.removesuffix(r'\Z') + r'\.service\Z')
# Old project is never installed/managed here; retain discovery to block
# unknown active account consumers rather than silently ignoring them.
LEGACY_GRID_GLOB = 'okx-grid-*.service'
LEGACY_BOT_GLOB = 'okx-bot*.service'
LEGACY_GRID_RE = re.compile(r'okx-grid-[a-z0-9-]+\.service\Z')
LEGACY_BOT_RE = re.compile(r'okx-bot[0-9]+\.service\Z')
TRADING_UNIT_GLOBS = (GRID_GLOB, LEGACY_GRID_GLOB, LEGACY_BOT_GLOB)
GRID_DROPIN = GRID_PREFIX + '.service.d'

def grid_service(slug):
    service = GRID_PREFIX + slug
    if not GRID_SERVICE_RE.fullmatch(service):
        raise ValueError('Invalid trading service')
    return service

def observer_unit(service, kind):
    if not GRID_SERVICE_RE.fullmatch(service) or kind not in ('burst','execution','combined'):
        raise ValueError('Invalid trading service / observer kind')
    return f'observer-{service}-{kind}.service'


# Independently deployed code groups. Per-instance pinned engines stay local.
SHARED_CODE = OPT / 'shared'
TELEGRAM_CODE = OPT / 'telegram'
FUNDING_CODE = OPT / 'funding'
SHARED_VENV = OPT / 'venv'
UPGRADE_BACKUPS = STATE / 'upgrade-backups'
POSITIONS_GATE = ACCOUNT_STATE / 'positions_gate.json'
FILLS_GATE = ACCOUNT_STATE / 'fills_history_gate.json'
SOFT_LATCH = ACCOUNT_STATE / 'account_soft_stop.json'
FUNDING_DB = FUNDING / 'funding.sqlite'
TELEGRAM_SNAPSHOT = TELEGRAM_STATE / 'telegram_monitor_state.json'
WATCHDOG_STATE = READER_STATE / 'reader_watchdog_state.json'
EMERGENCY_GATE = LOCKS / 'account_positions_emergency_gate.json'
WATCHDOG_LOCK = LOCKS / 'reader_watchdog.lock'
UPGRADE_LOCK = LOCKS / 'live_upgrade.lock'
RESOURCE_LOG = LOG / 'resources'
TELEGRAM_IO_LOG = LOG / 'telegram-io'
DIAGNOSTICS_LOG = LOG / 'diagnostics'

def registry_for(base):
    """Canonical production registry; explicit alternate roots for offline fixtures."""
    base = Path(base).resolve()
    return REGISTRY if base == INSTANCES else base / 'registry.json'
