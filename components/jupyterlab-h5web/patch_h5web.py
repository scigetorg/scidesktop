#!/usr/bin/env python3
"""Take orjson out of the HDF5 viewer's server.

    patch_h5web.py <folder jupyterlab-h5web and h5grove are installed in>

h5grove writes its JSON with orjson, which has security advisories without a
fixed release: orjson 3.13.0 writes outside its buffer for some nested lists
(GHSA-x24x-6cph-g679, GHSA-gxwc-9pfr-x84p), and two more concern reading JSON
(GHSA-8w9h-qcf8-jg86, GHSA-xx49-6mph-j9xm). The standard library's json does
the same work (_scidesktop_json.py). orjson's repository takes no issues; its
state is in https://github.com/advisories/GHSA-x24x-6cph-g679. Remove this patch
once orjson publishes a fixed release.

The build stops if upstream changes the lines this replaces.
"""
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).parent


def replace(path, old, new, notice=""):
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise SystemExit(f"patch_h5web: expected {old!r} once in {path}, found {text.count(old)}")
    path.write_text(notice + text.replace(old, new), encoding="utf-8")


def main(lib):
    replace(lib / "h5grove/encoders.py", "import orjson\n", "from . import _scidesktop_json as orjson\n",
            notice="# Modified by scidesktop: orjson replaced (patch_h5web.py).\n")
    shutil.copyfile(HERE / "_scidesktop_json.py", lib / "h5grove/_scidesktop_json.py")
    left = [str(p) for p in lib.rglob("*.py") if re.search(r"^\s*(import|from) orjson\b", p.read_text("utf-8"), re.M)]
    if left:
        raise SystemExit(f"patch_h5web: still imports orjson: {left}")
    (metadata,) = lib.glob("h5grove-*.dist-info/METADATA")
    replace(metadata, "Requires-Dist: orjson\n", "")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
