#!/usr/bin/env python3
"""Strict, read-only QNX6 image reader for the inspected P2873 layout.

Structure references: Linux include/linux/qnx6_fs.h, fs/qnx6/{inode,dir}.c;
cross-checked against qnxprobe 1.29 and the P2873 image. Data start is explicit
in BYTES: do not truncate the boot/superblock offsets separately into blocks.
No firmware code is executed. Symlinks are recorded, never created/followed.
Unmapped blocks in live file data are errors, not silently zero-filled holes.
"""
import argparse
import hashlib
import json
import stat
import struct
from pathlib import Path


def crc32_be(data):
    crc = 0
    for byte in data:
        crc ^= byte << 24
        for _ in range(8):
            crc = ((crc << 1) ^ (0x04C11DB7 if crc & 0x80000000 else 0)) & 0xFFFFFFFF
    return crc


class QNX6:
    def __init__(self, stream, *, sb_offset=0x2000, data_offset=0x4000):
        self.stream = stream
        stream.seek(0, 2)
        self.length = stream.tell()
        self.data_offset = data_offset
        raw = self.read(sb_offset, 512)
        if struct.unpack_from('<I', raw)[0] != 0x68191122:
            raise ValueError('not a little-endian QNX6 superblock')
        if struct.unpack_from('<I', raw, 4)[0] != crc32_be(raw[8:]):
            raise ValueError('superblock CRC mismatch')
        self.bs, self.num_inodes, _, self.num_blocks = struct.unpack_from('<4I', raw, 48)
        if not 512 <= self.bs <= 65536 or self.bs & (self.bs - 1):
            raise ValueError('invalid block size')
        if data_offset < 0 or data_offset + self.num_blocks * self.bs > self.length:
            raise ValueError('data region exceeds image')
        self.inodes = self.root_node(raw, 72)
        self.longnames = self.root_node(raw, 232)
        self.info = dict(sb_offset=sb_offset, data_offset=data_offset,
                         block_size=self.bs, num_blocks=self.num_blocks,
                         num_inodes=self.num_inodes,
                         serial=struct.unpack_from('<Q', raw, 8)[0],
                         superblock_crc='verified')

    def read(self, offset, size):
        if offset < 0 or size < 0 or offset + size > self.length:
            raise ValueError(f'out-of-image read {offset:#x}+{size:#x}')
        self.stream.seek(offset)
        data = self.stream.read(size)
        if len(data) != size:
            raise ValueError('short read')
        return data

    @staticmethod
    def root_node(raw, offset):
        return dict(size=struct.unpack_from('<Q', raw, offset)[0],
                    ptr=struct.unpack_from('<16I', raw, offset + 8),
                    levels=raw[offset + 72])

    def block(self, pointer):
        if not 0 <= pointer < self.num_blocks:
            raise ValueError(f'invalid block pointer {pointer:#x}')
        return self.read(self.data_offset + pointer * self.bs, self.bs)

    def tree_block(self, node, logical):
        levels = node['levels']
        if not 0 <= levels <= 5 or logical < 0:
            raise ValueError('invalid tree depth/logical block')
        fanout = self.bs // 4
        span = fanout ** levels
        slot, rest = divmod(logical, span)
        if slot >= 16:
            raise ValueError('logical block exceeds tree capacity')
        pointer = node['ptr'][slot]
        for _ in range(levels):
            block = self.block(pointer)
            span //= fanout
            slot, rest = divmod(rest, span)
            pointer = struct.unpack_from('<I', block, slot * 4)[0]
        return self.block(pointer)

    def chunks(self, node):
        if node['size'] > self.length:
            raise ValueError('file size exceeds image')
        for offset in range(0, node['size'], self.bs):
            yield self.tree_block(node, offset // self.bs)[:min(self.bs, node['size'] - offset)]

    def inode(self, number):
        if not 1 <= number <= self.num_inodes:
            raise ValueError(f'invalid inode {number}')
        offset = (number - 1) * 128
        if offset + 128 > self.inodes['size']:
            raise ValueError('inode exceeds inode tree')
        block = self.tree_block(self.inodes, offset // self.bs)
        raw = block[offset % self.bs:offset % self.bs + 128]
        return dict(size=struct.unpack_from('<Q', raw)[0],
                    mode=struct.unpack_from('<H', raw, 32)[0],
                    ptr=struct.unpack_from('<16I', raw, 36), levels=raw[100])

    def entries(self, node):
        if not stat.S_ISDIR(node['mode']) or node['size'] % 32:
            raise ValueError('invalid directory inode')
        seen = set()
        for block in self.chunks(node):
            for offset in range(0, len(block), 32):
                number, size = struct.unpack_from('<IB', block, offset)
                if not number or not size:
                    continue
                if size == 255:
                    logical = struct.unpack_from('<I', block, offset + 8)[0]
                    if logical * self.bs >= self.longnames['size']:
                        raise ValueError('long name exceeds tree')
                    raw = self.tree_block(self.longnames, logical)
                    size = struct.unpack_from('<H', raw)[0]
                    if not 1 <= size <= 510:
                        raise ValueError('invalid long name length')
                    name = raw[2:2 + size].decode('utf-8')
                elif size <= 27:
                    name = block[offset + 5:offset + 5 + size].decode('utf-8')
                else:
                    raise ValueError('invalid short name length')
                if name in ('.', '..'):
                    continue
                if not name or '/' in name or '\\' in name or '\x00' in name or name in seen:
                    raise ValueError(f'unsafe/duplicate directory name {name!r}')
                seen.add(name)
                yield name, number

    def walk(self, number=1, path='', ancestors=frozenset()):
        if number in ancestors:
            raise ValueError('directory cycle')
        node = self.inode(number)
        if not path and not stat.S_ISDIR(node['mode']):
            raise ValueError('root inode is not a directory; check data offset')
        yield path, number, node
        if stat.S_ISDIR(node['mode']):
            for name, child in self.entries(node):
                yield from self.walk(child, f'{path}/{name}'.lstrip('/'), ancestors | {number})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('--sb-offset', type=lambda x: int(x, 0), default=0x2000)
    parser.add_argument('--data-offset', type=lambda x: int(x, 0), default=0x4000)
    parser.add_argument('--output', type=Path, help='new directory; omit for listing only')
    parser.add_argument('--manifest', type=Path, required=True)
    args = parser.parse_args()
    if args.output:
        args.output.mkdir(parents=True, exist_ok=False)
    with args.image.open('rb') as stream:
        fs = QNX6(stream, sb_offset=args.sb_offset, data_offset=args.data_offset)
        records = []
        for path, number, node in fs.walk():
            item = dict(path=path, inode=number, mode=oct(node['mode']),
                        size=node['size'], levels=node['levels'])
            if stat.S_ISLNK(node['mode']):
                item['symlink'] = b''.join(fs.chunks(node)).decode('utf-8')
            elif args.output and path:
                target = args.output / path
                if stat.S_ISDIR(node['mode']):
                    target.mkdir()
                elif stat.S_ISREG(node['mode']):
                    digest = hashlib.sha256()
                    with target.open('xb') as output:
                        for chunk in fs.chunks(node):
                            output.write(chunk)
                            digest.update(chunk)
                    item['sha256'] = digest.hexdigest()
                else:
                    item['skipped_special'] = True
            records.append(item)
        result = dict(image=str(args.image), layout=fs.info, entries=records)
        args.manifest.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n')
        print(json.dumps(dict(layout=fs.info, entries=len(records),
                              extracted=sum('sha256' in r for r in records))))


if __name__ == '__main__':
    main()
