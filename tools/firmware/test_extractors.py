"""Small synthetic filesystem fixtures test corruption handling and addressing."""
import io
import struct
import tempfile
import unittest
from pathlib import Path

from extract_qnx6 import QNX6, crc32_be
from extract_mifs import decode_container, extract_images


def qnx_fixture():
    bs, start = 16384, 16384
    image = bytearray(start + bs * 8)
    sb = bytearray(512)
    struct.pack_into('<I', sb, 0, 0x68191122)
    struct.pack_into('<4I', sb, 48, bs, 4, 0, 8)
    struct.pack_into('<Q', sb, 72, 512)
    struct.pack_into('<16I', sb, 80, 0, *([0xFFFFFFFF] * 15))
    struct.pack_into('<Q', sb, 232, bs)
    struct.pack_into('<16I', sb, 240, 3, *([0xFFFFFFFF] * 15))
    struct.pack_into('<I', sb, 4, crc32_be(sb[8:]))
    image[8192:8704] = sb
    # inode 1: short directory; inode 2: file with indirect blocks and tail.
    for i, size, mode, pointer, level in [(0,64,0o40755,1,0),(1,bs+3,0o100644,2,1)]:
        off = start + i * 128
        struct.pack_into('<Q', image, off, size)
        struct.pack_into('<H', image, off + 32, mode)
        struct.pack_into('<16I', image, off + 36, pointer, *([0xFFFFFFFF]*15))
        image[off + 100] = level
    struct.pack_into('<IB', image, start+bs, 2, 5)
    image[start+bs+5:start+bs+10] = b'a.bin'
    struct.pack_into('<IB', image, start+bs+32, 2, 255)
    struct.pack_into('<I', image, start+bs+40, 0)
    longname = b'a-long-filename-over-27-characters.bin'
    struct.pack_into('<H', image, start+bs*3, len(longname))
    image[start+bs*3+2:start+bs*3+2+len(longname)] = longname
    struct.pack_into('<II', image, start+bs*2, 4, 5)
    image[start+bs*4:start+bs*5] = b'A'*bs
    image[start+bs*5:start+bs*5+3] = b'end'
    return image


def ifs_fixture():
    image = bytearray(256)
    image[:8] = b'imagefs\x04'
    struct.pack_into('<III', image, 8, 256, 172, 92)
    # Duplicate files must both be preserved without overwriting.
    for i in range(2):
        off = 92 + i*40
        struct.pack_into('<H', image, off, 40)
        struct.pack_into('<II', image, off+4, i+1, 0o100644)
        struct.pack_into('<II', image, off+24, 200+i*4, 3)
        image[off+32:off+38] = b'a.bin\0'
    image[200:203] = b'one'
    image[204:207] = b'two'
    struct.pack_into('<I', image, 252, (-sum(struct.unpack('<64I', image))) & 0xFFFFFFFF)
    return image


class ExtractorTests(unittest.TestCase):
    def test_qnx_indirect_tail_and_long_name(self):
        fs = QNX6(io.BytesIO(qnx_fixture()))
        entries = list(fs.entries(fs.inode(1)))
        self.assertEqual(entries, [('a.bin',2),('a-long-filename-over-27-characters.bin',2)])
        self.assertEqual(b''.join(fs.chunks(fs.inode(2))), b'A'*16384+b'end')

    def test_qnx_wrong_data_start_is_not_valid_tree(self):
        fs = QNX6(io.BytesIO(qnx_fixture()), data_offset=0)
        with self.assertRaises(ValueError):
            list(fs.walk())

    def test_qnx_bad_crc(self):
        raw = qnx_fixture(); raw[8200] ^= 1
        with self.assertRaisesRegex(ValueError, 'CRC'):
            QNX6(io.BytesIO(raw))

    def test_qnx_bad_indirect_pointer(self):
        raw = qnx_fixture(); struct.pack_into('<I',raw,16384*3,0xFFFFFFFF)
        fs = QNX6(io.BytesIO(raw))
        with self.assertRaisesRegex(ValueError, 'pointer'):
            list(fs.chunks(fs.inode(2)))

    def test_qnx_unsafe_name(self):
        raw=qnx_fixture();raw[16384*2+5:16384*2+10]=b'../xx'
        fs=QNX6(io.BytesIO(raw))
        with self.assertRaisesRegex(ValueError,'unsafe'):
            list(fs.walk())

    def test_qnx_double_indirect(self):
        raw=qnx_fixture();struct.pack_into('<I',raw,16384*7,7)
        struct.pack_into('<I',raw,16384*8,4)
        fs=QNX6(io.BytesIO(raw))
        self.assertEqual(fs.tree_block(dict(ptr=[6]+[0xFFFFFFFF]*15,levels=2),0),b'A'*16384)

    def test_ifs_duplicate_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);images=extract_images(ifs_fixture(),out)
            self.assertEqual((out/'0/a.bin').read_bytes(),b'one')
            self.assertEqual((out/'_duplicates/0/2/a.bin').read_bytes(),b'two')
            self.assertTrue(images[0]['entries'][1]['duplicate_path'])

    def test_ifs_corruption(self):
        raw=ifs_fixture();raw[200]^=1
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError,'checksum'):
                extract_images(raw,Path(tmp))

    def test_lz4_truncated_container(self):
        raw=bytearray(8192);raw[:4]=b'LZ4_';struct.pack_into('<II',raw,4,2097152,100)
        with self.assertRaisesRegex(ValueError,'exceeds container'):
            decode_container(raw)


if __name__ == '__main__':
    unittest.main()
