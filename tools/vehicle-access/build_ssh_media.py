#!/usr/bin/env python3
"""Build the fixed ModKit base plus exactly one public-key SSH module.

Does not write to removable drives or operate on the vehicle.
"""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import struct
import zipfile

HERE = Path(__file__).resolve().parent
COMMIT = '82f9452401022a4a5deadbbb4aaa86fdf7ce71fb'
# Git blob identities independently read from the fixed GitHub tree.
BASE_BLOBS = {
    'Data/ExceptionList.fec_2017327-0730/0/fecswap': '2cca04a8a90e9dacf482d9fbc3d09998054a05d7',
    'Data/ExceptionList.fec_2017327-0730/0/installer.txt': '75750feb9af3f397343dee44b02e03be6046a15a',
    'Data/ExceptionList.fec_2017327-0730/0/modkit_install.sh': 'd5b27e0223ee1f64f32d123f014d1e39b589157b',
    'Data/ExceptionList.fec_2017327-0730/0/modkit_persist.sh': 'c6cbb21fd2b7a31a84c15e3bd775d1d9b2c8a4f7',
    'Data/ExceptionList.fec_2017327-0730/0/servicemgrmibhigh.sh': '10344fcc11c93b209a0674f8f9a8b3aa1a4ab43f',
    'Data/ExceptionList.fec_2017327-0730/0/splashscreen.jpg': '9574e9102eb35a1fab87e144c079f734d6923716',
    'Data/MMX2P_POSTSCRIPT.script_2021623-0210/0/installer.txt': 'f78b202797017de75e71dee320271122c291e7b7',
    'Data/MMX2P_POSTSCRIPT.script_2021623-0210/0/modkit.sh': '2f3ab2fff1f9c88e72d165565cb0bc3f9833d4a8',
    'Meta/ExceptionList/9999.0.0.mnf': '6f2e64f17c5e1ff2bb3d4cc7697f60a267b382b6',
    'Meta/ExceptionList/fec/9999.0.0.mnf': 'f63fdf8d830388744d7929a56adda75d5711d772',
    'Meta/MMX2P_POSTSCRIPT/1.0.0.mnf': '3a30a6b98489b2b10cdcd19f20c7453dd3306a5f',
    'Meta/MMX2P_POSTSCRIPT/script/1.0.0.mnf': '8593ce70e7333b6fc36158a6502e3b88b34b8ace',
    'Meta/auto.mnf': '3fce119d2ff43c98ec1e47da23cc80284ce2b89e',
    'Meta/auto.mnf.cks': '312677f828accc8a03cb72fe8a2c227283423624',
    'Meta/auto.mnf_cks_S.sig': '592ce3fa7ff7095888ac0f547279976b8e047762',
}


def validate_key(path):
    fields = path.read_text(encoding='utf-8-sig').split()
    if len(fields) not in (2, 3) or fields[0] != 'ssh-rsa':
        raise ValueError('Provide one OpenSSH RSA PUBLIC .pub key, not a private key.')
    raw = base64.b64decode(fields[1], validate=True)
    offset = 0
    parts = []
    for _ in range(3):
        if offset + 4 > len(raw):
            raise ValueError('Truncated RSA key')
        size = struct.unpack_from('>I', raw, offset)[0]
        offset += 4
        if not size or offset + size > len(raw):
            raise ValueError('Invalid RSA key field')
        parts.append(raw[offset:offset + size])
        offset += size
    if offset != len(raw) or parts[0] != b'ssh-rsa':
        raise ValueError('Invalid RSA wire format')
    if any(p[0] & 0x80 or (len(p) > 1 and p[0] == 0 and not p[1] & 0x80) for p in parts[1:]):
        raise ValueError('Invalid RSA positive mpint')
    exponent, modulus = (int.from_bytes(p, 'big') for p in parts[1:])
    if exponent < 3 or exponent % 2 == 0 or modulus % 2 == 0 or modulus.bit_length() < 2048:
        raise ValueError('Invalid RSA key or fewer than 2048 bits')
    fingerprint = 'SHA256:' + base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip('=')
    key = f'ssh-rsa {fields[1]} mh2p-dev-p2873\n'.encode('ascii')
    return key, fingerprint


def build(base, public_key, output):
    key, fingerprint = validate_key(public_key)
    if output.exists():
        raise ValueError('Output exists; use a new filename to preserve the earlier package.')
    actual = {p.relative_to(base).as_posix() for folder in ('Data', 'Meta')
              for p in (base / folder).rglob('*') if p.is_file()}
    if actual != set(BASE_BLOBS):
        raise ValueError('Unexpected or missing Data/Meta files in the ModKit base')
    files = {}
    for name, expected in BASE_BLOBS.items():
        path = base / name
        if path.is_symlink():
            raise ValueError(f'Symlink in base: {name}')
        data = path.read_bytes()
        blob = hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()
        if blob != expected:
            raise ValueError(f'ModKit base does not match fixed commit: {name}')
        files[name] = data
    license_path = base / 'LICENSE.md'
    license_data = license_path.read_bytes()
    if hashlib.sha1(b'blob ' + str(len(license_data)).encode() + b'\0' + license_data).hexdigest() != 'cbe5ad1670406e4402217edfb82d2c56af7e8631':
        raise ValueError('ModKit license does not match fixed commit')
    files['LICENSE-ModKit.md'] = license_data
    for path in sorted((HERE / 'MH2pDevSSH').rglob('*')):
        if path.is_file():
            if path.is_symlink() or path.suffix not in ('.sh', ''):
                raise ValueError(f'Unexpected module template: {path}')
            files['Mods/' + path.relative_to(HERE).as_posix()] = path.read_bytes()
    files['Mods/MH2pDevSSH/Update/authorized_keys'] = key
    files['Logs/README.txt'] = b'Keep this directory. ModKit installation logs are saved here.\n'
    files['SSH-FIRST-USE.md'] = (HERE / 'README.md').read_bytes()
    manifest = {
        'target': 'MH2p_AS_AUG35_P2873', 'base_commit': COMMIT,
        'public_key_fingerprint': fingerprint,
        'vehicle_validated': False,
        'sha256': {n: hashlib.sha256(d).hexdigest() for n, d in files.items()},
    }
    files['SSH-PACKAGE.json'] = (json.dumps(manifest, indent=2) + '\n').encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, 'x', zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    with zipfile.ZipFile(output) as archive:
        if archive.testzip() is not None:
            raise ValueError('ZIP CRC verification failed')
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', type=Path, required=True)
    parser.add_argument('--public-key', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        manifest = build(args.base, args.public_key, args.output)
    except (ValueError, OSError) as exc:
        parser.exit(1, f'FAILED: {exc}\n')
    print(f'Package: {args.output}\nPublic key: {manifest["public_key_fingerprint"]}')
    print('Host checks complete; QNX compatibility and vehicle installation remain unverified.')


if __name__ == '__main__':
    main()
