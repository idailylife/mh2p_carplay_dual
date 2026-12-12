#!/usr/bin/env python3
"""Record measured P2873 symbols/relocations without executing firmware code.

This is an offline evidence inventory, not runtime C prototypes or a patch.
Requires pyelftools. Rejects binaries other than the verified live baseline.
"""
import argparse
import hashlib
import json
from pathlib import Path
from elftools.elf.elffile import ELFFile

IDENTITIES = {
    'airplay': (1024064, '9047820a1ab598adf1461b9cb41cf1852529566b3c395a57df43f3c1cf676188'),
    'dio': (958480, 'ee612ef89d3fe6f92127aa52cfbdd62edb3dd4b0079390a8782b2b6798f2ab23'),
}
SELECTED = {
    'AirPlayCopyServerInfo', 'AirPlayReceiverServerPlatformCopyProperty',
    'AirPlayReceiverSessionSetup', 'AirPlayReceiverSessionStart',
    'AirPlayReceiverSessionTearDown', 'AirPlayReceiverSessionPlatformControl',
    'AirPlayReceiverSessionSetSecurityInfo', 'AirPlay_DeriveAESKeySHA512ForScreen',
    'ServerSocketOpen', 'SocketAccept', 'NetSocket_CreateWithNative', 'NetSocket_Delete',
    'ScreenStreamCreate', 'ScreenStreamStart', 'ScreenStreamProcessData',
    '_ZN7airplay18CQNXScreenRenderDM6createEj',
    '_ZN7airplay18CQNXScreenRenderDM13configDisplayEv',
    '_ZN7airplay17CNvMediaVideoImpl10initializeERPFvvEj',
    '_ZN3dio11CDIOManager28s_serverCopyPropertyCallbackEP28AirPlayReceiverServerPrivateP9CFLStringPKvPiPv',
}


def inspect(path, role):
    data = path.read_bytes()
    size, expected = IDENTITIES[role]
    digest = hashlib.sha256(data).hexdigest()
    if len(data) != size or digest != expected:
        raise ValueError(f'{role}: binary does not match verified P2873 baseline')
    with path.open('rb') as stream:
        elf = ELFFile(stream)
        if elf['e_machine'] != 'EM_ARM' or not elf.little_endian or elf.elfclass != 32:
            raise ValueError('Expected ARM little-endian ELF32')
        segments = [s for s in elf.iter_segments() if s['p_type'] == 'PT_LOAD']
        symbols = {}
        for sym in elf.get_section_by_name('.dynsym').iter_symbols():
            name = sym.name
            if name not in SELECTED and not name.startswith('AirPlayReceiverSessionScreen_'):
                continue
            if sym['st_shndx'] == 'SHN_UNDEF':
                continue
            value, length = sym['st_value'], sym['st_size']
            address = value & ~1
            body = None
            for segment in segments:
                base = segment['p_vaddr']
                if base <= address and address + length <= base + segment['p_filesz']:
                    body = segment.data()[address - base:address - base + length]
                    break
            if not length or body is None:
                raise ValueError(f'Invalid function extent: {name}')
            symbols[name] = dict(symbol_value=hex(value), code_va=hex(address),
                                 thumb=bool(value & 1), size=length,
                                 body_sha256=hashlib.sha256(body).hexdigest(),
                                 first_16_bytes=body[:16].hex(), relocations=[])
        for section in elf.iter_sections():
            if section['sh_type'] not in ('SHT_REL', 'SHT_RELA'):
                continue
            table = elf.get_section(section['sh_link'])
            for relocation in section.iter_relocations():
                name = table.get_symbol(relocation['r_info_sym']).name
                if name in symbols:
                    symbols[name]['relocations'].append(dict(
                        section=section.name, slot_va=hex(relocation['r_offset']),
                        arm_type=relocation['r_info_type']))
        return dict(path=str(path), size=size, sha256=digest,
                    symbols=symbols, prototype_status='not inferred by this tool')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--airplay', type=Path, required=True)
    parser.add_argument('--dio', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = dict(target='MH2p_AS_AUG35_P2873', scope='offline symbols and relocations only',
                  runtime_validated=False, files={
                      'airplay': inspect(args.airplay, 'airplay'),
                      'dio': inspect(args.dio, 'dio')})
    with args.output.open('x') as output:
        json.dump(result, output, indent=2)
        output.write('\n')
    print('Verified both file identities; recorded',
          sum(len(f['symbols']) for f in result['files'].values()), 'functions')


if __name__ == '__main__':
    main()
