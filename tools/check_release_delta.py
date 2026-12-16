#!/usr/bin/env python3
"""Offline rehearsal of the Publisher's exact descendant Git gate.

Only local temporary repositories. No credentials, network, LIVE or GitHub.
The parent and candidate are externally pinned; the synthetic parent commit
is not a claim about the published Git commit identity.
"""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import publish_limaffeine as pub


@contextmanager
def isolated_git_environment():
    """Isolate local Git fixtures from caller Git/GH and user configuration.

    Process-scoped and serial only. Production Publisher's guard is unchanged.
    System Git configuration is still checked by the real guard.
    """
    original = dict(os.environ)
    with tempfile.TemporaryDirectory(prefix='limaffeine-offline-git-home-') as tmp:
        try:
            for key in list(os.environ):
                if key.startswith(('GIT_', 'GH_', 'GITHUB_')) or key == 'GIT_CONFIG':
                    os.environ.pop(key)
            os.environ.update(HOME=tmp, XDG_CONFIG_HOME=tmp,
                              GH_CONFIG_DIR=tmp, GIT_ALLOW_PROTOCOL='file')
            yield
        finally:
            os.environ.clear()
            os.environ.update(original)


def check(parent, parent_sha256, candidate, candidate_sha256):
    parent, candidate = Path(parent), Path(candidate)
    release, engine, prior = pub.package(parent, parent_sha256)
    new_release, new_engine, blobs = pub.package(candidate, candidate_sha256)
    manifest = {'mode': 'active-fleet', 'release': new_release, 'engine': new_engine,
                'parent': {'release': release, 'asset_sha256': parent_sha256}}
    delta = pub.parent_delta(manifest, parent, blobs)
    with isolated_git_environment(), tempfile.TemporaryDirectory(prefix='limaffeine-git-preflight-') as tmp:
        root = Path(tmp)
        pub.guard_environment(root)
        bare = root / 'remote.git'
        pub.command(['git', 'init', '--bare', '--initial-branch=main', bare])
        old = root / 'parent'
        author = dict(name='Offline fixture', email='offline@example.invalid')
        commit, _ = pub.stage_commit(old, prior, 'Synthetic parent', 'v'+release, **author)
        pub.command(['git', 'push', '--atomic', bare, 'HEAD:refs/heads/main', 'refs/tags/v'+release], old)
        new, tag = pub.stage_descendant(root/'candidate', bare, prior, blobs,
                                        'Offline candidate', 'v'+new_release, commit, **author)
        pub.verify_descendant(root/'candidate', prior, blobs, commit, new, 'v'+new_release, tag)
        pub.require(pub.command(['git', 'rev-parse', 'main'], bare)==commit,
                    'Synthetic remote unexpectedly changed')
    print('OFFLINE_GIT_DELTA_PASS', release, '->', new_release,
          'added', len(delta['added']), 'removed', len(delta['removed']),
          'changed', len(delta['changed']))
    return delta


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--parent', required=True, type=Path)
    p.add_argument('--parent-sha256', required=True)
    p.add_argument('--candidate', required=True, type=Path)
    p.add_argument('--candidate-sha256', required=True)
    a = p.parse_args()
    check(a.parent, a.parent_sha256, a.candidate, a.candidate_sha256)
