#!/bin/bash
# Real headless Chrome/Chromium + SwiftShader WebGL2 smoke check:
#   - JupyterLab launcher tiles & WebGL2
#   - NiiVue WebGL2 rendering of a synthetic 3D NIfTI volume and tractogram
#   - FreeBrowse WebGL canvas
#   - SeqEyes with a PyPulseq sequence, and with hostile and broken files
#   - Jupyter AI Chat UI & OpenCode/Codex/Claude personas
#   - T3 Code SPA behind the base-path proxy
#   - VS Code (code-server) workbench when present in the image
#
#   ./test/browser-smoke.sh [image]
#
# Needs Node.js >= 22 (built-in WebSocket) and google-chrome or chromium on the
# host (installed by default on GitHub Actions ubuntu-24.04 runners).

set -uo pipefail

IMAGE="${1:-scidesktop}"
NAME="browser-smoke-$$"
PORT="${BROWSER_SMOKE_PORT:-18997}"
TOKEN="browser-smoke"
HERE="$(cd "$(dirname "$0")" && pwd)"

cleanup() {
    local rc=$?
    if [ "${rc}" -ne 0 ] && docker ps -a --format '{{.Names}}' 2>/dev/null | grep -qx "${NAME}"; then
        echo "--- container logs (${NAME}, last 80 lines) ---" >&2
        docker logs --tail 80 "${NAME}" >&2 || true
    fi
    docker rm -f "${NAME}" >/dev/null 2>&1 || true
}
trap cleanup EXIT

if ! command -v node >/dev/null 2>&1; then
    echo "browser smoke: node is required on the host" >&2
    exit 1
fi
if [ -z "${BROWSER_BIN:-}" ] && ! command -v google-chrome >/dev/null 2>&1 \
    && ! command -v chromium >/dev/null 2>&1 && ! command -v chromium-browser >/dev/null 2>&1; then
    echo "browser smoke: google-chrome or chromium is required on the host" >&2
    exit 1
fi

echo "browser smoke: ${IMAGE}"
docker run -d --name "${NAME}" -p "127.0.0.1:${PORT}:8888" --shm-size=2g \
    -e JUPYTER_TOKEN="${TOKEN}" \
    -e SCIDESKTOP_WEBKNOSSOS_URL="https://webknossos.example.org/jh-auth/login" \
    -e SCIDESKTOP_OPENMETADATA_URL="https://openmetadata.example.org" \
    -e SCIDESKTOP_ATLAS_URL="https://atlas.example.org/atlas" \
    -e SCIDESKTOP_ARES_URL="https://ares.example.org" \
    -e SCIDESKTOP_DATA2EVIDENCE_URL="https://d2e.example.org" \
    -e SCIDESKTOP_HECATE_URL="https://hecate.example.org" \
    -e SCIDESKTOP_SHINY_URL="https://shiny.example.org" \
    -e SCIDESKTOP_APP_DIRS="/opt/sciget/applications:/etc/scidesktop/eessi-apps.d" \
    "${IMAGE}" start-notebook.py \
    '--ServerApp.tornado_settings={"headers":{"Content-Security-Policy":"frame-ancestors '\''none'\''; report-uri /hub/security/csp-report"}}' >/dev/null \
    || { echo "  FAIL  container did not start"; exit 1; }

for _ in $(seq 1 120); do
    curl -fsS -o /dev/null "http://127.0.0.1:${PORT}/api" 2>/dev/null && break
    sleep 1
done
if ! curl -fsS -o /dev/null "http://127.0.0.1:${PORT}/api" 2>/dev/null; then
    echo "  FAIL  jupyter did not respond"
    exit 1
fi

# Seed a synthetic 32x32x32 float32 NIfTI-1 brain-sphere volume inside the
# user's home so NiiVue and FreeBrowse render real volume slices.
docker exec -i -u jovyan "${NAME}" /opt/conda/bin/python3 - <<'PY' || { echo "  FAIL  could not seed smoke_brain.nii.gz"; exit 1; }
import gzip, struct

nx, ny, nz = 32, 32, 32
header = bytearray(352)
struct.pack_into("<I", header, 0, 348)            # sizeof_hdr
struct.pack_into("<8h", header, 40, 3, nx, ny, nz, 1, 1, 1, 1)  # dim
struct.pack_into("<h", header, 70, 16)            # datatype = DT_FLOAT32
struct.pack_into("<h", header, 72, 32)            # bitpix
struct.pack_into("<8f", header, 76, 1.0, 2.0, 2.0, 2.0, 1.0, 1.0, 1.0, 1.0)  # pixdim
struct.pack_into("<f", header, 108, 352.0)        # vox_offset
struct.pack_into("<f", header, 112, 1.0)          # scl_slope
struct.pack_into("<h", header, 252, 1)            # qform_code
struct.pack_into("<h", header, 254, 1)            # sform_code
struct.pack_into("<4f", header, 280, 2.0, 0.0, 0.0, -32.0)  # srow_x
struct.pack_into("<4f", header, 296, 0.0, 2.0, 0.0, -32.0)  # srow_y
struct.pack_into("<4f", header, 312, 0.0, 0.0, 2.0, -32.0)  # srow_z
header[344:348] = b"n+1\x00"                      # magic

cx, cy, cz, r2 = nx / 2.0, ny / 2.0, nz / 2.0, 10.0 ** 2
voxels = bytearray(nx * ny * nz * 4)
off = 0
for z in range(nz):
    for y in range(ny):
        for x in range(nx):
            d2 = (x - cx) ** 2 + (y - cy) ** 2 + (z - cz) ** 2
            val = 1000.0 * (1.0 - d2 / r2) if d2 < r2 else 0.0
            struct.pack_into("<f", voxels, off, val)
            off += 4

with gzip.open("/home/jovyan/smoke_brain.nii.gz", "wb") as f:
    f.write(header)
    f.write(voxels)
PY

# Seed a 2-slide notebook for RISE presentation rendering check.
docker exec -i -u jovyan "${NAME}" /opt/conda/bin/python3 - <<'PY' || { echo "  FAIL  could not seed smoke_slides.ipynb"; exit 1; }
import json

nb = {
    "cells": [
        {
            "cell_type": "markdown",
            "id": "slide-1",
            "metadata": {"slideshow": {"slide_type": "slide"}},
            "source": ["# SciDesktop RISE Slide 1\n", "\n", "Rendered by Reveal.js."],
        },
        {
            "cell_type": "markdown",
            "id": "slide-2",
            "metadata": {"slideshow": {"slide_type": "slide"}},
            "source": ["# SciDesktop RISE Slide 2\n", "\n", "Second slide body."],
        },
    ],
    "metadata": {
        "kernelspec": {"display_name": "Python 3 (ipykernel)", "language": "python", "name": "python3"},
        "language_info": {"name": "python"},
    },
    "nbformat": 4,
    "nbformat_minor": 5,
}
with open("/home/jovyan/smoke_slides.ipynb", "w") as f:
    json.dump(nb, f)
PY

args=("http://127.0.0.1:${PORT}" "${TOKEN}")
flavour="$(docker exec "${NAME}" printenv SCIDESKTOP_FLAVOUR 2>/dev/null || true)"
case "${flavour}" in
    omopdesktop) expected_webapps="https://omopapps.sciget.org/" ;;
    neurodesktop) expected_webapps="https://webapps.neurodesk.org/" ;;
    microdesktop) expected_webapps="https://microscopyapps.sciget.org/" ;;
    datadesktop) expected_webapps="https://datascienceapps.sciget.org/" ;;
    dermdesktop) expected_webapps="https://dermatologyapps.sciget.org/" ;;
    genomicsdesktop) expected_webapps="https://genomicsapps.sciget.org/" ;;
    preclinicaldesktop) expected_webapps="https://preclinicalapps.sciget.org/" ;;
    *) expected_webapps="https://webapps.sciget.org/" ;;
esac
if [ -n "${flavour}" ] && docker exec "${NAME}" curl -fsSI --max-time 5 "${expected_webapps}" >/dev/null 2>&1; then
    args+=("--expected-webapps-url=${expected_webapps}")
fi
if [ "${flavour}" = "microdesktop" ]; then
    args+=("--has-webknossos")
fi
if [ "${flavour}" = "datadesktop" ]; then
    args+=("--has-openmetadata")
fi
if [ "${flavour}" = "omopdesktop" ]; then
    args+=("--has-omop-services")
fi
if docker exec "${NAME}" test -f /opt/scidesktop/manifest.d/code-server.json 2>/dev/null; then
    args+=("--has-vscode")
fi
if docker exec "${NAME}" test -f /opt/scidesktop/manifest.d/jupyterlab-myst.json 2>/dev/null; then
    docker exec -i -u jovyan "${NAME}" /opt/conda/bin/python3 - <<'PY' || { echo "  FAIL  could not seed MyST smoke notebooks"; exit 1; }
import json

kmeta = {
    "kernelspec": {"display_name": "Python 3 (ipykernel)", "language": "python", "name": "python3"},
    "language_info": {"name": "python"},
}

def md(src):
    return {"cell_type": "markdown", "metadata": {}, "source": src}

myst_nav = {
    "cells": [
        md("# SciDesktop MyST Navigation Test\n\nIntro."),
        md(
            "## Table of contents\n"
            "1. [Overview (JLab)](#1.-Overview-$E=mc^2$)\n"
            "2. [Next steps (JLab)](#7.-Next-steps)\n"
            "3. [Next steps (MyST)](#id-7-next-steps)\n"
            "4. [Custom label](#custom-target)\n"
        ),
        md("## 1. Overview $E=mc^2$\n\n:::{tip}\nMyST directive rendered cleanly.\n:::\n"),
        *[md(f"## {i}. Filler Section {i}\n\n" + ("Filler paragraph line.\n\n" * 6)) for i in range(2, 7)],
        md("## 7. Next steps\n\n" + ("Target section body.\n\n" * 24)),
        md("(custom-target)=\n## 8. Custom Section\n\n" + ("Custom target body.\n\n" * 24)),
    ],
    "metadata": kmeta,
    "nbformat": 4,
    "nbformat_minor": 5,
}
with open("/home/jovyan/smoke_myst.ipynb", "w") as f:
    json.dump(myst_nav, f)

myst_h2 = {
    "cells": [
        md("Intro text before heading.\n\n## Perturbation study\n\nBody."),
        md("## Second section\n\nMore text."),
    ],
    "metadata": kmeta,
    "nbformat": 4,
    "nbformat_minor": 5,
}
with open("/home/jovyan/smoke_myst_h2.ipynb", "w") as f:
    json.dump(myst_h2, f)

myst_rise = {
    "cells": [
        {
            "cell_type": "markdown",
            "id": "myst-slide-1",
            "metadata": {"slideshow": {"slide_type": "slide"}},
            "source": [
                "Intro line.\n\n## RISE MyST Slide\n\n"
                ":::{tip}\nRISE MyST directive rendered cleanly.\n:::\n"
            ],
        },
    ],
    "metadata": kmeta,
    "nbformat": 4,
    "nbformat_minor": 5,
}
with open("/home/jovyan/smoke_myst_rise.ipynb", "w") as f:
    json.dump(myst_rise, f)

myst_full_windowing = {
    "cells": [
        md("# Full Windowing Navigation\n\n[Jump to far section](#Far-Multi-Target)\n"),
        *[md(f"## Filler {i}\n\n" + ("Windowing spacer paragraph.\n\n" * 10)) for i in range(1, 22)],
        md(
            "## Far Cell Intro\n\n"
            + ("Spacer before second heading.\n\n" * 10)
            + "### Far Multi Target\n\n"
            + ("Bottom spacer.\n\n" * 20)
        ),
    ],
    "metadata": kmeta,
    "nbformat": 4,
    "nbformat_minor": 5,
}
with open("/home/jovyan/smoke_myst_full_windowing.ipynb", "w") as f:
    json.dump(myst_full_windowing, f)
PY
    args+=("--has-myst")
    if [ "${flavour}" = "scidesktop" ]; then
        args+=("--has-myst-full")
    fi
fi
if docker exec "${NAME}" test -f /opt/scidesktop/manifest.d/jupyterlab-niivue.json 2>/dev/null; then
    # A TrackVis tractogram: 60 parallel streamlines of 20 points.
    docker exec -i -u jovyan "${NAME}" /opt/conda/bin/python3 - <<'PY' || { echo "  FAIL  could not seed smoke_tract.trk"; exit 1; }
import struct

header = bytearray(1000)
header[0:6] = b"TRACK\x00"
struct.pack_into("<3h", header, 6, 64, 64, 64)        # dim
struct.pack_into("<3f", header, 12, 1.0, 1.0, 1.0)    # voxel_size
struct.pack_into("<16f", header, 440, 1, 0, 0, -32, 0, 1, 0, -32, 0, 0, 1, -32, 0, 0, 0, 1)  # vox_to_ras
header[948:951] = b"RAS"                              # voxel_order
struct.pack_into("<3i", header, 988, 60, 2, 1000)     # n_count, version, hdr_size
with open("/home/jovyan/smoke_tract.trk", "wb") as f:
    f.write(header)
    for i in range(60):
        f.write(struct.pack("<i", 20))
        for j in range(20):
            f.write(struct.pack("<3f", 12 + 2 * j, 22 + 2 * (i % 10), 26 + 2 * (i // 10)))
open("/home/jovyan/smoke_tract_<b>.trk", "wb").close()
PY
    args+=("--has-niivue")
fi
if docker exec "${NAME}" test -f /opt/scidesktop/manifest.d/jupyterlab-seqeyes.json 2>/dev/null; then
    # A gradient echo sequence written by the image's PyPulseq, whose peak
    # gradients SeqEyes has to show, and files that try to break the viewer.
    peaks="$(docker exec -i -u jovyan "${NAME}" /opt/mrseq-env/bin/python - <<'PY'
import os, pathlib
import pypulseq as pp

sys_ = pp.Opts(max_grad=28, grad_unit="mT/m", max_slew=150, slew_unit="T/m/s")
seq = pp.Sequence(sys_)
rf, gz, _ = pp.make_sinc_pulse(flip_angle=0.26, duration=3e-3, slice_thickness=3e-3, apodization=0.42,
                               time_bw_product=4, system=sys_, return_gz=True, use="excitation")
gx = pp.make_trapezoid("x", flat_area=32 / 0.256, flat_time=3.2e-3, system=sys_)
adc = pp.make_adc(32, duration=gx.flat_time, delay=gx.rise_time, system=sys_)
gx_pre = pp.make_trapezoid("x", area=-gx.area / 2, duration=1e-3, system=sys_)
for i in range(8):
    seq.add_block(rf, gz)
    seq.add_block(gx_pre, pp.make_trapezoid("y", area=(i - 4) / 0.032, duration=1e-3, system=sys_))
    seq.add_block(gx, adc)
    seq.add_block(pp.make_delay(5e-3))
seq.set_definition("FOV", [0.256, 0.256, 3e-3])
seq.set_definition("Name", "smoke")
home = pathlib.Path.home() / "smoke_seq"
home.mkdir()
seq.write(str(home / "gre.seq"))
good = (home / "gre.seq").read_text()

# Code after a closing script tag, in every place a file has text or numbers.
attack = "</script><script>window.PWNED=1</script><img src=x onerror=window.PWNED=1><!--"
lines = good.splitlines()
section, first = "comment", {}
for n, line in enumerate(lines):
    if line.startswith("["):
        section = line.strip("[]").lower()
    elif line and not line.startswith("#"):
        first.setdefault(section, n)
def hostile(name, at, line):
    (home / f"hostile_{name}.seq").write_text("\n".join(lines[:at] + [line] + lines[at + 1:]) + "\n")
for section, n in first.items():
    hostile(section, n, f"{lines[n]} {attack}")
for n in range(first["version"], first["version"] + 3):
    hostile(lines[n].split()[0], n, f"{lines[n].split()[0]} {attack}")
hostile("comment", 0, f"# {attack}")
hostile("section", first["version"] - 1, f"[{attack}]\n[VERSION]")
hostile("name", next(n for n, line in enumerate(lines) if line.startswith("Name ")), f"Name {attack}")
hostile("key", first["definitions"], f"{attack.replace(' ', '/')} 1\n{lines[first['definitions']]}")
hostile("shape_data", next(n for n in range(first["shapes"], len(lines)) if lines[n][:1].isdigit()), attack)
(home / "hostile_<img src=x onerror=window.PWNED=1>.seq").write_text(good)

(home / "empty.seq").write_text("")
(home / "binary.seq").write_bytes(b"\x01pulseq\x02" + os.urandom(2000))
(home / "cut.seq").write_text(good[:good.index("[BLOCKS]")])
# Half a shape: it has blocks, so SeqEyes itself has to report it.
(home / "broken.seq").write_text(good[:good.index("num_samples") + 40])
block = lines[first["blocks"]].split()
many = "\n".join(f"{n} 100" + " 0" * (len(block) - 2) for n in range(1000, 252000))
(home / "many.seq").write_text(good.replace("[BLOCKS]\n", f"[BLOCKS]\n{many}\n", 1))
print("/".join(f"{abs(w[1]).max() / sys_.gamma * 1e3:.3f}" for w in seq.waveforms_and_times()[0][:3]))
PY
    )" || { echo "  FAIL  could not seed smoke_seq"; exit 1; }
    args+=("--seqeyes-peaks=${peaks}")
    args+=("--seqeyes-hostile=$(docker exec "${NAME}" sh -c 'cd /home/jovyan/smoke_seq && ls hostile_*' | paste -sd '|')")
fi
if docker exec "${NAME}" test -f /opt/scidesktop/manifest.d/jupyterlab-freebrowse.json 2>/dev/null; then
    args+=("--has-freebrowse")
fi
if docker exec "${NAME}" test -f /opt/scidesktop/manifest.d/jupyterlab-neuroglancer.json 2>/dev/null; then
    # Seed a synthetic 32x32x32 uint8 OME-Zarr v0.4 volume so Neuroglancer
    # renders real 3D microscopy slices from /files/ behind Jupyter's login.
    docker exec -i -u jovyan "${NAME}" /opt/conda/bin/python3 - <<'PY' || { echo "  FAIL  could not seed smoke_micro.ome.zarr"; exit 1; }
import json, pathlib

root = pathlib.Path("/home/jovyan/smoke_micro.ome.zarr")
(root / "0").mkdir(parents=True, exist_ok=True)
(root / ".zgroup").write_text(json.dumps({"zarr_format": 2}))
(root / ".zattrs").write_text(json.dumps({
    "multiscales": [{
        "version": "0.4",
        "name": "smoke_micro",
        "axes": [
            {"name": "z", "type": "space", "unit": "micrometer"},
            {"name": "y", "type": "space", "unit": "micrometer"},
            {"name": "x", "type": "space", "unit": "micrometer"},
        ],
        "datasets": [{
            "path": "0",
            "coordinateTransformations": [{"type": "scale", "scale": [1.0, 1.0, 1.0]}],
        }],
    }],
    "omero": {
        "channels": [{
            "active": True,
            "color": "00FF88",
            "label": "GFP",
            "window": {"start": 0, "end": 255, "min": 0, "max": 255},
        }],
    },
}))
nx, ny, nz = 32, 32, 32
(root / "0" / ".zarray").write_text(json.dumps({
    "zarr_format": 2,
    "shape": [nz, ny, nx],
    "chunks": [nz, ny, nx],
    "dtype": "|u1",
    "compressor": None,
    "fill_value": 0,
    "order": "C",
    "filters": None,
}))
cx, cy, cz, r2 = nx / 2.0, ny / 2.0, nz / 2.0, 12.0 ** 2
buf = bytearray(nx * ny * nz)
off = 0
for z in range(nz):
    for y in range(ny):
        for x in range(nx):
            d2 = (x - cx) ** 2 + (y - cy) ** 2 + (z - cz) ** 2
            buf[off] = int(255.0 * (1.0 - d2 / r2)) if d2 < r2 else 0
            off += 1
(root / "0" / "0.0.0").write_bytes(buf)
PY
    args+=("--has-neuroglancer")
fi
if docker exec "${NAME}" test -f /opt/scidesktop/manifest.d/ecology-env.json 2>/dev/null; then
    # Seed a notebook with an ipyleaflet map and ecoplots' sample image viewer on
    # the ecology kernel. Neither needs TERN's servers: the label download that
    # importing ecoplots starts goes to a closed port.
    docker exec -i -u jovyan "${NAME}" /opt/conda/bin/python3 - <<'PY' || { echo "  FAIL  could not seed smoke_ecology.ipynb"; exit 1; }
import nbformat

map_cell = """from ipyleaflet import CircleMarker, Map
m = Map(center=(-27.5, 153.0), zoom=5)
m.add(CircleMarker(location=(-27.5, 153.0)))
m"""
viewer_cell = """import base64, io, os
import pandas as pd
from PIL import Image
os.environ["TERNDATA_ECOPLOTS_API_BASE_URL"] = "http://127.0.0.1:9"
from terndata.ecoplots._gui.sample_image_viewer import sample_image_viewer
png = io.BytesIO()
Image.new("RGB", (8, 8), "green").save(png, "PNG")
url = "data:image/png;base64," + base64.b64encode(png.getvalue()).decode()
sample_image_viewer(pd.DataFrame({"sample_images": [[url]], "sample_id": ["S1"]}))"""
cells = [nbformat.v4.new_code_cell(map_cell), nbformat.v4.new_code_cell(viewer_cell)]
kernel = {"display_name": "Ecology (Python 3.13)", "language": "python", "name": "ecology"}
nbformat.write(nbformat.v4.new_notebook(cells=cells, metadata={"kernelspec": kernel}), "/home/jovyan/smoke_ecology.ipynb")
PY
    args+=("--has-ecology")
fi
if docker exec "${NAME}" test -f /opt/scidesktop/manifest.d/neuroimaging-env.json 2>/dev/null; then
    # Seed a notebook with two ipyniivue.NiiVue() widgets on the neuroimaging kernel.
    docker exec -i -u jovyan "${NAME}" /opt/conda/bin/python3 - <<'PY' || { echo "  FAIL  could not seed smoke_ipyniivue.ipynb"; exit 1; }
import json

nb = {
    "cells": [
        {
            "cell_type": "code",
            "execution_count": None,
            "id": "nv-1",
            "metadata": {},
            "outputs": [],
            "source": [
                "from ipyniivue import NiiVue\n",
                "nv1 = NiiVue(height=240)\n",
                "nv1\n",
            ],
        },
        {
            "cell_type": "code",
            "execution_count": None,
            "id": "nv-2",
            "metadata": {},
            "outputs": [],
            "source": [
                "nv2 = NiiVue(height=240)\n",
                "nv2\n",
            ],
        },
    ],
    "metadata": {
        "kernelspec": {"display_name": "Neuroimaging (Python 3.13)", "language": "python", "name": "neuroimaging"},
        "language_info": {"name": "python"},
    },
    "nbformat": 4,
    "nbformat_minor": 5,
}
with open("/home/jovyan/smoke_ipyniivue.ipynb", "w") as f:
    json.dump(nb, f)
PY
    args+=("--has-neuroimaging")
fi

if docker exec "${NAME}" test -f /opt/scidesktop/manifest.d/ai-ready.json 2>/dev/null; then
    args+=("--has-ai-ready")
fi

node_flags=()
if ! node -e 'process.exit(typeof WebSocket === "function" ? 0 : 1)' 2>/dev/null; then
    node_flags+=(--experimental-websocket)
fi

node "${node_flags[@]}" "${HERE}/browser-check.mjs" "${args[@]}"
