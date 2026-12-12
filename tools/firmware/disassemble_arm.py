#!/usr/bin/env python3
"""Dump named ARM/Thumb ELF functions; annotate resolved PLT calls/literals.

Requires capstone and pyelftools. Addresses are ELF virtual addresses. Literal
annotations show raw words, not inferred types. Never loads target libraries.
"""
import argparse
import re
import struct
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM, CS_MODE_THUMB
from capstone.arm import ARM_OP_IMM, ARM_OP_MEM, ARM_REG_PC, ARM_REG_IP
from elftools.elf.elffile import ELFFile


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('elf')
    ap.add_argument('pattern', help='regular expression matching function names')
    ap.add_argument('--start', type=lambda x:int(x,0), help='explicit Thumb code VA')
    ap.add_argument('--size', type=lambda x:int(x,0), default=256)
    args = ap.parse_args()
    with open(args.elf, 'rb') as f:
        elf = ELFFile(f)
        if elf['e_machine'] != 'EM_ARM' or not elf.little_endian:
            raise ValueError('expected little-endian ARM ELF')
        segments = [(s['p_vaddr'], s.data()) for s in elf.iter_segments() if s['p_type'] == 'PT_LOAD']
        def read(addr, size):
            for base, data in segments:
                if base <= addr and addr + size <= base + len(data):
                    return data[addr-base:addr-base+size]
            return b''
        syms = list(elf.get_section_by_name('.dynsym').iter_symbols())
        names = {s['st_value'] & ~1: s.name for s in syms if s['st_shndx'] != 'SHN_UNDEF'}
        reloc = elf.get_section_by_name('.rel.plt')
        got = {r['r_offset']: syms[r['r_info_sym']].name for r in reloc.iter_relocations()} if reloc else {}
        arm = Cs(CS_ARCH_ARM, CS_MODE_ARM); arm.detail = True
        plt = elf.get_section_by_name('.plt')
        if plt:
            arm.skipdata = True
            ins = list(arm.disasm(plt.data(), plt['sh_addr']))
            for i in range(len(ins)-2):
                a,b,c = ins[i:i+3]
                if (a.mnemonic == 'add' and a.op_str.startswith('ip, pc, #') and
                    b.mnemonic == 'add' and b.op_str.startswith('ip, ip, #') and
                    c.mnemonic == 'ldr' and c.op_str.startswith('pc, [ip')):
                    def immediate(ins):
                        value = ins.operands[2].imm
                        if len(ins.operands) == 4:
                            rotation = ins.operands[3].imm
                            value = ((value >> rotation) | (value << (32-rotation))) & 0xFFFFFFFF if rotation else value
                        return value
                    addr = a.address + 8 + immediate(a) + immediate(b) + c.operands[1].mem.disp
                    if addr in got:
                        names[a.address] = got[addr] + '@plt'
                        if read(a.address-4,4) == b'\x78\x47\xc0\x46':
                            names[a.address-4] = got[addr] + '@thumb-plt'
        if args.start is not None:
            syms = [dict(st_value=args.start | 1, st_size=args.size,
                         st_info=dict(type='STT_FUNC'), name='explicit_range')]
        for sym in sorted(syms, key=lambda s:s['st_value']):
            name = sym['name'] if isinstance(sym, dict) else sym.name
            if sym['st_info']['type'] != 'STT_FUNC' or not sym['st_size'] or not re.search(args.pattern, name):
                continue
            start = sym['st_value'] & ~1
            engine = Cs(CS_ARCH_ARM, CS_MODE_THUMB if sym['st_value'] & 1 else CS_MODE_ARM)
            engine.detail = True
            engine.skipdata = True
            print(f'\n{name} VA={start:#x} size={sym["st_size"]:#x}')
            for ins in engine.disasm(read(start, sym['st_size']), start):
                notes = []
                if not ins.id:
                    print(f'{ins.address:08x}: {ins.bytes.hex():10} .data {ins.op_str}')
                    continue
                if ins.mnemonic.startswith(('b','cb')):
                    for op in ins.operands:
                        if op.type == ARM_OP_IMM and (op.imm & ~1) in names:
                            notes.append(names[op.imm & ~1])
                for op in ins.operands:
                    if op.type == ARM_OP_MEM and op.mem.base == ARM_REG_PC:
                        pc = (ins.address + 4) & ~3 if sym['st_value'] & 1 else ins.address + 8
                        addr = pc + op.mem.disp
                        raw = read(addr,4)
                        if len(raw)==4:
                            value=struct.unpack('<I',raw)[0]
                            notes.append(f'[{addr:#x}]={value:#x}')
                print(f'{ins.address:08x}: {ins.bytes.hex():10} {ins.mnemonic:9} {ins.op_str}' + (' ; '+', '.join(notes) if notes else ''))


if __name__ == '__main__':
    main()
