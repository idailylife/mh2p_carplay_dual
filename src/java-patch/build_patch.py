#!/usr/bin/env python3
"""Build P2873DualCluster.jar (Java 1.4 / major=48.0) for Audi A8 MH2p P2873.

Generates a minimal 3-class override JAR for /mnt/app/eso/hmi/lsd/jars/:
  1. de/eso/hmiservice/display/P2873ClusterHook.class
  2. de/eso/hmiservice/display/DisplayManager.class (surgical patch of stock P2873)
  3. de/audi/tghu/navi/app/cluster/GALHandler.class   (surgical patch of stock P2873)

Zero changes to /ifs/lsd.jxe or lsd.sh; zero overlap with FullScreenAACPCL.jar.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
import struct
import zipfile

ROOT = Path(__file__).resolve().parents[2]
DIR = Path(__file__).resolve().parent
BUILD = DIR / "build"
STOCK_LSD_JAR = ROOT / "data/extracted/app/eso/hmi/lsd/lsd.jar"
EXPECTED_LSD_SHA256 = "2c9fa79bddcda57f95cc7ecd2d6561b11d34d7dede1dae727da2b28c8c1d24ed"

# JVM instruction lengths for fixed-size opcodes (no tableswitch/lookupswitch/wide).
OP_SIZES: dict[int, int] = {
    0x10: 2, 0x11: 3, 0x12: 2, 0x13: 3, 0x14: 3,
    0x15: 2, 0x16: 2, 0x17: 2, 0x18: 2, 0x19: 2,
    0x36: 2, 0x37: 2, 0x38: 2, 0x39: 2, 0x3a: 2,
    0x84: 3,
    0x99: 3, 0x9a: 3, 0x9b: 3, 0x9c: 3, 0x9d: 3, 0x9e: 3,
    0x9f: 3, 0xa0: 3, 0xa1: 3, 0xa2: 3, 0xa3: 3, 0xa4: 3,
    0xa5: 3, 0xa6: 3, 0xa7: 3, 0xa8: 3, 0xa9: 2,
    0xb2: 3, 0xb3: 3, 0xb4: 3, 0xb5: 3,
    0xb6: 3, 0xb7: 3, 0xb8: 3, 0xb9: 5, 0xba: 5,
    0xbb: 3, 0xbc: 2, 0xbd: 3, 0xc0: 3, 0xc1: 3,
    0xc5: 4, 0xc6: 3, 0xc7: 3, 0xc8: 5, 0xc9: 5,
}
BRANCH16_OPS = set(range(0x99, 0xa9)) | {0xc6, 0xc7}
BRANCH32_OPS = {0xc8, 0xc9}


class ConstantPool:
    """Mutable JVM constant pool (Java 1.4 / classfile version 48.0)."""

    def __init__(self) -> None:
        self.entries: list[tuple | None] = [None]

    def _find(self, entry: tuple) -> int | None:
        for idx in range(1, len(self.entries)):
            if self.entries[idx] == entry:
                return idx
        return None

    def _add(self, entry: tuple, wide: bool = False) -> int:
        existing = self._find(entry)
        if existing is not None:
            return existing
        idx = len(self.entries)
        self.entries.append(entry)
        if wide:
            self.entries.append(None)
        return idx

    def utf8(self, s: str) -> int:
        return self._add((1, s.encode("utf-8")))

    def integer(self, v: int) -> int:
        return self._add((3, struct.pack(">i", v)))

    def long_val(self, v: int) -> int:
        return self._add((5, struct.pack(">q", v)), wide=True)

    def cls(self, internal_name: str) -> int:
        return self._add((7, self.utf8(internal_name)))

    def string(self, s: str) -> int:
        return self._add((8, self.utf8(s)))

    def nat(self, name: str, desc: str) -> int:
        return self._add((12, self.utf8(name), self.utf8(desc)))

    def fieldref(self, cls_name: str, name: str, desc: str) -> int:
        return self._add((9, self.cls(cls_name), self.nat(name, desc)))

    def methodref(self, cls_name: str, name: str, desc: str) -> int:
        return self._add((10, self.cls(cls_name), self.nat(name, desc)))

    def iface_methodref(self, cls_name: str, name: str, desc: str) -> int:
        return self._add((11, self.cls(cls_name), self.nat(name, desc)))

    def get_utf8(self, idx: int) -> str:
        e = self.entries[idx]
        assert e is not None and e[0] == 1, f"expected utf8 at {idx}: {e}"
        return e[1].decode("utf-8")

    def serialize(self) -> bytes:
        out = bytearray()
        out += struct.pack(">H", len(self.entries))
        idx = 1
        while idx < len(self.entries):
            e = self.entries[idx]
            assert e is not None
            tag = e[0]
            out.append(tag)
            if tag == 1:
                b = e[1]
                out += struct.pack(">H", len(b)) + b
            elif tag in (3, 4):
                out += e[1]
            elif tag in (5, 6):
                out += e[1]
                idx += 1
            elif tag in (7, 8):
                out += struct.pack(">H", e[1])
            elif tag in (9, 10, 11, 12):
                out += struct.pack(">HH", e[1], e[2])
            else:
                raise ValueError(f"unsupported CP tag {tag}")
            idx += 1
        return bytes(out)


class CodeBuilder:
    """Tiny symbolic JVM bytecode assembler with label patching."""

    def __init__(self, cp: ConstantPool) -> None:
        self.cp = cp
        self.buf = bytearray()
        self.labels: dict[str, int] = {}
        self.fixups: list[tuple[int, int, str]] = []  # (branch_pc, patch_off, label)
        self.exceptions: list[tuple[str, str, str, int]] = []

    def pc(self) -> int:
        return len(self.buf)

    def label(self, name: str) -> None:
        assert name not in self.labels, f"duplicate label {name}"
        self.labels[name] = len(self.buf)

    def op(self, opcode: int) -> None:
        self.buf.append(opcode)

    def op_u1(self, opcode: int, v: int) -> None:
        self.buf.append(opcode)
        self.buf.append(v & 0xFF)

    def op_s1(self, opcode: int, v: int) -> None:
        self.buf.append(opcode)
        self.buf += struct.pack(">b", v)

    def op_s2(self, opcode: int, v: int) -> None:
        self.buf.append(opcode)
        self.buf += struct.pack(">h", v)

    def op_u2(self, opcode: int, v: int) -> None:
        self.buf.append(opcode)
        self.buf += struct.pack(">H", v)

    def op_iinc(self, local: int, delta: int) -> None:
        self.buf += struct.pack(">BBb", 0x84, local, delta)

    def ldc(self, idx: int) -> None:
        if idx < 256:
            self.op_u1(0x12, idx)
        else:
            self.op_u2(0x13, idx)

    def ldc2_w(self, idx: int) -> None:
        self.op_u2(0x14, idx)

    def branch(self, opcode: int, target: str) -> None:
        bpc = len(self.buf)
        self.buf.append(opcode)
        patch_off = len(self.buf)
        self.buf += b"\x00\x00"
        self.fixups.append((bpc, patch_off, target))

    def invokeinterface(self, idx: int, count: int) -> None:
        self.buf += struct.pack(">BHBB", 0xB9, idx, count, 0)

    def add_exception(self, start: str, end: str, handler: str, catch_cls: str | None) -> None:
        cidx = self.cp.cls(catch_cls) if catch_cls is not None else 0
        self.exceptions.append((start, end, handler, cidx))

    def finish(self, max_stack: int, max_locals: int) -> bytes:
        for bpc, patch_off, target in self.fixups:
            rel = self.labels[target] - bpc
            assert -32768 <= rel <= 32767, f"branch out of range: {rel}"
            struct.pack_into(">h", self.buf, patch_off, rel)
        code = bytes(self.buf)
        out = bytearray()
        out += struct.pack(">HHI", max_stack, max_locals, len(code))
        out += code
        out += struct.pack(">H", len(self.exceptions))
        for s, e, h, cidx in self.exceptions:
            out += struct.pack(">HHHH", self.labels[s], self.labels[e], self.labels[h], cidx)
        out += struct.pack(">H", 0)  # no sub-attributes
        return bytes(out)


class ClassFile:
    """Parser and serializer for Java 1.4 classfiles."""

    def __init__(self, data: bytes) -> None:
        off = 0
        magic, self.minor, self.major = struct.unpack_from(">IHH", data, off)
        assert magic == 0xCAFEBABE
        off += 8

        cp_count = struct.unpack_from(">H", data, off)[0]
        off += 2
        self.cp = ConstantPool()
        self.cp.entries = [None] * cp_count
        i = 1
        while i < cp_count:
            tag = data[off]
            off += 1
            if tag == 1:
                l = struct.unpack_from(">H", data, off)[0]
                off += 2
                self.cp.entries[i] = (1, data[off : off + l])
                off += l
            elif tag in (3, 4):
                self.cp.entries[i] = (tag, data[off : off + 4])
                off += 4
            elif tag in (5, 6):
                self.cp.entries[i] = (tag, data[off : off + 8])
                off += 8
                i += 1
            elif tag in (7, 8):
                self.cp.entries[i] = (tag, struct.unpack_from(">H", data, off)[0])
                off += 2
            elif tag in (9, 10, 11, 12):
                a, b = struct.unpack_from(">HH", data, off)
                self.cp.entries[i] = (tag, a, b)
                off += 4
            else:
                raise ValueError(f"unsupported CP tag {tag}")
            i += 1

        self.access, self.this_cls, self.super_cls, if_cnt = struct.unpack_from(">HHHH", data, off)
        off += 8
        self.interfaces = list(struct.unpack_from(f">{if_cnt}H", data, off))
        off += if_cnt * 2

        self.fields, off = self._parse_members(data, off)
        self.methods, off = self._parse_members(data, off)
        self.attrs, off = self._parse_attrs(data, off)
        assert off == len(data), f"trailing bytes: {len(data) - off}"

    def _parse_attrs(self, data: bytes, off: int) -> tuple[list[tuple[int, bytes]], int]:
        cnt = struct.unpack_from(">H", data, off)[0]
        off += 2
        attrs = []
        for _ in range(cnt):
            name_idx, length = struct.unpack_from(">HI", data, off)
            off += 6
            attrs.append((name_idx, data[off : off + length]))
            off += length
        return attrs, off

    def _parse_members(self, data: bytes, off: int) -> tuple[list[dict], int]:
        cnt = struct.unpack_from(">H", data, off)[0]
        off += 2
        members = []
        for _ in range(cnt):
            acc, name_idx, desc_idx = struct.unpack_from(">HHH", data, off)
            off += 6
            attrs, off = self._parse_attrs(data, off)
            members.append({
                "access": acc,
                "name_idx": name_idx,
                "desc_idx": desc_idx,
                "attrs": attrs,
            })
        return members, off

    def find_method(self, name: str, desc: str) -> dict:
        for m in self.methods:
            if self.cp.get_utf8(m["name_idx"]) == name and self.cp.get_utf8(m["desc_idx"]) == desc:
                return m
        raise KeyError(f"method {name}{desc} not found")

    def add_method(self, access: int, name: str, desc: str, code_attr: bytes) -> None:
        self.methods.append({
            "access": access,
            "name_idx": self.cp.utf8(name),
            "desc_idx": self.cp.utf8(desc),
            "attrs": [(self.cp.utf8("Code"), code_attr)],
        })

    def serialize(self) -> bytes:
        out = bytearray()
        out += struct.pack(">IHH", 0xCAFEBABE, self.minor, self.major)
        out += self.cp.serialize()
        out += struct.pack(">HHHH", self.access, self.this_cls, self.super_cls, len(self.interfaces))
        for iface in self.interfaces:
            out += struct.pack(">H", iface)
        for lst in (self.fields, self.methods):
            out += struct.pack(">H", len(lst))
            for m in lst:
                out += struct.pack(">HHHH", m["access"], m["name_idx"], m["desc_idx"], len(m["attrs"]))
                for an, ab in m["attrs"]:
                    out += struct.pack(">HI", an, len(ab)) + ab
        out += struct.pack(">H", len(self.attrs))
        for an, ab in self.attrs:
            out += struct.pack(">HI", an, len(ab)) + ab
        return bytes(out)


def insert_bytecode(
    cf: ClassFile,
    method: dict,
    insert_pc: int,
    snippet: bytes,
    *,
    shift_branches_at_insert: bool = True,
    min_stack: int = 0,
) -> None:
    """Insert bytecode snippet at exact instruction boundary insert_pc, fixing branch targets."""
    code_utf8 = cf.cp.utf8("Code")
    for idx, (an, ab) in enumerate(method["attrs"]):
        if an != code_utf8:
            continue
        max_stack, max_locals, code_len = struct.unpack_from(">HHI", ab, 0)
        code = ab[8 : 8 + code_len]
        ex_off = 8 + code_len
        ex_cnt = struct.unpack_from(">H", ab, ex_off)[0]
        assert ex_cnt == 0, "unexpected exception table in target method"

        # Walk all instructions to verify insert_pc is a valid boundary and no switch/wide ops exist.
        insts: list[tuple[int, int, bytes]] = []
        pc = 0
        valid_boundary = insert_pc == code_len
        while pc < code_len:
            if pc == insert_pc:
                valid_boundary = True
            op = code[pc]
            assert op not in (0xAA, 0xAB, 0xC4), f"unsupported switch/wide opcode 0x{op:02x} at {pc}"
            sz = OP_SIZES.get(op, 1)
            insts.append((pc, op, code[pc : pc + sz]))
            pc += sz
        assert valid_boundary, f"insert_pc={insert_pc} not an instruction boundary"

        delta = len(snippet)

        def map_target(old_t: int) -> int:
            if old_t > insert_pc:
                return old_t + delta
            if old_t == insert_pc and shift_branches_at_insert:
                return old_t + delta
            return old_t

        new_code = bytearray()
        inserted = False
        for old_pc, op, raw in insts:
            if not inserted and old_pc == insert_pc:
                new_code += snippet
                inserted = True
            new_pc = len(new_code)
            if op in BRANCH16_OPS:
                old_rel = struct.unpack_from(">h", raw, 1)[0]
                new_target = map_target(old_pc + old_rel)
                new_rel = new_target - new_pc
                assert -32768 <= new_rel <= 32767
                new_code.append(op)
                new_code += struct.pack(">h", new_rel)
            elif op in BRANCH32_OPS:
                old_rel = struct.unpack_from(">i", raw, 1)[0]
                new_target = map_target(old_pc + old_rel)
                new_rel = new_target - new_pc
                new_code.append(op)
                new_code += struct.pack(">i", new_rel)
            else:
                new_code += raw
        if not inserted:
            new_code += snippet

        # Drop optional sub-attributes (LineNumberTable / LocalVariableTable) on the patched
        # method only, keeping Code attribute valid for Java 1.4 (no StackMapTable in v48).
        out = bytearray()
        out += struct.pack(">HHI", max(max_stack, min_stack), max_locals, len(new_code))
        out += new_code
        out += struct.pack(">HH", 0, 0)
        method["attrs"][idx] = (an, bytes(out))
        return
    raise RuntimeError("Code attribute not found")


def build_hook_class() -> bytes:
    """Assemble de/eso/hmiservice/display/P2873ClusterHook.class (major=48.0)."""
    HOOK = "de/eso/hmiservice/display/P2873ClusterHook"
    DM = "de/eso/hmiservice/display/DisplayManager"
    GAL = "de/audi/tghu/navi/app/cluster/GALHandler"
    OBJ = "java/lang/Object"
    FILE = "java/io/File"
    SYS = "java/lang/System"
    THR = "java/lang/Thread"
    RUN = "java/lang/Runnable"
    THROW = "java/lang/Throwable"

    cp = ConstantPool()
    this_cls = cp.cls(HOOK)
    super_cls = cp.cls(OBJ)
    run_iface = cp.cls(RUN)
    code_utf8 = cp.utf8("Code")

    # Fields
    f_dm = cp.fieldref(HOOK, "dm", f"L{DM};")
    f_gal = cp.fieldref(HOOK, "gal", f"L{OBJ};")
    f_last_active = cp.fieldref(HOOK, "lastActive", "Z")
    f_last_navi = cp.fieldref(HOOK, "lastPhoneNavi", "Z")
    f_started = cp.fieldref(HOOK, "watcherStarted", "Z")

    fields = [
        (0x004A, "dm", f"L{DM};"),             # private static volatile
        (0x004A, "gal", f"L{OBJ};"),           # private static volatile
        (0x004A, "lastActive", "Z"),           # private static volatile
        (0x004A, "lastPhoneNavi", "Z"),        # private static volatile
        (0x000A, "watcherStarted", "Z"),       # private static
    ]

    methods: list[tuple[int, str, str, bytes]] = []

    # 1. public P2873ClusterHook()
    cb = CodeBuilder(cp)
    cb.op(0x2A)  # aload_0
    cb.op_u2(0xB7, cp.methodref(OBJ, "<init>", "()V"))
    cb.op(0xB1)  # return
    methods.append((0x0001, "<init>", "()V", cb.finish(1, 1)))

    # 2. public static boolean isClusterActive()
    #    File f = new File("/tmp/p2873_cluster_active");
    #    if (!f.exists()) return false;
    #    long age = System.currentTimeMillis() - f.lastModified();
    #    return age >= -60000L && age < 6000L;
    cb = CodeBuilder(cp)
    cb.label("try_s")
    cb.op_u2(0xBB, cp.cls(FILE))
    cb.op(0x59)  # dup
    cb.ldc(cp.string("/tmp/p2873_cluster_active"))
    cb.op_u2(0xB7, cp.methodref(FILE, "<init>", "(Ljava/lang/String;)V"))
    cb.op(0x4B)  # astore_0
    cb.op(0x2A)  # aload_0
    cb.op_u2(0xB6, cp.methodref(FILE, "exists", "()Z"))
    cb.branch(0x9A, "exists_ok")  # ifne
    cb.op(0x03)  # iconst_0
    cb.op(0xAC)  # ireturn
    cb.label("exists_ok")
    cb.op_u2(0xB8, cp.methodref(SYS, "currentTimeMillis", "()J"))
    cb.op(0x2A)  # aload_0
    cb.op_u2(0xB6, cp.methodref(FILE, "lastModified", "()J"))
    cb.op(0x65)  # lsub
    cb.op(0x40)  # lstore_1 (locals 1,2)
    cb.op(0x1F)  # lload_1
    cb.ldc2_w(cp.long_val(-60000))
    cb.op(0x94)  # lcmp
    cb.branch(0x9B, "ret_false")  # iflt
    cb.op(0x1F)  # lload_1
    cb.ldc2_w(cp.long_val(6000))
    cb.op(0x94)  # lcmp
    cb.branch(0x9C, "ret_false")  # ifge
    cb.op(0x04)  # iconst_1
    cb.op(0xAC)  # ireturn
    cb.label("ret_false")
    cb.op(0x03)  # iconst_0
    cb.op(0xAC)  # ireturn
    cb.label("try_e")
    cb.label("catch_h")
    cb.op(0x4B)  # astore_0
    cb.op(0x03)  # iconst_0
    cb.op(0xAC)  # ireturn
    cb.add_exception("try_s", "try_e", "catch_h", THROW)
    methods.append((0x0009, "isClusterActive", "()Z", cb.finish(4, 3)))

    # 3. public static boolean contains33(int[] list)
    cb = CodeBuilder(cp)
    cb.op(0x2A)  # aload_0
    cb.branch(0xC6, "c33_false")  # ifnull
    cb.op(0x03)  # iconst_0
    cb.op(0x3C)  # istore_1 (i)
    cb.label("c33_loop")
    cb.op(0x1B)  # iload_1
    cb.op(0x2A)  # aload_0
    cb.op(0xBE)  # arraylength
    cb.branch(0xA2, "c33_false")  # if_icmpge
    cb.op(0x2A)  # aload_0
    cb.op(0x1B)  # iload_1
    cb.op(0x2E)  # iaload
    cb.op_s1(0x10, 33)  # bipush 33
    cb.branch(0xA0, "c33_next")  # if_icmpne
    cb.op(0x04)  # iconst_1
    cb.op(0xAC)  # ireturn
    cb.label("c33_next")
    cb.op_iinc(1, 1)
    cb.branch(0xA7, "c33_loop")
    cb.label("c33_false")
    cb.op(0x03)  # iconst_0
    cb.op(0xAC)  # ireturn
    methods.append((0x0009, "contains33", "([I)Z", cb.finish(3, 2)))

    # 4. private static synchronized void ensureWatcher()
    cb = CodeBuilder(cp)
    cb.op_u2(0xB2, f_started)
    cb.branch(0x9A, "ew_done")  # ifne
    cb.op(0x04)  # iconst_1
    cb.op_u2(0xB3, f_started)
    cb.op_u2(0xBB, cp.cls(THR))
    cb.op(0x59)  # dup
    cb.op_u2(0xBB, this_cls)
    cb.op(0x59)  # dup
    cb.op_u2(0xB7, cp.methodref(HOOK, "<init>", "()V"))
    cb.ldc(cp.string("P2873ClusterWatcher"))
    cb.op_u2(0xB7, cp.methodref(THR, "<init>", f"(L{RUN};Ljava/lang/String;)V"))
    cb.op(0x4B)  # astore_0
    cb.op(0x2A)  # aload_0
    cb.op(0x04)  # iconst_1
    cb.op_u2(0xB6, cp.methodref(THR, "setDaemon", "(Z)V"))
    cb.op(0x2A)  # aload_0
    cb.op_u2(0xB6, cp.methodref(THR, "start", "()V"))
    cb.label("ew_done")
    cb.op(0xB1)  # return
    methods.append((0x002A, "ensureWatcher", "()V", cb.finish(5, 1)))  # private static synchronized

    # 5. public static int[] filterDisplayables(DisplayManager manager, int internalDisplayID, int[] list)
    #    locals: 0=manager, 1=internalDisplayID, 2=list, 3=out, 4=i, 5=v
    cb = CodeBuilder(cp)
    cb.op(0x2A)  # aload_0
    cb.branch(0xC6, "fd_skip_save")  # ifnull
    cb.op(0x2A)  # aload_0
    cb.op_u2(0xB3, f_dm)
    cb.op_u2(0xB8, cp.methodref(HOOK, "ensureWatcher", "()V"))
    cb.label("fd_skip_save")
    cb.op(0x1B)  # iload_1
    cb.op(0x07)  # iconst_4
    cb.branch(0xA0, "fd_orig")  # if_icmpne
    cb.op(0x2C)  # aload_2
    cb.branch(0xC6, "fd_orig")  # ifnull
    cb.op_u2(0xB8, cp.methodref(HOOK, "isClusterActive", "()Z"))
    cb.branch(0x99, "fd_orig")  # ifeq
    cb.op(0x2C)  # aload_2
    cb.op_u2(0xB8, cp.methodref(HOOK, "contains33", "([I)Z"))
    cb.branch(0x99, "fd_orig")  # ifeq
    # Allocate cloned array replacing 33 -> 62
    cb.op(0x2C)  # aload_2
    cb.op(0xBE)  # arraylength
    cb.op_u1(0xBC, 10)  # newarray T_INT
    cb.op(0x4E)  # astore_3 (out)
    cb.op(0x03)  # iconst_0
    cb.op_u1(0x36, 4)  # istore 4 (i)
    cb.label("fd_loop")
    cb.op_u1(0x15, 4)  # iload 4
    cb.op(0x2C)  # aload_2
    cb.op(0xBE)  # arraylength
    cb.branch(0xA2, "fd_ret_out")  # if_icmpge
    cb.op(0x2C)  # aload_2
    cb.op_u1(0x15, 4)  # iload 4
    cb.op(0x2E)  # iaload
    cb.op_u1(0x36, 5)  # istore 5 (v)
    cb.op_u1(0x15, 5)  # iload 5
    cb.op_s1(0x10, 33)  # bipush 33
    cb.branch(0xA0, "fd_store")  # if_icmpne
    cb.op_s1(0x10, 62)  # bipush 62
    cb.op_u1(0x36, 5)  # istore 5
    cb.label("fd_store")
    cb.op(0x2D)  # aload_3
    cb.op_u1(0x15, 4)  # iload 4
    cb.op_u1(0x15, 5)  # iload 5
    cb.op(0x4F)  # iastore
    cb.op_iinc(4, 1)
    cb.branch(0xA7, "fd_loop")
    cb.label("fd_ret_out")
    cb.op(0x2D)  # aload_3
    cb.op(0xB0)  # areturn
    cb.label("fd_orig")
    cb.op(0x2C)  # aload_2
    cb.op(0xB0)  # areturn
    methods.append((0x0009, "filterDisplayables", f"(L{DM};I[I)[I", cb.finish(4, 6)))

    # 6. public static int[] normalizeShown(int displayID, int[] shown)
    #    locals: 0=displayID, 1=shown, 2=has62/out, 3=i, 4=v
    cb = CodeBuilder(cp)
    cb.op(0x1A)  # iload_0
    cb.op(0x07)  # iconst_4
    cb.branch(0xA0, "ns_orig")  # if_icmpne
    cb.op(0x2B)  # aload_1
    cb.branch(0xC6, "ns_orig")  # ifnull
    # Check if shown contains 62
    cb.op(0x03)  # iconst_0
    cb.op(0x3D)  # istore_2 (found)
    cb.op(0x03)  # iconst_0
    cb.op(0x3E)  # istore_3 (i)
    cb.label("ns_scan")
    cb.op(0x1D)  # iload_3
    cb.op(0x2B)  # aload_1
    cb.op(0xBE)  # arraylength
    cb.branch(0xA2, "ns_scan_done")  # if_icmpge
    cb.op(0x2B)  # aload_1
    cb.op(0x1D)  # iload_3
    cb.op(0x2E)  # iaload
    cb.op_s1(0x10, 62)  # bipush 62
    cb.branch(0xA0, "ns_scan_next")
    cb.op(0x04)  # iconst_1
    cb.op(0x3D)  # istore_2
    cb.branch(0xA7, "ns_scan_done")
    cb.label("ns_scan_next")
    cb.op_iinc(3, 1)
    cb.branch(0xA7, "ns_scan")
    cb.label("ns_scan_done")
    cb.op(0x1C)  # iload_2
    cb.branch(0x99, "ns_orig")  # ifeq
    # Clone replacing 62 -> 33
    cb.op(0x2B)  # aload_1
    cb.op(0xBE)  # arraylength
    cb.op_u1(0xBC, 10)  # newarray T_INT
    cb.op(0x4D)  # astore_2 (out)
    cb.op(0x03)  # iconst_0
    cb.op(0x3E)  # istore_3 (i)
    cb.label("ns_copy")
    cb.op(0x1D)  # iload_3
    cb.op(0x2B)  # aload_1
    cb.op(0xBE)  # arraylength
    cb.branch(0xA2, "ns_ret_out")  # if_icmpge
    cb.op(0x2B)  # aload_1
    cb.op(0x1D)  # iload_3
    cb.op(0x2E)  # iaload
    cb.op_u1(0x36, 4)  # istore 4 (v)
    cb.op_u1(0x15, 4)  # iload 4
    cb.op_s1(0x10, 62)  # bipush 62
    cb.branch(0xA0, "ns_store")
    cb.op_s1(0x10, 33)  # bipush 33
    cb.op_u1(0x36, 4)  # istore 4
    cb.label("ns_store")
    cb.op(0x2C)  # aload_2
    cb.op(0x1D)  # iload_3
    cb.op_u1(0x15, 4)  # iload 4
    cb.op(0x4F)  # iastore
    cb.op_iinc(3, 1)
    cb.branch(0xA7, "ns_copy")
    cb.label("ns_ret_out")
    cb.op(0x2C)  # aload_2
    cb.op(0xB0)  # areturn
    cb.label("ns_orig")
    cb.op(0x2B)  # aload_1
    cb.op(0xB0)  # areturn
    methods.append((0x0009, "normalizeShown", "(I[I)[I", cb.finish(4, 5)))

    # 7. public static void onSetPosition(DisplayManager manager, int cid, int displayID, int x, int y)
    cb = CodeBuilder(cp)
    cb.op(0x2A)  # aload_0
    cb.branch(0xC6, "osp_ret")  # ifnull
    cb.op(0x1B)  # iload_1 (cid)
    cb.op_s1(0x10, 33)
    cb.branch(0xA0, "osp_ret")  # if_icmpne
    cb.op(0x1C)  # iload_2 (displayID)
    cb.op(0x04)  # iconst_1
    cb.branch(0xA0, "osp_ret")  # if_icmpne
    cb.op_u2(0xB8, cp.methodref(HOOK, "isClusterActive", "()Z"))
    cb.branch(0x99, "osp_ret")  # ifeq
    cb.op(0x2A)  # aload_0
    cb.op_s1(0x10, 62)  # bipush 62
    cb.op(0x04)  # iconst_1
    cb.op(0x1D)  # iload_3 (x)
    cb.op_u1(0x15, 4)  # iload 4 (y)
    cb.op_u2(0xB6, cp.methodref(DM, "setPosition", "(IIII)V"))
    cb.label("osp_ret")
    cb.op(0xB1)  # return
    methods.append((0x0009, "onSetPosition", f"(L{DM};IIII)V", cb.finish(5, 5)))

    # 8. public static boolean gateNaviOnPhone(Object galHandler, boolean naviOnPhone)
    cb = CodeBuilder(cp)
    cb.op(0x2A)  # aload_0
    cb.branch(0xC6, "gn_skip")  # ifnull
    cb.op(0x2A)  # aload_0
    cb.op_u2(0xB3, f_gal)
    cb.op_u2(0xB8, cp.methodref(HOOK, "ensureWatcher", "()V"))
    cb.label("gn_skip")
    cb.op(0x1B)  # iload_1
    cb.op_u2(0xB3, f_last_navi)
    cb.op(0x1B)  # iload_1
    cb.branch(0x99, "gn_ret_orig")  # ifeq
    cb.op_u2(0xB8, cp.methodref(HOOK, "isClusterActive", "()Z"))
    cb.branch(0x99, "gn_ret_orig")  # ifeq
    cb.op(0x03)  # iconst_0 (suppress compass/GAL override while cluster active)
    cb.op(0xAC)  # ireturn
    cb.label("gn_ret_orig")
    cb.op(0x1B)  # iload_1
    cb.op(0xAC)  # ireturn
    methods.append((0x0009, "gateNaviOnPhone", f"(L{OBJ};Z)Z", cb.finish(2, 2)))

    # 9. public void run()  -- watcher daemon thread (400ms poll)
    #    locals: 0=this, 1=active, 2=m/g/throwable
    cb = CodeBuilder(cp)
    cb.label("run_loop")
    cb.label("run_try_s")
    cb.ldc2_w(cp.long_val(400))
    cb.op_u2(0xB8, cp.methodref(THR, "sleep", "(J)V"))
    cb.op_u2(0xB8, cp.methodref(HOOK, "isClusterActive", "()Z"))
    cb.op(0x3C)  # istore_1 (active)
    cb.op(0x1B)  # iload_1
    cb.op_u2(0xB2, f_last_active)
    cb.branch(0x9F, "run_loop")  # if_icmpeq
    cb.op(0x1B)  # iload_1
    cb.op_u2(0xB3, f_last_active)
    # Reapply cluster displayables if DisplayManager registered
    cb.op_u2(0xB2, f_dm)
    cb.op(0x4D)  # astore_2
    cb.op(0x2C)  # aload_2
    cb.branch(0xC6, "run_check_gal")  # ifnull
    cb.op(0x2C)  # aload_2
    cb.op_u2(0xB6, cp.methodref(DM, "p2873ReapplyCluster", "()V"))
    cb.label("run_check_gal")
    cb.op_u2(0xB2, f_gal)
    cb.op(0x4D)  # astore_2
    cb.op(0x2C)  # aload_2
    cb.branch(0xC6, "run_loop")  # ifnull
    cb.op_u2(0xB2, f_last_navi)
    cb.branch(0x99, "run_loop")  # ifeq
    cb.op(0x2C)  # aload_2
    cb.op_u2(0xC0, cp.cls(GAL))  # checkcast GALHandler
    cb.op(0x04)  # iconst_1
    cb.op_u2(0xB6, cp.methodref(GAL, "p2873ReapplyNavi", "(Z)V"))
    cb.label("run_try_e")
    cb.branch(0xA7, "run_loop")
    cb.label("run_catch")
    cb.op(0x4D)  # astore_2
    cb.branch(0xA7, "run_loop")
    cb.add_exception("run_try_s", "run_try_e", "run_catch", THROW)
    methods.append((0x0001, "run", "()V", cb.finish(3, 3)))

    # Serialize classfile (Java 1.4 = 48.0)
    field_specs = [(acc, cp.utf8(name), cp.utf8(desc)) for acc, name, desc in fields]
    method_specs = [(acc, cp.utf8(name), cp.utf8(desc), body) for acc, name, desc, body in methods]

    out = bytearray()
    out += struct.pack(">IHH", 0xCAFEBABE, 0, 48)
    out += cp.serialize()
    out += struct.pack(">HHHH", 0x0021, this_cls, super_cls, 1)  # public super, implements Runnable
    out += struct.pack(">H", run_iface)
    out += struct.pack(">H", len(field_specs))
    for acc, ni, di in field_specs:
        out += struct.pack(">HHHH", acc, ni, di, 0)
    out += struct.pack(">H", len(method_specs))
    for acc, ni, di, body in method_specs:
        out += struct.pack(">HHHH", acc, ni, di, 1)
        out += struct.pack(">HI", code_utf8, len(body)) + body
    out += struct.pack(">H", 0)  # class attributes
    return bytes(out)


def patch_gal_handler(stock_bytes: bytes) -> bytes:
    """Surgically patch GALHandler.class (Java 1.4 / 48.0)."""
    HOOK = "de/eso/hmiservice/display/P2873ClusterHook"
    GAL = "de/audi/tghu/navi/app/cluster/GALHandler"
    cf = ClassFile(stock_bytes)
    assert cf.major == 48 and cf.minor == 0

    m = cf.find_method("updateNaviAppState", "(Z)V")
    gate_ref = cf.cp.methodref(HOOK, "gateNaviOnPhone", "(Ljava/lang/Object;Z)Z")
    # Prepend: naviIsRunningOnSmartphone = P2873ClusterHook.gateNaviOnPhone(this, naviIsRunningOnSmartphone);
    snippet = struct.pack(">BBBH B", 0x2A, 0x1B, 0xB8, gate_ref, 0x3C)
    insert_bytecode(cf, m, 0, snippet, shift_branches_at_insert=True, min_stack=2)

    # Add: public void p2873ReapplyNavi(boolean flag) { this.updateNaviAppState(flag); }
    cb = CodeBuilder(cf.cp)
    cb.op(0x2A)  # aload_0
    cb.op(0x1B)  # iload_1
    cb.op_u2(0xB6, cf.cp.methodref(GAL, "updateNaviAppState", "(Z)V"))
    cb.op(0xB1)  # return
    cf.add_method(0x0001, "p2873ReapplyNavi", "(Z)V", cb.finish(2, 2))
    return cf.serialize()


def patch_display_manager(stock_bytes: bytes) -> bytes:
    """Surgically patch DisplayManager.class (Java 1.4 / 48.0)."""
    HOOK = "de/eso/hmiservice/display/P2873ClusterHook"
    DM = "de/eso/hmiservice/display/DisplayManager"
    DC = "org/dsi/ifc/displaymanagement/DisplayContext"
    DSI = "org/dsi/ifc/displaymanagement/DSIDisplayManagement"
    cf = ClassFile(stock_bytes)
    assert cf.major == 48 and cf.minor == 0

    # Hook 1: switchContext — at offset 298 right after 296: astore 5
    m_sw = cf.find_method("switchContext", "(IILde/audi/atip/hmi/view/IDisplayListener;)V")
    filter_ref = cf.cp.methodref(HOOK, "filterDisplayables", f"(L{DM};I[I)[I")
    snip_sw = struct.pack(">B BB BB BH BB", 0x2A, 0x15, 4, 0x19, 5, 0xB8, filter_ref, 0x3A, 5)
    insert_bytecode(cf, m_sw, 298, snip_sw, shift_branches_at_insert=True, min_stack=3)

    # Hook 2: showDisplayablesResult — prepend at offset 0
    m_res = cf.find_method("showDisplayablesResult", "(I[III)V")
    norm_ref = cf.cp.methodref(HOOK, "normalizeShown", "(I[I)[I")
    snip_res = struct.pack(">BBBH B", 0x1B, 0x2C, 0xB8, norm_ref, 0x4D)
    insert_bytecode(cf, m_res, 0, snip_res, shift_branches_at_insert=True, min_stack=2)

    # Hook 3: setPosition — before final return at offset 163 (keep goto 163 targeting our hook!)
    m_pos = cf.find_method("setPosition", "(IIII)V")
    pos_ref = cf.cp.methodref(HOOK, "onSetPosition", f"(L{DM};IIII)V")
    snip_pos = struct.pack(">BBBB BB BH", 0x2A, 0x1B, 0x1C, 0x1D, 0x15, 4, 0xB8, pos_ref)
    insert_bytecode(cf, m_pos, 163, snip_pos, shift_branches_at_insert=False, min_stack=5)

    # Method 4: synchronized void p2873ReapplyCluster()
    #   locals: 0=this, 1=cur (DisplayContext), 2=list (int[]), 3=mapped (int[]), 4=pos33 (int[])
    cb = CodeBuilder(cf.cp)
    f_dsi = cf.cp.fieldref(DM, "dsiDispMgmt", f"L{DSI};")
    f_init = cf.cp.fieldref(DM, "initialized", "Z")
    f_conf = cf.cp.fieldref(DM, "confirmedActiveContext", f"[L{DC};")
    f_req = cf.cp.fieldref(DM, "requestedContexts", f"[L{DC};")
    f_ans = cf.cp.fieldref(DM, "lastRequestAnswered", "[Z")
    f_sids = cf.cp.fieldref(DM, "sessionIDs", "[I")
    f_sid = cf.cp.fieldref(DM, "sessionID", "I")
    f_pos = cf.cp.fieldref(DM, "displayablePositions", "[[[I")

    cb.op(0x2A)  # aload_0
    cb.op_u2(0xB4, f_dsi)
    cb.branch(0xC6, "ret")  # ifnull
    cb.op(0x2A)  # aload_0
    cb.op_u2(0xB4, f_init)
    cb.branch(0x99, "ret")  # ifeq

    # cur = confirmedActiveContext[1]; if (cur == null) cur = requestedContexts[1]; if (cur == null) return;
    cb.op_u2(0xB2, f_conf)
    cb.op(0x04)  # iconst_1
    cb.op(0x32)  # aaload
    cb.op(0x4C)  # astore_1
    cb.op(0x2B)  # aload_1
    cb.branch(0xC7, "have_cur")  # ifnonnull
    cb.op_u2(0xB2, f_req)
    cb.op(0x04)  # iconst_1
    cb.op(0x32)  # aaload
    cb.op(0x4C)  # astore_1
    cb.op(0x2B)  # aload_1
    cb.branch(0xC6, "ret")  # ifnull

    cb.label("have_cur")
    cb.op(0x2B)  # aload_1
    cb.op_u2(0xB6, cf.cp.methodref(DC, "getDisplayableList", "()[I"))
    cb.op(0x4D)  # astore_2 (list)
    cb.op(0x2C)  # aload_2
    cb.op_u2(0xB8, cf.cp.methodref(HOOK, "contains33", "([I)Z"))
    cb.branch(0x99, "ret")  # ifeq

    # mapped = P2873ClusterHook.filterDisplayables(this, 4, list);
    cb.op(0x2A)  # aload_0
    cb.op(0x07)  # iconst_4
    cb.op(0x2C)  # aload_2
    cb.op_u2(0xB8, filter_ref)
    cb.op(0x4E)  # astore_3 (mapped)

    # this.lastRequestAnswered[1] = false;
    cb.op(0x2A)
    cb.op_u2(0xB4, f_ans)
    cb.op(0x04)  # iconst_1
    cb.op(0x03)  # iconst_0
    cb.op(0x54)  # bastore

    # this.sessionIDs[1] = ++sessionID;
    cb.op(0x2A)
    cb.op_u2(0xB4, f_sids)
    cb.op(0x04)  # iconst_1
    cb.op_u2(0xB2, f_sid)
    cb.op(0x04)  # iconst_1
    cb.op(0x60)  # iadd
    cb.op(0x59)  # dup
    cb.op_u2(0xB3, f_sid)
    cb.op(0x4F)  # iastore

    # this.dsiDispMgmt.showDisplayables(4, mapped, this.sessionIDs[1]);
    cb.op(0x2A)
    cb.op_u2(0xB4, f_dsi)
    cb.op(0x07)  # iconst_4
    cb.op(0x2D)  # aload_3
    cb.op(0x2A)
    cb.op_u2(0xB4, f_sids)
    cb.op(0x04)  # iconst_1
    cb.op(0x2E)  # iaload
    cb.invokeinterface(cf.cp.iface_methodref(DSI, "showDisplayables", "(I[II)V"), 4)

    # requestedContexts[1] = cur;
    cb.op_u2(0xB2, f_req)
    cb.op(0x04)
    cb.op(0x2B)
    cb.op(0x53)  # aastore

    # int[] pos33 = displayablePositions[1][33];
    # if (pos33 != null && pos33[0] != -1 && pos33[1] != -1)
    #     P2873ClusterHook.onSetPosition(this, 33, 1, pos33[0], pos33[1]);
    cb.op_u2(0xB2, f_pos)
    cb.op(0x04)  # iconst_1
    cb.op(0x32)  # aaload
    cb.op_s1(0x10, 33)  # bipush 33
    cb.op(0x32)  # aaload
    cb.op_u1(0x3A, 4)  # astore 4 (pos33)
    cb.op_u1(0x19, 4)  # aload 4
    cb.branch(0xC6, "ret")  # ifnull
    cb.op_u1(0x19, 4)
    cb.op(0x03)  # iconst_0
    cb.op(0x2E)  # iaload
    cb.op(0x02)  # iconst_m1
    cb.branch(0x9F, "ret")  # if_icmpeq
    cb.op_u1(0x19, 4)
    cb.op(0x04)  # iconst_1
    cb.op(0x2E)  # iaload
    cb.op(0x02)  # iconst_m1
    cb.branch(0x9F, "ret")  # if_icmpeq

    cb.op(0x2A)  # aload_0
    cb.op_s1(0x10, 33)
    cb.op(0x04)  # iconst_1
    cb.op_u1(0x19, 4)
    cb.op(0x03)  # iconst_0
    cb.op(0x2E)  # iaload
    cb.op_u1(0x19, 4)
    cb.op(0x04)  # iconst_1
    cb.op(0x2E)  # iaload
    cb.op_u2(0xB8, pos_ref)

    cb.label("ret")
    cb.op(0xB1)  # return
    cf.add_method(0x0020, "p2873ReapplyCluster", "()V", cb.finish(6, 5))  # package-private synchronized
    return cf.serialize()


def main() -> int:
    if not STOCK_LSD_JAR.exists():
        raise SystemExit(f"missing stock lsd.jar: {STOCK_LSD_JAR}")
    actual_sha = hashlib.sha256(STOCK_LSD_JAR.read_bytes()).hexdigest()
    assert actual_sha == EXPECTED_LSD_SHA256, f"lsd.jar sha mismatch: {actual_sha}"

    with zipfile.ZipFile(STOCK_LSD_JAR, "r") as zf:
        stock_dm = zf.read("de/eso/hmiservice/display/DisplayManager.class")
        stock_gal = zf.read("de/audi/tghu/navi/app/cluster/GALHandler.class")

    hook_bytes = build_hook_class()
    patched_dm = patch_display_manager(stock_dm)
    patched_gal = patch_gal_handler(stock_gal)

    BUILD.mkdir(parents=True, exist_ok=True)
    classes = {
        "de/eso/hmiservice/display/P2873ClusterHook.class": hook_bytes,
        "de/eso/hmiservice/display/DisplayManager.class": patched_dm,
        "de/audi/tghu/navi/app/cluster/GALHandler.class": patched_gal,
    }
    for rel, content in classes.items():
        p = BUILD / "classes" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content)

    jar_path = BUILD / "P2873DualCluster.jar"
    with zipfile.ZipFile(jar_path, "w", compression=zipfile.ZIP_DEFLATED) as out_jar:
        out_jar.writestr(
            "META-INF/MANIFEST.MF",
            "Manifest-Version: 1.0\r\nCreated-By: p2873-java-patch\r\n\r\n",
        )
        for rel, content in classes.items():
            out_jar.writestr(rel, content)

    print(f"OK: {jar_path} ({jar_path.stat().st_size} bytes)")
    for rel, content in classes.items():
        _, minor, major = struct.unpack_from(">IHH", content, 0)
        print(f"  {rel}: {len(content)} bytes (class v{major}.{minor})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
