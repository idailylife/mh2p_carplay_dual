"""Summarize one exported CarPlay /info or SETUP plist body on the computer."""
import argparse
import plistlib
from xml.parsers.expat import ExpatError
from pathlib import Path


def summarize(body, expected_key=None):
    if not isinstance(body, dict):
        raise ValueError("expected a dictionary")
    if expected_key is not None and expected_key not in body:
        raise ValueError(f"expected {expected_key} for the supplied message role")
    lines = []
    for key, fields in (
        ("displays", ("type", "widthPixels", "heightPixels", "maxFPS", "features", "initialViewArea")),
        ("streams", ("type", "dataPort")),
    ):
        if key not in body:
            continue
        entries = body[key]
        if not isinstance(entries, list):
            raise ValueError(f"{key} must be an array")
        lines.append(f"{key} count={len(entries)}")
        for index, entry in enumerate(entries):
            if not isinstance(entry, dict):
                raise ValueError(f"{key}[{index}] must be a dictionary")
            values = []
            for field in fields:
                if field in entry:
                    value = entry[field]
                    values.append(f"{field}={value if type(value) is int else 'non-integer'}")
            if key == "displays" and isinstance(entry.get("viewAreas"), list):
                values.append(f"viewAreas={len(entry['viewAreas'])}")
            if key == "streams" and "streamConnectionID" in entry:
                state = "present" if type(entry["streamConnectionID"]) is int else "non-integer"
                values.append(f"streamConnectionID={state}")
            if type(entry.get("type")) is int:
                label = {110: "main-screen", 111: "secondary-screen"}.get(entry["type"])
                if label:
                    values.append(label)
            lines.append(f"  [{index}] " + (" ".join(values) or "no selected fields"))
    if not lines:
        raise ValueError("neither displays nor streams present")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("body", type=Path, nargs="?", help="single unlabelled plist")
    roles = {"info-response": "displays", "setup-request": "streams", "setup-response": "streams"}
    for role in roles:
        parser.add_argument(f"--{role}", action="append", type=Path, metavar="BODY",
                            help="exported body from the same session (repeatable)")
    args = parser.parse_args()
    inputs = [(role, path) for role in roles
              for path in getattr(args, role.replace("-", "_")) or []]
    if args.body and inputs:
        parser.error("use either a single body or labelled bodies")
    if args.body:
        inputs.append((None, args.body))
    if not inputs:
        parser.error("supply at least one body")
    reports = []
    for role, path in inputs:
        try:
            with path.open("rb") as source:
                report = summarize(plistlib.load(source), roles.get(role))
        except (OSError, ValueError, ExpatError, plistlib.InvalidFileException) as error:
            parser.exit(1, f"Cannot summarize {path}: {error}\n")
        reports.append(f"{role} {path.name}\n{report}" if role else report)
    print("\n".join(reports))
