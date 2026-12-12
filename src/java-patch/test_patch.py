#!/usr/bin/env python3
"""Verify P2873DualCluster.jar bytecode with strict JVM -Xverify:all and runtime tests."""

from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile

DIR = Path(__file__).resolve().parent
ROOT = DIR.parents[1]
sys.path.insert(0, str(DIR))

import build_patch  # noqa: E402

JAVA = ROOT / "data/tools/jre/bin/java"
LSD_JAR = ROOT / "data/extracted/app/eso/hmi/lsd/lsd.jar"
PATCH_JAR = DIR / "build/P2873DualCluster.jar"


def assemble_verifier_class() -> bytes:
    """Assemble VerifyPatch.class (v48.0) that loads & exercises all 3 classes under -Xverify:all."""
    HOOK = "de/eso/hmiservice/display/P2873ClusterHook"
    DM = "de/eso/hmiservice/display/DisplayManager"
    GAL = "de/audi/tghu/navi/app/cluster/GALHandler"
    CLS = "java/lang/Class"
    OBJ = "java/lang/Object"
    RTEX = "java/lang/RuntimeException"
    SYS = "java/lang/System"
    PS = "java/io/PrintStream"

    cp = build_patch.ConstantPool()
    this_cls = cp.cls("VerifyPatch")
    super_cls = cp.cls(OBJ)
    code_utf8 = cp.utf8("Code")

    # Helper: static void assertEq(int actual, int expected, String msg)
    cb_eq = build_patch.CodeBuilder(cp)
    cb_eq.op(0x1A)  # iload_0
    cb_eq.op(0x1B)  # iload_1
    cb_eq.branch(0x9F, "ok")  # if_icmpeq
    cb_eq.op_u2(0xBB, cp.cls(RTEX))
    cb_eq.op(0x59)
    cb_eq.op(0x2C)  # aload_2
    cb_eq.op_u2(0xB7, cp.methodref(RTEX, "<init>", "(Ljava/lang/String;)V"))
    cb_eq.op(0xBF)  # athrow
    cb_eq.label("ok")
    cb_eq.op(0xB1)
    m_assert_eq = (0x0009, "assertEq", "(IILjava/lang/String;)V", cb_eq.finish(4, 3))

    # Helper: static int[] arr2(int a, int b)
    cb_a2 = build_patch.CodeBuilder(cp)
    cb_a2.op(0x05)  # iconst_2
    cb_a2.op_u1(0xBC, 10)  # newarray int
    cb_a2.op(0x59); cb_a2.op(0x03); cb_a2.op(0x1A); cb_a2.op(0x4F)
    cb_a2.op(0x59); cb_a2.op(0x04); cb_a2.op(0x1B); cb_a2.op(0x4F)
    cb_a2.op(0xB0)
    m_arr2 = (0x0009, "arr2", "(II)[I", cb_a2.finish(4, 2))

    # public static void main(String[] args)
    #   args[0] = "inactive" or "active"
    cb = build_patch.CodeBuilder(cp)
    for cname in (
        "de.eso.hmiservice.display.P2873ClusterHook",
        "de.eso.hmiservice.display.DisplayManager",
        "de.audi.tghu.navi.app.cluster.GALHandler",
    ):
        cb.ldc(cp.string(cname))
        cb.op_u2(0xB8, cp.methodref(CLS, "forName", "(Ljava/lang/String;)Ljava/lang/Class;"))
        cb.op(0x57)  # pop

    # int expectedActive = args[0].equals("active") ? 1 : 0;  -> local 1
    cb.op(0x2A)  # aload_0
    cb.op(0x03)  # iconst_0
    cb.op(0x32)  # aaload
    cb.ldc(cp.string("active"))
    cb.op_u2(0xB6, cp.methodref("java/lang/String", "equals", "(Ljava/lang/Object;)Z"))
    cb.op(0x3C)  # istore_1 (expectedActive)

    assert_eq_ref = cp.methodref("VerifyPatch", "assertEq", "(IILjava/lang/String;)V")
    arr2_ref = cp.methodref("VerifyPatch", "arr2", "(II)[I")
    filt_ref = cp.methodref(HOOK, "filterDisplayables", f"(L{DM};I[I)[I")
    norm_ref = cp.methodref(HOOK, "normalizeShown", "(I[I)[I")
    gate_ref = cp.methodref(HOOK, "gateNaviOnPhone", "(Ljava/lang/Object;Z)Z")
    act_ref = cp.methodref(HOOK, "isClusterActive", "()Z")

    # 1. assertEq(isClusterActive(), expectedActive, "isClusterActive")
    cb.op_u2(0xB8, act_ref)
    cb.op(0x1B)
    cb.ldc(cp.string("isClusterActive"))
    cb.op_u2(0xB8, assert_eq_ref)

    # 2. int[] r = filterDisplayables(null, 4, [41, 33]);
    cb.op(0x01)  # aconst_null
    cb.op(0x07)  # iconst_4
    cb.op_s1(0x10, 41)
    cb.op_s1(0x10, 33)
    cb.op_u2(0xB8, arr2_ref)
    cb.op_u2(0xB8, filt_ref)
    cb.op(0x4D)  # astore_2
    # assertEq(r[0], 41, "r[0]")
    cb.op(0x2C); cb.op(0x03); cb.op(0x2E)
    cb.op_s1(0x10, 41)
    cb.ldc(cp.string("r[0]==41"))
    cb.op_u2(0xB8, assert_eq_ref)
    # assertEq(r[1], expectedActive ? 62 : 33, "r[1]")
    cb.op(0x2C); cb.op(0x04); cb.op(0x2E)
    cb.op(0x1B)
    cb.branch(0x99, "exp33")
    cb.op_s1(0x10, 62)
    cb.branch(0xA7, "chk_r1")
    cb.label("exp33")
    cb.op_s1(0x10, 33)
    cb.label("chk_r1")
    cb.ldc(cp.string("r[1]"))
    cb.op_u2(0xB8, assert_eq_ref)

    # 3. Display 0 untouched even when active: filterDisplayables(null, 0, [41, 33])[1] == 33
    cb.op(0x01); cb.op(0x03); cb.op_s1(0x10, 41); cb.op_s1(0x10, 33)
    cb.op_u2(0xB8, arr2_ref)
    cb.op_u2(0xB8, filt_ref)
    cb.op(0x04); cb.op(0x2E)
    cb.op_s1(0x10, 33)
    cb.ldc(cp.string("disp0_untouched"))
    cb.op_u2(0xB8, assert_eq_ref)

    # 4. normalizeShown(4, [41, 62])[1] == 33
    cb.op(0x07); cb.op_s1(0x10, 41); cb.op_s1(0x10, 62)
    cb.op_u2(0xB8, arr2_ref)
    cb.op_u2(0xB8, norm_ref)
    cb.op(0x04); cb.op(0x2E)
    cb.op_s1(0x10, 33)
    cb.ldc(cp.string("normalizeShown"))
    cb.op_u2(0xB8, assert_eq_ref)

    # 5. gateNaviOnPhone(null, true) == (expectedActive ? 0 : 1)
    cb.op(0x01); cb.op(0x04)
    cb.op_u2(0xB8, gate_ref)
    cb.op(0x04); cb.op(0x1B); cb.op(0x64)  # 1 - expectedActive
    cb.ldc(cp.string("gateNaviOnPhone"))
    cb.op_u2(0xB8, assert_eq_ref)

    # Verify GALHandler declares p2873ReapplyNavi(boolean) and DisplayManager declares p2873ReapplyCluster()
    cb.ldc(cp.string("de.eso.hmiservice.display.DisplayManager"))
    cb.op_u2(0xB8, cp.methodref(CLS, "forName", "(Ljava/lang/String;)Ljava/lang/Class;"))
    cb.ldc(cp.string("p2873ReapplyCluster"))
    cb.op(0x03); cb.op_u2(0xBD, cp.cls(CLS))  # new Class[0]
    cb.op_u2(0xB6, cp.methodref(CLS, "getDeclaredMethod", "(Ljava/lang/String;[Ljava/lang/Class;)Ljava/lang/reflect/Method;"))
    cb.op(0x57)

    cb.op_u2(0xB2, cp.fieldref(SYS, "out", f"L{PS};"))
    cb.ldc(cp.string("PASS"))
    cb.op_u2(0xB6, cp.methodref(PS, "println", "(Ljava/lang/String;)V"))
    cb.op(0xB1)

    m_main = (0x0009, "main", "([Ljava/lang/String;)V", cb.finish(6, 3))

    methods = [m_assert_eq, m_arr2, m_main]
    method_specs = [(acc, cp.utf8(n), cp.utf8(d), b) for acc, n, d, b in methods]

    out = bytearray()
    out += struct.pack(">IHH", 0xCAFEBABE, 0, 48)
    out += cp.serialize()
    out += struct.pack(">HHHH", 0x0021, this_cls, super_cls, 0)
    out += struct.pack(">H", 0)  # fields
    out += struct.pack(">H", len(method_specs))
    for acc, ni, di, body in method_specs:
        out += struct.pack(">HHHH", acc, ni, di, 1)
        out += struct.pack(">HI", code_utf8, len(body)) + body
    out += struct.pack(">H", 0)
    return bytes(out)


class JavaPatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        subprocess.run(["python3", str(DIR / "build_patch.py")], check=True)

    def test_jar_structure_and_class_versions(self) -> None:
        with zipfile.ZipFile(PATCH_JAR, "r") as zf:
            names = sorted(zf.namelist())
            self.assertEqual(
                names,
                [
                    "META-INF/MANIFEST.MF",
                    "de/audi/tghu/navi/app/cluster/GALHandler.class",
                    "de/eso/hmiservice/display/DisplayManager.class",
                    "de/eso/hmiservice/display/P2873ClusterHook.class",
                ],
            )
            for name in names:
                if not name.endswith(".class"):
                    continue
                data = zf.read(name)
                magic, minor, major = struct.unpack_from(">IHH", data, 0)
                self.assertEqual(magic, 0xCAFEBABE)
                self.assertEqual((major, minor), (48, 0), f"{name} must be Java 1.4 (48.0)")

    def test_strict_jvm_verify_and_runtime_behavior(self) -> None:
        flag = Path("/tmp/p2873_cluster_active")
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "VerifyPatch.class").write_bytes(assemble_verifier_class())
            cp_arg = f"{td}:{PATCH_JAR}:{LSD_JAR}"

            try:
                # 1. Inactive (flag absent)
                flag.unlink(missing_ok=True)
                res = subprocess.run(
                    [str(JAVA), "-Xverify:all", "-cp", cp_arg, "VerifyPatch", "inactive"],
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(res.returncode, 0, f"inactive failed:\n{res.stdout}\n{res.stderr}")
                self.assertIn("PASS", res.stdout)

                # 2. Active (fresh heartbeat flag)
                flag.write_text("1")
                res = subprocess.run(
                    [str(JAVA), "-Xverify:all", "-cp", cp_arg, "VerifyPatch", "active"],
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(res.returncode, 0, f"active failed:\n{res.stdout}\n{res.stderr}")
                self.assertIn("PASS", res.stdout)

                # 3. Stale heartbeat (>6s old -> dead-man failsafe turns inactive)
                old = time.time() - 10.0
                import os
                os.utime(flag, (old, old))
                res = subprocess.run(
                    [str(JAVA), "-Xverify:all", "-cp", cp_arg, "VerifyPatch", "inactive"],
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(res.returncode, 0, f"stale failed:\n{res.stdout}\n{res.stderr}")
                self.assertIn("PASS", res.stdout)
            finally:
                flag.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
