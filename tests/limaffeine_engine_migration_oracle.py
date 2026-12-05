"""Offline-only inverse of the reviewed Limaffeine startup/path migration.
The recovered original must match the published 0.7.92 engine SHA256.
Never imported by runtime; not a replacement for the current-engine tests.
"""
import hashlib

def original_engine(source):
    lines=source.splitlines(keepends=True)
    for start,end,new_text,old_text in reversed(MIGRATION):
        if ''.join(lines[start:end]) != new_text:
            raise AssertionError('Limaffeine migration hunk differs at '+str(start))
        lines[start:end]=old_text.splitlines(keepends=True)
    result=''.join(lines)
    if hashlib.sha256(result.encode()).hexdigest() != ORIGINAL_SHA256:
        raise AssertionError('Unreviewed engine delta outside migration hunks')
    return result

ORIGINAL_SHA256='42c5ba3d405a0ad046554e756b29a30abb92f774510908ab00d99383a4a1f593'
MIGRATION = [
    (2, 3, 'import limaffeine_paths as lm_paths\n', ''),
    (210, 215, 'from limaffeine_credentials import load_account, CredentialsUnavailable\ntry:\n    ENV = load_account()\nexcept CredentialsUnavailable as exc:\n    die(str(exc))\n', 'ENV = {}\nfor line in (ROOT / \'.env\').read_text().splitlines():\n    line = line.strip()\n    if line and not line.startswith(\'#\') and \'=\' in line:\n        k,v=line.split(\'=\',1); ENV[k.strip()]=v.strip().strip(\'"\').strip("\'")\nif not all(ENV.get(k) for k in (\'OKX_API_KEY\',\'OKX_API_SECRET\',\'OKX_API_PASSPHRASE\')):\n    die(\'Missing API secrets\')\nif ENV.get(\'OKX_DEMO\',\'0\') != \'0\':\n    die(\'Unexpected demo mode\')\n'),
    (506, 507, '                            str(lm_paths.POSITIONS_GATE)))\n', "                            '/root/okx/.account_positions_gate_v075.json'))\n"),
    (555, 556, '                                  str(lm_paths.FILLS_GATE))))\n', "                                  '/root/okx/.account_fills_history_gate_v0712.json')))\n"),
    (579, 580, '                                   str(lm_paths.SOFT_LATCH)))\n', "                                   '/var/lib/okxbot/account_soft_stop.json'))\n"),
]
