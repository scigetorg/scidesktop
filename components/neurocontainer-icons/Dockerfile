# syntax=docker/dockerfile:1
# Recipe icons extracted from NeuroDesk/neurocontainers at a pinned commit
# (Renovate tracks its main branch). Stored root-owned under
# /etc/scidesktop/neurocontainer-icons and served to the JupyterLab
# Applications tab by desktop_app.py.

ARG UBUNTU_IMAGE
FROM ${UBUNTU_IMAGE} AS build
ARG NEUROCONTAINERS_COMMIT
ARG TARGETARCH
ARG APT_CACHE_ID
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN --mount=type=cache,id=apt-cache-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/cache/apt,sharing=private \
    --mount=type=cache,id=apt-lists-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/lib/apt/lists,sharing=private \
    apt-get update && apt-get install --no-install-recommends -y python3-minimal python3-yaml
COPY extract_icons.py /tmp/extract_icons.py
COPY --from=neurocontainers-src recipes /src/recipes
COPY --from=neurocontainers-src releases /src/releases
RUN : "${NEUROCONTAINERS_COMMIT:?}" \
    && python3 /tmp/extract_icons.py \
        --source /src \
        --out /out/etc/scidesktop/neurocontainer-icons \
        --commit "${NEUROCONTAINERS_COMMIT}" \
        --manifest /out/opt/scidesktop/manifest.d/neurocontainer-icons.json \
    && chmod -R a+rX,go-w /out

FROM scratch AS component
COPY --from=build /out/ /

FROM os AS test
COPY --from=selkies / /
COPY --from=component / /
USER ${NB_UID}
RUN /opt/selkies/bin/python - <<'PY'
import json
from pathlib import Path
import stat
import struct
import sys
import zlib

sys.path.insert(0, "/opt/scidesktop")
import scidesktop_apps as apps

root = Path("/etc/scidesktop/neurocontainer-icons")
manifest = json.loads(Path("/opt/scidesktop/manifest.d/neurocontainer-icons.json").read_text())
index = json.loads((root / "index.json").read_text())

assert stat.S_IMODE(root.stat().st_mode) == 0o755
assert root.stat().st_uid == 0
assert manifest["icon_count"] >= 290, manifest
assert len(index) >= manifest["icon_count"], (len(index), manifest)


def decode_png_info(raw: bytes) -> tuple[int, int]:
    assert raw.startswith(b"\x89PNG\r\n\x1a\n")
    pos = 8
    width = height = 0
    bit_depth = color_type = interlace = 0
    saw_ihdr = saw_iend = False
    idats = []
    while pos < len(raw):
        assert pos + 8 <= len(raw)
        length, ctype = struct.unpack(">I4s", raw[pos:pos + 8])
        assert pos + 12 + length <= len(raw)
        cdata = raw[pos + 8:pos + 8 + length]
        (crc,) = struct.unpack(">I", raw[pos + 8 + length:pos + 12 + length])
        assert (zlib.crc32(ctype + cdata) & 0xFFFFFFFF) == crc, ctype
        if not saw_ihdr:
            assert ctype == b"IHDR" and length == 13
            width, height, bit_depth, color_type, comp, filt, interlace = struct.unpack(">IIBBBBB", cdata)
            assert comp == 0 and filt == 0
            saw_ihdr = True
        elif ctype == b"IDAT":
            idats.append(cdata)
        elif ctype == b"IEND":
            saw_iend = True
            break
        pos += 12 + length
    assert saw_ihdr and saw_iend and idats
    pixels = zlib.decompress(b"".join(idats))
    if interlace == 0:
        channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color_type]
        row_bytes = (width * channels * bit_depth + 7) // 8
        assert len(pixels) == height * (1 + row_bytes), (len(pixels), width, height, channels, bit_depth)
    return width, height


fixed_png_icons = ("deepplp", "carrottransform", "groundworkers", "jidt", "synthea")
for tool in ("datalad", "dbt", "globus", "fsl", "afni", "napari", *fixed_png_icons):
    assert tool in index, f"missing expected icon for {tool}"
    url = apps.neurocontainer_icon(tool)
    assert url == f"scidesktop/applications/icons/{index[tool]}", (tool, url)
    assert apps.neurocontainer_icon(f"{tool}_arm64") == url
    resolved = apps.resolve_icon_file(index[tool])
    assert resolved is not None and resolved[0] == root / index[tool]

for tool in fixed_png_icons:
    filename = index[tool]
    assert filename == f"{tool}.png", (tool, filename)
    dims = decode_png_info((root / filename).read_bytes())
    assert dims == (128, 128), (tool, dims)

assert index["datalad"].endswith(".png"), index["datalad"]
assert index["napari"].endswith(".svg"), index["napari"]
assert "template" not in index, "generic template placeholder should be skipped"

assert apps.resolve_icon_file("index.json") is None
assert apps.resolve_icon_file("../etc/passwd") is None

seen = set()
for alias, filename in index.items():
    assert "/" not in filename and not filename.startswith("."), (alias, filename)
    if filename in seen:
        continue
    seen.add(filename)
    path = root / filename
    assert path.is_file() and not path.is_symlink(), path
    st = path.stat()
    assert st.st_uid == 0 and stat.S_IMODE(st.st_mode) == 0o644, (path, st)
    raw = path.read_bytes()
    if filename.endswith(".png"):
        assert raw.startswith(b"\x89PNG\r\n\x1a\n"), path
    elif filename.endswith(".svg"):
        assert b"<svg" in raw.lower(), path
    else:
        raise AssertionError(f"unexpected icon extension: {filename}")
print(f"verified {len(seen)} unique icons ({len(index)} aliases)")
PY
