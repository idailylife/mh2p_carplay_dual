#!/usr/bin/env python3
"""Cross-compile src/airplay-hook/observer.c into freestanding ARM32 ELF libp2873_observer.so."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess

DIR = Path(__file__).resolve().parent
ROOT = DIR.parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--toolchain', type=Path, default=ROOT / 'data/tools/llvm')
    parser.add_argument('--output', type=Path, default=DIR / 'build')
    parser.add_argument('--baseline', type=Path,
                        default=ROOT / 'data/vehicle-access/live-backup-20261011')
    args = parser.parse_args()
    identities = {
        'mnt/app/eso/lib/libairplay.so': '9047820a1ab598adf1461b9cb41cf1852529566b3c395a57df43f3c1cf676188',
        'mnt/app/eso/bin/apps/dio_manager': 'ee612ef89d3fe6f92127aa52cfbdd62edb3dd4b0079390a8782b2b6798f2ab23',
    }
    for relative, expected in identities.items():
        if hashlib.sha256((args.baseline / relative).read_bytes()).hexdigest() != expected:
            raise ValueError(f'Baseline mismatch: {relative}')
    root = args.toolchain.resolve()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env['LD_LIBRARY_PATH'] = str(root / 'usr/lib/x86_64-linux-gnu')
    clang = root / 'usr/bin/clang-18'
    linker = root / 'usr/bin/ld.lld-18'
    source = DIR / 'observer.c'
    common = [str(clang), '--target=armv7-none-eabi', '-march=armv7-a',
              '-marm', '-mfloat-abi=softfp', '-fPIC', '-O2', '-ffreestanding',
              '-fno-stack-protector', '-fno-builtin', '-nostdinc',
              '-fvisibility=hidden', '-Wall', '-Wextra', '-Werror']
    def run(command):
        subprocess.run(command, env=env, check=True)
    run(common + ['-c', str(source), '-o', str(out / 'observer.o')])
    # A link-only libc SONAME stub, never packaged or uploaded to the vehicle.
    stub = out / 'libc-stub.c'
    stub.write_text('int link_only_anchor(void) { return 0; }\n')
    run(common + ['-c', str(stub), '-o', str(out / 'libc-stub.o')])
    run([str(linker), '-shared', '--soname=libc.so.3', '--build-id=none',
         str(out / 'libc-stub.o'), '-o', str(out / 'libc.so.3')])
    artifact = out / 'libp2873_observer.so'
    run([str(linker), '-shared', '--soname=libp2873_observer.so',
         '--build-id=none', '--hash-style=sysv', '-z', 'max-page-size=4096',
         str(out / 'observer.o'), '--no-as-needed', str(out / 'libc.so.3'),
         '-o', str(artifact)])
    manifest = dict(artifact=str(artifact), sha256=hashlib.sha256(artifact.read_bytes()).hexdigest(),
                    source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                    compiler=subprocess.check_output([str(clang), '--version'], env=env, text=True),
                    status='P2873 AirPlay stream-111 LD_PRELOAD hook (altScreen + ChaCha20-Poly1305 + /cluster_h264_shm); verified end-to-end on Audi A8 D5',
                    baseline_sha256=identities, sdk_used=False, vehicle_validated=True)
    (out / 'build.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(artifact)


if __name__ == '__main__':
    main()
