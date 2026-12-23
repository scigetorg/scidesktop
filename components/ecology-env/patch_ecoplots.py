#!/usr/bin/env python3
"""Take orjson and diskcache out of the installed terndata.ecoplots.

    patch_ecoplots.py <site-packages>

Both have security advisories without a fixed release: orjson 3.13.0 writes
past its output buffer and confuses object keys (CVE-2026-120506,
CVE-2026-111182, CVE-2026-111186, CVE-2026-111189), and diskcache
unpickles whatever is in its folder (CVE-2025-69872), which ecoplots places at
a predictable path in the shared /tmp. ecoplots only parses and writes plain
JSON and keeps a few label dictionaries, so the standard library's json and
sqlite3 do the same work (_scidesktop_json.py, _scidesktop_cache.py).

A clean scan of diskcache 5.6.4 is not a fix: the advisory names 5.6.3 as the
last affected version, but 5.6.4 changes only the version number and still
calls pickle.load.

The patch applies to one ecoplots version and fails on any other. Drop it when
ecoplots no longer needs the two packages or both have fixed releases.
"""
import re
import shutil
import sys
from pathlib import Path

VERSION = "1.2.1"
NOTICE = "# Modified by scidesktop: orjson and diskcache replaced (patch_ecoplots.py).\n"
JSON = ("import orjson\n", "from {dots} import _scidesktop_json as orjson\n")
CACHE_MODULE = ("import diskcache\n", "from . import _scidesktop_cache as diskcache\n")
CACHE_CLASS = ("from diskcache import Cache\n", "from ._scidesktop_cache import Cache\n")
EDITS = {
    "_base.py": (JSON, CACHE_CLASS),
    "ecoplots.py": (JSON, CACHE_CLASS),
    "_jobs.py": (JSON,),
    "_utils.py": (CACHE_MODULE,),
    "_vocab_cache.py": (CACHE_MODULE,),
    "_gui/_regions.py": (JSON,),
    "_gui/spatial_selector.py": (JSON,),
}
REMOVED = ("orjson", "diskcache")
IMPORT = re.compile(rf"^\s*(?:import|from)\s+(?:{'|'.join(REMOVED)})\b", re.M)


def replace_once(text, old, new, where):
    if text.count(old) != 1:
        raise SystemExit(f"patch_ecoplots: expected {old!r} once in {where}, found {text.count(old)}")
    return text.replace(old, new)


def main(site):
    package = site / "terndata/ecoplots"
    metadata = site / f"terndata_ecoplots-{VERSION}.dist-info/METADATA"
    if not metadata.is_file():
        raise SystemExit(f"patch_ecoplots: terndata.ecoplots {VERSION} is not installed in {site}")

    for name, edits in EDITS.items():
        path = package / name
        text = path.read_text(encoding="utf-8")
        for old, new in edits:
            text = replace_once(text, old, new.format(dots="." * (name.count("/") + 1)), path)
        path.write_text(NOTICE + text, encoding="utf-8")

    for module in ("_scidesktop_json.py", "_scidesktop_cache.py"):
        shutil.copyfile(Path(__file__).parent / module, package / module)

    left = [str(p) for p in package.rglob("*.py") if IMPORT.search(p.read_text(encoding="utf-8"))]
    if left:
        raise SystemExit(f"patch_ecoplots: still imports {' or '.join(REMOVED)}: {left}")

    text = metadata.read_text(encoding="utf-8")
    for name in REMOVED:
        requires = re.findall(rf"^Requires-Dist: {name}\b.*\n", text, re.M)
        if len(requires) != 1:
            raise SystemExit(f"patch_ecoplots: expected one {name} requirement, found {requires}")
        text = text.replace(requires[0], "")
    metadata.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
