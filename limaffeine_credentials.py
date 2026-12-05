"""Single-account credential loading, once per consumer startup/operation.

No watcher, no request-time disk access, no environment or instance fallback.
Running processes may retain their already-loaded credentials in RAM.
"""
import os
import stat
from pathlib import Path
import limaffeine_paths as paths

KEYS = ('OKX_API_KEY', 'OKX_API_SECRET', 'OKX_API_PASSPHRASE')
MAX_BYTES = 65536


class CredentialsUnavailable(ValueError):
    """Sanitized local configuration failure."""


def account_path(path=None):
    canonical = paths.ACCOUNT_ENV
    if path is not None and Path(path) != canonical:
        raise CredentialsUnavailable('ACCOUNT_FILE_NOT_CANONICAL')
    return canonical


def _identity(s):
    return (s.st_dev, s.st_ino, s.st_uid, s.st_mode, s.st_nlink,
            s.st_size, s.st_mtime_ns, s.st_ctime_ns)


def _parse(raw):
    values = {}
    try:
        for line in raw.decode('utf-8').splitlines():
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            key, sep, value = line.partition('=')
            key, value = key.strip(), value.strip()
            if (not sep or not key.isascii() or not key.isidentifier()
                    or key in values):
                raise ValueError
            if value.startswith(('"', "'")):
                if len(value) < 2 or value[-1] != value[0]:
                    raise ValueError
                value = value[1:-1]
            if any(ord(c) < 32 or ord(c) == 127 for c in value):
                raise ValueError
            values[key] = value
        if not all(values.get(k) for k in KEYS) or values.get('OKX_DEMO', '0') != '0':
            raise ValueError
        return values
    except (UnicodeError, ValueError):
        raise CredentialsUnavailable('ACCOUNT_FILE_INVALID') from None


def load_account(path=None):
    """Load one private regular file; reject a concurrent change during read.

    Expected owner is the effective uid (root in the current runtime model).
    Non-secret Reader/gate settings already in the account file are retained.
    No file access is performed after this function returns.
    """
    path = account_path(path)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, 'rb') as stream:
            before = os.fstat(stream.fileno())
            if (not stat.S_ISREG(before.st_mode) or stat.S_IMODE(before.st_mode) != 0o600
                    or before.st_uid != os.geteuid() or before.st_nlink != 1
                    or not 0 < before.st_size <= MAX_BYTES):
                raise CredentialsUnavailable('ACCOUNT_FILE_UNSAFE')
            raw = stream.read(MAX_BYTES + 1)
            after = os.fstat(stream.fileno())
            named = path.lstat()
            if (len(raw) != before.st_size or len(raw) > MAX_BYTES
                    or _identity(before) != _identity(after)
                    or _identity(after) != _identity(named)):
                raise CredentialsUnavailable('ACCOUNT_FILE_CHANGED_DURING_READ')
        return _parse(raw)
    except OSError:
        raise CredentialsUnavailable('ACCOUNT_FILE_UNAVAILABLE') from None
