#!/usr/bin/env python3
"""Update only changed SSH package files on an already prepared medium.

Validate the current payload first, preserve the earlier files on the computer,
then stage and replace changed files. Logs and existing backup directories are
not overwritten. Do not remove the medium while this program is running.
"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import zipfile


def sha(data):
    return hashlib.sha256(data).hexdigest()


def update(media, package, history):
    old_bytes = (media / 'SSH-PACKAGE.json').read_bytes()
    old = json.loads(old_bytes)
    with zipfile.ZipFile(package) as archive:
        if archive.testzip() is not None:
            raise ValueError('Package ZIP CRC failed')
        new_bytes = archive.read('SSH-PACKAGE.json')
        new = json.loads(new_bytes)
        if set(archive.namelist()) != set(new['sha256']) | {'SSH-PACKAGE.json'}:
            raise ValueError('Unexpected ZIP entries')
        files = {n: archive.read(n) for n in new['sha256']}
    if old['target'] != 'MH2p_AS_AUG35_P2873' or new['target'] != old['target']:
        raise ValueError('Unexpected target')
    if new['base_commit'] != old['base_commit']:
        raise ValueError('Base update is outside this repair')
    if new['public_key_fingerprint'] != old['public_key_fingerprint']:
        raise ValueError('Public key changed')
    if set(old['sha256']) != set(files):
        raise ValueError('Unexpected file layout change')
    changed = []
    for name, data in files.items():
        path = PurePosixPath(name)
        if path.is_absolute() or '..' in path.parts or '\\' in name or ':' in name:
            raise ValueError(f'Unsafe path: {name}')
        destination = media / name
        if not destination.resolve().is_relative_to(media.resolve()):
            raise ValueError(f'Path leaves the medium: {name}')
        if sha(data) != new['sha256'][name]:
            raise ValueError(f'Invalid package file: {name}')
        if sha(destination.read_bytes()) != old['sha256'][name]:
            raise ValueError(f'Current medium differs: {name}')
        if old['sha256'][name] != new['sha256'][name]:
            if name.startswith(('Data/', 'Meta/')):
                raise ValueError('Repair must not change the ModKit base')
            changed.append(name)
    if history.exists():
        raise ValueError('History destination exists; choose a new directory')
    # Preserve every earlier changed file plus the old manifest before mutation.
    history.mkdir(parents=True)
    for name in changed + ['SSH-PACKAGE.json']:
        copy = history / name
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(media / name, copy)
    for name in changed + ['SSH-PACKAGE.json']:
        data = new_bytes if name == 'SSH-PACKAGE.json' else files[name]
        destination = media / name
        staged = destination.with_name(destination.name + '.ssh-stage')
        with staged.open('xb') as out:
            out.write(data)
        if sha(staged.read_bytes()) != sha(data):
            raise ValueError(f'Staged verification failed: {name}')
        staged.replace(destination)
    for name, expected in new['sha256'].items():
        if sha((media / name).read_bytes()) != expected:
            raise ValueError(f'Final medium verification failed: {name}')
    if (media / 'SSH-PACKAGE.json').read_bytes() != new_bytes:
        raise ValueError('Manifest copy differs')
    return changed


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--media', type=Path, required=True)
    parser.add_argument('--package', type=Path, required=True)
    parser.add_argument('--history', type=Path, required=True)
    args = parser.parse_args()
    changes = update(args.media, args.package, args.history)
    print('Updated:', *changes, 'SSH-PACKAGE.json', sep='\n  ')
    print('All payload hashes verified. Logs and media backups preserved.')
