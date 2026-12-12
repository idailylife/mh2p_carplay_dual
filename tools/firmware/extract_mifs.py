#!/usr/bin/env python3
"""Extract the P2873 LZ4_ multi-IFS restore container, without executing it.

Observed layout: 8 KiB header, 2 MiB maximum decoded blocks, zero-terminated
compressed-size table at +8; compressed blocks aligned to 512 bytes. Output
contains concatenated imagefs images with independent additive checksums.
Use app/img_restore/main_stage2.ifs.lzo despite its suffix: main_stage2.img
is only the NOR prefix and cannot supply all blocks. Requires host liblz4.
IFS structure reference: QNX sys/image.h (also documented by qnxprobe 1.29).
"""
import argparse
import ctypes
import ctypes.util
import hashlib
import json
import struct
from pathlib import Path, PurePosixPath


def decode_container(raw):
    if raw[:4] != b'LZ4_' or len(raw) < 8192:
        raise ValueError('expected LZ4_ container')
    capacity = struct.unpack_from('<I', raw, 4)[0]
    if capacity != 2097152:
        raise ValueError('unverified decoded block size')
    sizes = []
    for pos in range(8, 8192, 4):
        size = struct.unpack_from('<I', raw, pos)[0]
        if not size:
            break
        sizes.append(size)
    else:
        raise ValueError('unterminated block table')
    lib = ctypes.CDLL(ctypes.util.find_library('lz4') or 'liblz4.so.1')
    lib.LZ4_decompress_safe.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    lib.LZ4_decompress_safe.restype = ctypes.c_int
    dst = ctypes.create_string_buffer(capacity)
    pos, blocks = 8192, []
    for i, size in enumerate(sizes):
        if size > capacity + capacity // 255 + 16 or pos + size > len(raw):
            raise ValueError(f'block {i} exceeds container; use full img_restore copy')
        result = lib.LZ4_decompress_safe(raw[pos:pos + size], dst, size, capacity)
        if result <= 0:
            raise ValueError(f'LZ4 block {i} failed: {result}')
        blocks.append(dst.raw[:result])
        pos += (size + 511) // 512 * 512
    if pos != len(raw):
        raise ValueError(f'unaccounted container bytes: {len(raw) - pos}')
    return b''.join(blocks), sizes


def safe_path(name):
    path = PurePosixPath(name)
    if not name or path.is_absolute() or '..' in path.parts or '\\' in name:
        raise ValueError(f'unsafe IFS path: {name!r}')
    return path


def extract_images(decoded, output):
    pos, images = 0, []
    while pos < len(decoded):
        if decoded[pos:pos + 8] != b'imagefs\x04':
            raise ValueError(f'unverified image header at {pos:#x}')
        size, dir_end, dir_pos = struct.unpack_from('<III', decoded, pos + 8)
        if not 92 <= dir_pos <= dir_end <= size or size % 4 or pos + size > len(decoded):
            raise ValueError('invalid image size/directory bounds')
        img = decoded[pos:pos + size]
        if sum(x[0] for x in struct.iter_unpack('<I', img)) & 0xFFFFFFFF:
            raise ValueError(f'IFS checksum mismatch at {pos:#x}')
        records, seen = [], set()
        while dir_pos + 24 <= dir_end:
            length = struct.unpack_from('<H', img, dir_pos)[0]
            if length == 0:
                break
            if length < 24 or dir_pos + length > dir_end:
                raise ValueError('invalid directory record')
            record = img[dir_pos:dir_pos + length]
            dir_pos += length
            inode, mode = struct.unpack_from('<II', record, 4)
            if not inode:
                continue
            kind = mode & 0xF000
            name_offset = 32 if kind == 0x8000 else 28 if kind == 0xA000 else 24 if kind == 0x4000 else 32
            name = record[name_offset:].split(b'\0')[0].decode('utf-8')
            if not name and kind == 0x4000:
                continue
            path = safe_path(name)
            duplicate = name in seen
            seen.add(name)
            entry = dict(path=name, inode=inode, mode=oct(mode))
            if kind == 0x8000:
                offset, file_size = struct.unpack_from('<II', record, 24)
                if offset < dir_end or offset + file_size > size:
                    raise ValueError('file outside image data')
                data = img[offset:offset + file_size]
                target = output / str(len(images)) / path
                if duplicate:
                    target = output / '_duplicates' / str(len(images)) / str(inode) / path
                    entry['duplicate_path'] = True
                entry['output_path'] = str(target.relative_to(output))
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open('xb') as f:
                    f.write(data)
                entry.update(offset=offset, size=file_size, sha256=hashlib.sha256(data).hexdigest())
            elif kind == 0xA000:
                offset, link_size = struct.unpack_from('<HH', record, 24)
                if 28 + offset + link_size > length:
                    raise ValueError('link outside record')
                entry['symlink'] = record[28 + offset:28 + offset + link_size].decode('utf-8').rstrip('\0')
            records.append(entry)
        images.append(dict(offset=pos, size=size, checksum='verified', entries=records))
        pos += size
    return images


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('image', type=Path)
    ap.add_argument('--output', type=Path, required=True)
    ap.add_argument('--manifest', type=Path, required=True)
    args = ap.parse_args()
    raw = args.image.read_bytes()
    decoded, sizes = decode_container(raw)
    args.output.mkdir(parents=True, exist_ok=False)
    images = extract_images(decoded, args.output)
    result = dict(image=str(args.image), sha256=hashlib.sha256(raw).hexdigest(),
                  compressed_sizes=sizes, decoded_size=len(decoded), images=images)
    args.manifest.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n')
    print(json.dumps(dict(blocks=len(sizes), decoded_size=len(decoded), images=len(images),
                         files=sum('sha256' in r for i in images for r in i['entries']))))


if __name__ == '__main__':
    main()
