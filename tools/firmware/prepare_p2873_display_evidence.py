#!/usr/bin/env python3
"""Select unchanged P2873 display classes for static inspection, never execute them."""

import argparse
import hashlib
import json
from pathlib import Path
import zipfile

from inspect_jar import inspect_class


STOCK_SHA256 = "2c9fa79bddcda57f95cc7ecd2d6561b11d34d7dede1dae727da2b28c8c1d24ed"
PREFIXES = (
    "de/eso/hmiservice/display/",
    "de/audi/atip/hmi/view/IDisplayManager",
    "de/audi/atip/displaymanager/",
    "org/dsi/ifc/displaymanagement/",
    "org/dsi/ifc/displaycontroller/",
    "de/audi/tghu/combinavi/hmi/highg35/CombiNaviScreenBag1",
    "de/audi/tghu/combinavi/hmi/highg35/CombiNaviScreenFactory",
    "de/eso/widgets/displayable/DisplayController",
    "de/eso/widgets/guide/IDisplayControllerGuide",
    "de/eso/widgets/core/interfaces/IDisplayControllerWidget",
    "de/eso/widgets/eal/EALWindowCluster",
    "de/eso/widgets/eal/AbstractEALWindow",
    "de/eso/widgets/map/MapControllerCombi",
    "de/audi/tghu/navi/app/cluster/MapClusterService",
    "de/audi/app/navi/revo/map/instances/MapKombiRevo",
    "de/audi/tghu/navi/app/map/instances/MapKombi",
)
REQUIRED = (
    "de/eso/hmiservice/display/DisplayManager.class",
    "de/eso/hmiservice/display/DisplayManagerMIB2High.class",
    "de/eso/widgets/displayable/DisplayController.class",
    "de/eso/widgets/eal/EALWindowCluster.class",
    "de/audi/tghu/combinavi/hmi/highg35/CombiNaviScreenBag1.class",
)


def prepare(jar, output):
    digest = hashlib.sha256(jar.read_bytes()).hexdigest()
    if digest != STOCK_SHA256:
        raise ValueError("source lsd.jar does not match the fixed P2873 baseline")
    selected = {}
    inspection = []
    with zipfile.ZipFile(jar) as archive:
        for info in sorted(archive.infolist(), key=lambda item: item.filename):
            name = info.filename
            if not name.endswith(".class") or not name.startswith(PREFIXES):
                continue
            if name in selected:
                raise ValueError("duplicate class: " + name)
            data = archive.read(info)  # Also validates this entry's CRC.
            item = inspect_class(data)
            item["archive_path"] = name
            selected[name] = data
            inspection.append(item)
    missing = set(REQUIRED) - selected.keys()
    if missing:
        raise ValueError("missing required classes: " + ", ".join(sorted(missing)))
    # Validate everything before creating any output. Never overwrite a run.
    output.mkdir(parents=True, exist_ok=False)
    subset = output / "display-evidence.jar"
    with zipfile.ZipFile(subset, "x", zipfile.ZIP_DEFLATED) as archive:
        for name, data in selected.items():
            entry = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data)
    report = {
        "scope": "unchanged class subset and bytecode fingerprints; no runtime validation",
        "source": str(jar),
        "source_sha256": digest,
        "subset_sha256": hashlib.sha256(subset.read_bytes()).hexdigest(),
        "classes": inspection,
    }
    (output / "inspection.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jar", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        report = prepare(args.jar, args.output)
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        parser.exit(1, str(exc) + "\n")
    print("Selected %d unchanged classes; source SHA-256 %s" % (
        len(report["classes"]), report["source_sha256"]))


if __name__ == "__main__":
    main()
