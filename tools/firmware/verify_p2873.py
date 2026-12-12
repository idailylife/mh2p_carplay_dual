#!/usr/bin/env python3
"""Reproduce P2873 extraction integrity and patch class-structure comparisons.

Run after extraction, from the repository root. Writes only data/analysis.
The input ZIP is optional; --source-zip also verifies the documented SHA-256.
"""
import argparse
import hashlib
import json
import struct
import zipfile
from pathlib import Path
from inspect_jar import inspect_class
from extract_qnx6 import crc32_be


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def elf_bounds(path):
    raw = path.read_bytes()
    if raw[:6] != b'\x7fELF\x01\x01':
        raise ValueError(f'non ELF32 little-endian: {path}')
    header = struct.unpack_from('<HHIIIIIHHHHHH', raw, 16)
    phoff, shoff, phsize, phnum, shsize, shnum = header[4], header[5], header[8], header[9], header[10], header[11]
    if phoff + phsize*phnum > len(raw) or shoff + shsize*shnum > len(raw):
        raise ValueError(f'ELF table bounds: {path}')
    for i in range(phnum):
        kind, off, _, _, filesz, memsz, _, _ = struct.unpack_from('<8I',raw,phoff+i*phsize)
        if off+filesz > len(raw) or (kind==1 and filesz>memsz):
            raise ValueError(f'ELF segment bounds: {path}')
    for i in range(shnum):
        _, kind, _, _, off, size, _, _, _, _ = struct.unpack_from('<10I',raw,shoff+i*shsize)
        if kind!=8 and off+size>len(raw):
            raise ValueError(f'ELF section bounds: {path}')


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--source-zip',type=Path)
    args=ap.parse_args()
    result={'images':{},'jars':[],'elf_count':0,'patch_comparisons':[]}
    if args.source_zip:
        h=digest(args.source_zip)
        if h!='a7342dc471e23fcdede2293fa486224916f67635a40d9f3707656db910e4cc69':
            raise ValueError('source ZIP differs from documented baseline')
        result['source_zip_sha256']=h
    for name in ['app.img','main_stage2.img','efs-system.img']:
        path=next(Path('data/package/Data').rglob(name))
        info={'sha256':digest(path),'size':path.stat().st_size}
        installer=path.with_name('installer.txt')
        if installer.exists():
            meta=json.loads(installer.read_text())
            if name=='main_stage2.img':meta=meta['mifs-stage2']
            if 'CheckSum' not in meta:
                meta=next(v for v in meta.values() if isinstance(v,dict) and 'CheckSum' in v)
            with path.open('rb') as f:
                for i,expected in enumerate(meta['CheckSum']):
                    if hashlib.sha1(f.read(meta['CheckSumSize'])).hexdigest()!=expected:
                        raise ValueError(f'{name}: block {i} checksum')
                if f.read(1):raise ValueError('unverified image tail')
            info['sha1_blocks_verified']=len(meta['CheckSum'])
        if name=='app.img':
            with path.open('rb') as f:
                f.seek(8192);primary=f.read(512)
                f.seek(path.stat().st_size-4096);backup=f.read(512)
            if primary!=backup or crc32_be(primary[8:])!=struct.unpack_from('<I',primary,4)[0]:
                raise ValueError('superblock copies/CRC')
            info['superblocks']='identical, CRC verified; 0x2000 and 0x7ffef000'
        result['images'][name]=info
    full=Path('data/extracted/app/img_restore/main_stage2.ifs.lzo')
    nor=next(Path('data/package/Data').rglob('main_stage2.img'))
    with full.open('rb') as f:
        if f.read(nor.stat().st_size)!=nor.read_bytes():raise ValueError('NOR/full mismatch')
    result['restore_sha256']=digest(full)
    for root in ['app','mifs-full','efs-system']:
        for p in (Path('data/extracted')/root).rglob('*'):
            if not p.is_file():continue
            with p.open('rb') as f:magic=f.read(4)
            if magic==b'\x7fELF':
                elf_bounds(p);result['elf_count']+=1
            if p.suffix=='.jar':
                with zipfile.ZipFile(p) as z:
                    if z.testzip():raise ValueError(f'JAR CRC: {p}')
                    result['jars'].append({'path':str(p),'entries':len(z.infolist()),'crc':'verified'})
    with zipfile.ZipFile('data/extracted/app/eso/hmi/lsd/lsd.jar') as baseline:
        for patch in ['NaviCompass.jar','fc-full-AUG35.jar']:
            with zipfile.ZipFile(Path('data/reference')/patch) as z:
                for name in z.namelist():
                    if not name.endswith('.class'):continue
                    item={'patch':patch,'class':name}
                    if name not in baseline.namelist():item['missing_baseline']=True
                    else:
                        old,new=inspect_class(baseline.read(name)),inspect_class(z.read(name))
                        item.update(baseline_sha256=old['sha256'],patch_sha256=new['sha256'])
                        item['structure_equal']=all(old[k]==new[k] for k in ['superclass','interfaces','access_flags','fields'])
                        signature=lambda c:[(m['name'],m['descriptor'],m['access_flags']) for m in c['methods']]
                        item['method_signatures_equal']=signature(old)==signature(new)
                        previous={(m['name'],m['descriptor']):m for m in old['methods']}
                        item['changed_methods']=[m['name']+m['descriptor'] for m in new['methods'] if m.get('code_sha256')!=previous.get((m['name'],m['descriptor']),{}).get('code_sha256')]
                        if name.endswith('/AppState.class'):
                            item['getters']={label:[m for m in obj['methods'] if m['name'] in ['getAppStateID','getOwner']] for label,obj in [('baseline',old),('patch',new)]}
                    result['patch_comparisons'].append(item)
    Path('data/analysis/verification.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'images':result['images'],'jars':len(result['jars']),'elf_count':result['elf_count'],
                      'patch_classes':len(result['patch_comparisons'])},indent=2))


if __name__=='__main__':main()
