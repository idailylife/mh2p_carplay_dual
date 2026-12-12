#!/usr/bin/env python3
"""Cross-compile src/cluster-player/cluster_player.c for QNX 6.6 ARMv7."""

from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
DIR = Path(__file__).resolve().parent
BUILD = DIR / "build"

CLANG = ROOT / "data/tools/llvm/usr/bin/clang-18"
LLD = ROOT / "data/tools/llvm/usr/bin/ld.lld-18"
QNX_INC = ROOT / "data/tools/qnx65/sdp/target/qnx6/usr/include"
QNX_LIB = ROOT / "data/tools/qnx65/sdp/target/qnx6/armle-v7/lib"
SCREEN_H = ROOT / "data/tools/qnx66/screen.h"

# Link-only libscreen.so.1 stub symbols referenced by cluster_player.c (never uploaded to vehicle).
SCREEN_STUB_SYMBOLS = (
    "screen_blit",
    "screen_create_context",
    "screen_create_window_buffers",
    "screen_create_window_type",
    "screen_destroy_context",
    "screen_destroy_window",
    "screen_flush_context",
    "screen_get_window_property_cv",
    "screen_get_window_property_iv",
    "screen_get_window_property_pv",
    "screen_post_window",
    "screen_set_window_property_cv",
    "screen_set_window_property_iv",
)


def run(cmd: list[str]) -> None:
    print("+", " ".join(cmd))
    subprocess.run(cmd, check=True)


def build_screen_stub() -> Path:
    """Generate a link-only libscreen.so.1 shared stub in BUILD."""
    stub_c = BUILD / "libscreen-stub.c"
    stub_o = BUILD / "libscreen-stub.o"
    stub_so = BUILD / "libscreen.so.1"
    stub_c.write_text(
        "".join(f"int {sym}(void) {{ return 0; }}\n" for sym in SCREEN_STUB_SYMBOLS),
        encoding="ascii",
    )
    run([
        str(CLANG),
        "--target=armv7-none-eabi",
        "-march=armv7-a",
        "-marm",
        "-mfloat-abi=softfp",
        "-fPIC",
        "-O2",
        "-ffreestanding",
        "-fno-stack-protector",
        "-nostdinc",
        "-c", str(stub_c),
        "-o", str(stub_o),
    ])
    run([
        str(LLD),
        "-shared",
        "--soname=libscreen.so.1",
        "--build-id=none",
        "--hash-style=sysv",
        str(stub_o),
        "-o", str(stub_so),
    ])
    return stub_so


def verify_elf(path: Path) -> None:
    sys.path.insert(0, str(ROOT / "data/tools/python"))
    from elftools.elf.elffile import ELFFile

    with path.open("rb") as f:
        ef = ELFFile(f)
        hdr = ef.header
        assert hdr["e_ident"]["EI_CLASS"] == "ELFCLASS32", hdr
        assert hdr["e_machine"] == "EM_ARM", hdr
        assert hdr["e_type"] == "ET_EXEC", hdr
        assert (hdr["e_flags"] & 0xFF000200) == 0x05000200, hex(hdr["e_flags"])

        interp = None
        for seg in ef.iter_segments():
            if seg["p_type"] == "PT_INTERP":
                interp = seg.data().rstrip(b"\x00").decode()
        assert interp == "/usr/lib/ldqnx.so.2", interp

        dyn = ef.get_section_by_name(".dynamic")
        needed = [t.needed for t in dyn.iter_tags() if t.entry.d_tag == "DT_NEEDED"]
        assert needed == ["libscreen.so.1", "libc.so.3"], f"unexpected DT_NEEDED: {needed}"

        dynsym = ef.get_section_by_name(".dynsym")
        undef = sorted(
            s.name for s in dynsym.iter_symbols()
            if s["st_shndx"] == "SHN_UNDEF" and s.name
        )
        bad = [u for u in undef if u.startswith("__aeabi_") or u.startswith("__gnu_")]
        assert not bad, f"unexpected runtime helpers: {bad}"

        print(f"OK: {path} ({path.stat().st_size} bytes)")
        print(f"  interp: {interp}")
        print(f"  needed: {needed}")
        print(f"  undef ({len(undef)}): {', '.join(undef)}")


def main() -> int:
    for req in (CLANG, LLD, QNX_INC, QNX_LIB, SCREEN_H):
        if not req.exists():
            raise SystemExit(f"missing required build input: {req}")

    BUILD.mkdir(parents=True, exist_ok=True)
    inc_screen = BUILD / "inc" / "screen"
    inc_screen.mkdir(parents=True, exist_ok=True)
    shutil.copy2(SCREEN_H, inc_screen / "screen.h")

    screen_stub = build_screen_stub()
    obj = BUILD / "cluster_player.o"
    out = BUILD / "p2873_cluster_player"

    run([
        str(CLANG),
        "--target=armv7-unknown-linux-gnueabi",
        "-mcpu=cortex-a15",
        "-mfloat-abi=softfp",
        "-mfpu=vfpv3-d16",
        "-O2",
        "-fno-stack-protector",
        "-Wall",
        "-Wextra",
        "-D__QNXNTO__",
        "-D__QNX__",
        "-D__ARM__",
        "-D__LITTLEENDIAN__",
        "-D_POSIX_C_SOURCE=200809L",
        "-D_QNX_SOURCE",
        "-nostdinc",
        "-isystem", str(QNX_INC),
        "-I", str(BUILD / "inc"),
        "-c", str(DIR / "cluster_player.c"),
        "-o", str(obj),
    ])

    run([
        str(LLD),
        "-m", "armelf",
        "-dynamic-linker", "/usr/lib/ldqnx.so.2",
        "--hash-style=both",
        "-z", "noexecstack",
        str(QNX_LIB / "crt1.o"),
        str(QNX_LIB / "crti.o"),
        str(obj),
        str(screen_stub),
        str(QNX_LIB / "libc.so.3"),
        str(QNX_LIB / "crtn.o"),
        "-o", str(out),
    ])

    verify_elf(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
