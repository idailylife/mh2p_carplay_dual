#!/usr/bin/env python3
"""Reject unexpected dependencies/imports/exports in the ARM candidate."""
import argparse
from elftools.elf.elffile import ELFFile


def verify(path):
    with open(path, 'rb') as stream:
        elf = ELFFile(stream)
        if (elf.elfclass, elf.little_endian, elf['e_machine'], elf['e_type']) != (32, True, 'EM_ARM', 'ET_DYN'):
            raise ValueError('Expected ARM little-endian ELF32 shared object')
        if elf['e_flags'] >> 24 != 5 or elf['e_flags'] & 0x400:
            raise ValueError('Expected EABI5 without hard-float ABI')
        dynamic = list(elf.get_section_by_name('.dynamic').iter_tags())
        if [t.needed for t in dynamic if t.entry.d_tag == 'DT_NEEDED'] != ['libc.so.3']:
            raise ValueError('Unexpected dynamic dependency')
        if any(t.entry.d_tag in ('DT_TEXTREL', 'DT_RPATH', 'DT_RUNPATH') or
               (t.entry.d_tag == 'DT_FLAGS' and t.entry.d_val & 4) for t in dynamic):
            raise ValueError('Text relocations or embedded search path')
        if not elf.get_section_by_name('.hash'):
            raise ValueError('Missing SYSV symbol hash')
        if any(s['p_type'] == 'PT_LOAD' and s['p_flags'] & 3 == 3 for s in elf.iter_segments()):
            raise ValueError('Writable executable segment')
        symbols = [s for s in elf.get_section_by_name('.dynsym').iter_symbols() if s.name]
        imports = {s.name for s in symbols if s['st_shndx'] == 'SHN_UNDEF'}
        exports = {s.name for s in symbols if s['st_shndx'] != 'SHN_UNDEF'}
        if imports != {'dlsym', 'dlopen', 'getenv', '__get_errno_ptr', 'write', 'open', 'access'}:
            raise ValueError(f'Unexpected imports: {imports}')
        if exports != {'AirPlayCopyServerInfo', 'AirPlayReceiverSessionSetup'}:
            raise ValueError(f'Unexpected exports: {exports}')
    print('PASS: ARM EABI5, soft float, libc.so.3 only, expected imports/export, no W+X or text relocations')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('elf')
    verify(parser.parse_args().elf)
