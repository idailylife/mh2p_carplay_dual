#!/usr/bin/env python3
"""Inspect class structure and method bytecode without loading Java classes.

Usage: python3 inspect_jar.py file.jar --match AppState
Output is JSON on stdout. This is a static fingerprint, not a decompiler or
compatibility verdict. No files are extracted and no firmware code is executed.
"""

import argparse
import hashlib
import json
import struct
import zipfile
from pathlib import Path


class Reader:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def take(self, size):
        if size < 0 or self.pos + size > len(self.data):
            raise ValueError("truncated class data")
        value = self.data[self.pos:self.pos + size]
        self.pos += size
        return value

    def u1(self):
        return self.take(1)[0]

    def u2(self):
        return struct.unpack(">H", self.take(2))[0]

    def u4(self):
        return struct.unpack(">I", self.take(4))[0]


def inspect_class(data):
    r = Reader(data)
    if r.u4() != 0xCAFEBABE:
        raise ValueError("not a JVM class")
    minor, major = r.u2(), r.u2()
    pool = [None] * r.u2()
    i = 1
    sizes = {3: 4, 4: 4, 5: 8, 6: 8, 8: 2, 9: 4, 10: 4,
             11: 4, 12: 4, 15: 3, 16: 2, 17: 4, 18: 4, 19: 2, 20: 2}
    while i < len(pool):
        tag = r.u1()
        if tag == 1:
            # JVM strings use modified UTF-8; replacement is sufficient for
            # non-ASCII diagnostic strings, ASCII JVM names remain exact.
            pool[i] = r.take(r.u2()).decode("utf-8", errors="replace")
        elif tag == 7:
            pool[i] = ("class", r.u2())
        elif tag in sizes:
            r.take(sizes[tag])
        else:
            raise ValueError("unknown constant pool tag: %d" % tag)
        i += 2 if tag in (5, 6) else 1

    def utf(index):
        value = pool[index]
        if not isinstance(value, str):
            raise ValueError("expected UTF-8 constant")
        return value

    def class_name(index):
        if index == 0:
            return None
        tag, name_index = pool[index]
        if tag != "class":
            raise ValueError("expected class constant")
        return utf(name_index)

    def attributes():
        return [(utf(r.u2()), r.take(r.u4())) for _ in range(r.u2())]

    flags, this_class, super_class = r.u2(), r.u2(), r.u2()
    interfaces = [class_name(r.u2()) for _ in range(r.u2())]

    def members(methods=False):
        result = []
        for _ in range(r.u2()):
            entry = {"access_flags": hex(r.u2()), "name": utf(r.u2()),
                     "descriptor": utf(r.u2())}
            for attr, payload in attributes():
                if methods and attr == "Code":
                    cr = Reader(payload)
                    entry["max_stack"], entry["max_locals"] = cr.u2(), cr.u2()
                    code = cr.take(cr.u4())
                    entry["code_length"] = len(code)
                    entry["code_sha256"] = hashlib.sha256(code).hexdigest()
                    if len(code) <= 32:
                        entry["code_hex"] = code.hex()
                    # Exact iconst_m1..iconst_5 followed by ireturn only.
                    if len(code) == 2 and 2 <= code[0] <= 8 and code[1] == 172:
                        entry["constant_integer_return"] = code[0] - 3
            result.append(entry)
        return result

    fields = members()
    methods = members(methods=True)
    attributes()
    if r.pos != len(data):
        raise ValueError("unparsed trailing class data")
    return {"name": class_name(this_class), "superclass": class_name(super_class),
            "interfaces": interfaces, "access_flags": hex(flags),
            "class_version": {"major": major, "minor": minor},
            "sha256": hashlib.sha256(data).hexdigest(),
            "fields": fields, "methods": methods}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jar", type=Path)
    parser.add_argument("--match", action="append", default=[],
                        help="class path substring; repeat to match any")
    args = parser.parse_args()
    h = hashlib.sha256()
    with args.jar.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    result = {"artifact": str(args.jar), "sha256": h.hexdigest(),
              "scope": "static class structure; no target firmware compatibility verdict",
              "classes": [], "errors": []}
    total = 0
    with zipfile.ZipFile(args.jar) as archive:
        for info in archive.infolist():
            if not info.filename.endswith(".class"):
                continue
            if args.match and not any(m in info.filename for m in args.match):
                continue
            total += info.file_size
            if info.file_size > 32 * 1024 * 1024 or total > 256 * 1024 * 1024:
                raise ValueError("selected class data exceeds inspection size limit")
            try:
                item = inspect_class(archive.read(info))
                item["archive_path"] = info.filename
                result["classes"].append(item)
            except (ValueError, IndexError, TypeError, struct.error) as exc:
                result["errors"].append({"archive_path": info.filename, "error": str(exc)})
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
