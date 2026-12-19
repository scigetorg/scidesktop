#!/bin/bash
# Component test for astra-viewer: verifies federated labextension registration,
# server extension discovery, single-sourced frontend assets, AstraView widget
# and build_graph behavior, and a real Jupyter server under a nested base_url
# checking authentication, graph/run-evidence responses, and path confinement.
set -euo pipefail
python=/opt/conda/bin/python
work="$(mktemp -d)"
server=""
trap 'if [ -n "${server}" ]; then kill "${server}" 2>/dev/null || true; wait "${server}" 2>/dev/null || true; fi; rm -rf "${work}" || true' EXIT

export HOME="${work}/home"
export JUPYTER_RUNTIME_DIR="${work}/runtime"
mkdir -p "${HOME}" "${JUPYTER_RUNTIME_DIR}"

# 1. JupyterLab discovers the federated extension, Jupyter Server config enables
#    serverext, and `pip check` passes with /opt/astra-viewer/lib appended.
"${python}" -c 'import runpy, sys; sys.path.append("/opt/astra-viewer/lib"); sys.argv = ["pip", "check"]; runpy.run_module("pip", run_name="__main__")'
labs="$("${python}" -m jupyter labextension list 2>&1)"
printf '%s\n' "${labs}"
local_labs="$(grep -A 40 '^/usr/local/share/jupyter/labextensions' <<<"${labs}")"
grep -q 'scidesktop-astra-viewer.*enabled.*OK' <<<"${local_labs}" \
    || { echo "scidesktop-astra-viewer labextension not OK" >&2; exit 1; }

cfg="$("${python}" -m jupyter server --show-config 2>/dev/null)"
grep -q "'neurodesk_astra_view.serverext': True" <<<"${cfg}" \
    || { echo "neurodesk_astra_view.serverext not enabled in jupyter server config" >&2; printf '%s\n' "${cfg}" >&2; exit 1; }

# 2. Seed a valid ASTRA 0.1.0 git repo + in-file universe + sibling outside escape symlink.
mkdir -p "${HOME}/demo" "${work}/outside"
cat > "${HOME}/demo/astra.yaml" <<'YAML'
spec_version: "0.1.0"
label: "scidesktop-astra-test"
description: "Synthetic ASTRA analysis for component verification."
inputs:
  raw_data:
    label: "Raw input"
    path: input.txt
decisions:
  threshold:
    label: "Threshold choice"
    rationale: "Controls output summary."
    options:
      low:
        label: "Low threshold"
      high:
        label: "High threshold"
outputs:
  summary:
    label: "Summary output"
    type: data
    format: txt
    inputs: [raw_data]
    decisions: [threshold]
    recipe:
      command: "echo ok > {output}"
      resources: {cpus: 1, memory: "1Gi"}
  score:
    label: "Metric score"
    type: metric
    format: json
    inputs: [raw_data]
    decisions: [threshold]
    recipe:
      command: "echo NaN > {output}"
      resources: {cpus: 1, memory: "1Gi"}
universes:
  low:
    label: "Low threshold universe"
    decisions:
      threshold: low
YAML
printf 'hello\n' > "${HOME}/demo/input.txt"
git -C "${HOME}/demo" init -q
git -C "${HOME}/demo" config user.name "scidesktop test"
git -C "${HOME}/demo" config user.email "test@scidesktop.invalid"
git -C "${HOME}/demo" add astra.yaml input.txt
git -C "${HOME}/demo" commit -qm "Initial ASTRA 0.1.0 spec"
cp -r "${HOME}/demo/." "${work}/outside/"
ln -s "${work}/outside" "${HOME}/escape"
# Confined run directory holding a symlink to an outside manifest (must be rejected).
mkdir -p "${HOME}/escaped-run"
printf '{"runtime":"slurm","outputs":[]}\n' > "${work}/outside/secret-manifest.json"
ln -s "${work}/outside/secret-manifest.json" "${HOME}/escaped-run/run-manifest.json"

# 3. Direct Python API checks: AstraView, build_graph, asset parity, and
#    run-evidence list parity between labextension/lib/index.js and manifest.py.
PYTHONPATH=/opt/astra-viewer/pkg "${python}" - "${HOME}/demo" "${HOME}/escaped-run" /tmp/astra-labextension-index.js <<'PY'
import inspect
import json
import re
import sys
from pathlib import Path

from neurodesk_astra_view import AstraView, build_graph, manifest, serverext
import neurodesk_astra_view.widget as widget_module

demo = Path(sys.argv[1])
escaped_run = Path(sys.argv[2])
index_js = Path(sys.argv[3]).read_text(encoding="utf-8")

# Self-contained SVG renderer with no network loader or vendored Cytoscape.
assert "createElementNS" in widget_module.AstraView._esm
assert "cytoscape" not in widget_module.AstraView._esm.lower()
assert "fetch(" not in widget_module.AstraView._esm
assert 'import("http' not in widget_module.AstraView._esm
assert "import('http" not in widget_module.AstraView._esm

# Single-sourced frontend assets match the anywidget frontend verbatim.
assets = serverext._assets()
assert assets["esm"][1] == widget_module.AstraView._esm
assert assets["css"][1] == widget_module.AstraView._css

# Run-evidence filenames stay synchronized between JS file-browser discovery and manifest.py.
m = re.search(r"ASTRA_RUN_EVIDENCE_NAMES\s*=\s*\[(.*?)\]", index_js, re.S)
assert m, "ASTRA_RUN_EVIDENCE_NAMES not found in labextension/lib/index.js"
js_names = re.findall(r'"([^"]+)"', m.group(1))
py_names = re.findall(r'directory\s*/\s*"([^"]+)"', inspect.getsource(manifest._directory_run_file))
assert py_names and js_names == py_names, (js_names, py_names)

# Escaping symlink inside a run directory is refused by manifest.load_run.
try:
    manifest.load_run(escaped_run, project_root=demo, universe_id="low")
except manifest.RunManifestError as err:
    assert "escapes" in str(err), err
else:
    raise AssertionError("load_run accepted escaping run-manifest.json symlink")

# Spec-only build_graph and AstraView modes (in-file universe id).
spec = demo / "astra.yaml"
universe = "low"
graph = build_graph(spec, universe)
assert graph["errors"] == [], graph["errors"]
assert graph["trust"]["level"] == "spec-only", graph["trust"]
assert [u["id"] for u in graph["meta"]["universes"]] == ["low"], graph["meta"]
for mode in ("flow", "decisions", "evidence"):
    w = AstraView(spec, universe=universe, mode=mode)
    assert w.mode == mode
    assert w.graph["errors"] == []

# Native ASTRA 0.1.0 provenance records (`.astra/records/`) load automatically,
# locally edited bytes surface as stale without failing the graph, and saved
# `lc status --json` snapshots are rejected as standalone run evidence.
import hashlib
from astra import api as astra_api

native_dir = demo.parent / "native-demo"
native_dir.mkdir(parents=True, exist_ok=True)
(native_dir / "input.txt").write_text("hello\n", encoding="utf-8")
(native_dir / "astra.yaml").write_text((demo / "astra.yaml").read_text(encoding="utf-8"), encoding="utf-8")
import subprocess
subprocess.run(["git", "init", "-q"], cwd=native_dir, check=True)
subprocess.run(["git", "config", "user.name", "scidesktop test"], cwd=native_dir, check=True)
subprocess.run(["git", "config", "user.email", "test@scidesktop.invalid"], cwd=native_dir, check=True)
subprocess.run(["git", "add", "astra.yaml", "input.txt"], cwd=native_dir, check=True)
subprocess.run(["git", "commit", "-qm", "init"], cwd=native_dir, check=True)
resolved = astra_api.resolve(native_dir, offline=True)
res = next(r for r in resolved.results if r.id == "summary#low")
out_file = native_dir / res.places[0].file_path
out_file.parent.mkdir(parents=True, exist_ok=True)
payload = b"ok\n"
out_file.write_bytes(payload)
in_bytes = (native_dir / "input.txt").read_bytes()
astra_api.write_records(
    native_dir,
    res,
    "sha256:" + hashlib.sha256(payload).hexdigest(),
    len(payload),
    astra_api.Generation(
        commit=resolved.head,
        environment=astra_api.Environment(iri="urn:test:env"),
        runner=astra_api.Runner(id="lightcone-cli", version="0.6.0"),
        inputs=(astra_api.RecordedInput("raw_data", "sha256:" + hashlib.sha256(in_bytes).hexdigest(), len(in_bytes)),),
        started="2026-12-19T00:00:00.000Z",
        finished="2026-12-19T00:00:01.000Z",
    ),
)
native_graph = build_graph(native_dir / "astra.yaml", "low")
assert native_graph["errors"] == [], native_graph["errors"]
assert native_graph["meta"]["run_source"] == "astra-0.1", native_graph["meta"]
assert native_graph["trust"]["level"] == "executed-unverified", native_graph["trust"]
assert any(n["id"] == "output:root/summary" and n["status"] == "ok" for n in native_graph["nodes"])

# Editing recorded bytes marks the node stale without crashing the graph.
out_file.write_bytes(b"modified\n")
edited_graph = build_graph(native_dir / "astra.yaml", "low")
assert edited_graph["errors"] == [], edited_graph["errors"]
assert any(n["id"] == "output:root/summary" and n["status"] == "stale" for n in edited_graph["nodes"])

# Saved lc 0.6 status snapshots are refused as standalone evidence.
lc_status = native_dir / "status.json"
lc_status.write_text(json.dumps({"environment": "e", "results": [{"id": "summary#low", "state": "ok", "astra": {}}]}), encoding="utf-8")
try:
    manifest.load_run(lc_status, project_root=native_dir, universe_id="low")
except manifest.RunManifestError as err:
    assert "not standalone execution evidence" in str(err), err
else:
    raise AssertionError("load_run accepted raw lc status --json snapshot")

# Adding legacy run evidence (including a non-finite NaN metric) upgrades trust and stays strict JSON.
artifact = demo / "results" / "summary.txt"
artifact.parent.mkdir(parents=True, exist_ok=True)
artifact.write_text("ok\n", encoding="utf-8")
metric_file = demo / "results" / "score.json"
metric_file.write_text('{"value": NaN, "units": "au"}\n', encoding="utf-8")
run_manifest = demo / "run-manifest.json"
run_manifest.write_text(json.dumps({
    "runtime": "slurm",
    "outputs": [
        {
            "output_id": "summary",
            "universe_id": "low",
            "status": "ok",
            "artifact": "results/summary.txt",
        },
        {
            "output_id": "score",
            "universe_id": "low",
            "status": "ok",
            "artifact": "results/score.json",
        },
    ],
}), encoding="utf-8")
ran = build_graph(spec, universe, run_manifest)
assert ran["errors"] == [], ran["errors"]
assert ran["trust"]["level"] == "executed-unverified", ran["trust"]
assert any(n["kind"] == "artifact" for n in ran["nodes"]), ran["nodes"]
json.dumps(ran, allow_nan=False)

# In-directory symlink to a manifest in a subdirectory keeps the run directory
# as the base for relative artifact paths.
subdir_run = demo / "subdir-run"
(subdir_run / "metadata").mkdir(parents=True, exist_ok=True)
(subdir_run / "result.txt").write_text("ok\n", encoding="utf-8")
(subdir_run / "metadata" / "actual.json").write_text(json.dumps({
    "runtime": "slurm",
    "outputs": [{
        "output_id": "summary",
        "universe_id": "low",
        "status": "ok",
        "artifact": "result.txt",
    }],
}), encoding="utf-8")
(subdir_run / "run-manifest.json").symlink_to("metadata/actual.json")
via_subdir_link = build_graph(spec, universe, subdir_run)
assert via_subdir_link["errors"] == [], via_subdir_link["errors"]
assert via_subdir_link["trust"]["level"] == "executed-unverified", via_subdir_link["trust"]
assert any(
    n.get("kind") == "artifact" and (n.get("artifact") or {}).get("path") == "subdir-run/result.txt"
    for n in via_subdir_link["nodes"]
), via_subdir_link["nodes"]
PY

# 4. Real JupyterLab server under a nested base_url.
seed_port="$("${python}" -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')"
base="/user/astra-test/"
token="astra-test-token"
"${python}" -m jupyter lab --no-browser --ip=127.0.0.1 --port="${seed_port}" --ServerApp.port_retries=50 \
    --MCPExtensionApp.mcp_port=0 --ServerApp.base_url="${base}" --IdentityProvider.token="${token}" \
    --ServerApp.root_dir="${HOME}" >"${work}/jupyter.log" 2>&1 &
server=$!

port=""
ready=0
for _ in $(seq 180); do
    if ! kill -0 "${server}" 2>/dev/null; then
        echo "jupyter lab exited before becoming ready" >&2
        break
    fi
    if [ -z "${port}" ]; then
        port="$("${python}" -c 'import glob, json, sys
for p in sorted(glob.glob(sys.argv[1])):
    try:
        d = json.load(open(p))
        if d.get("port"):
            print(d["port"])
            break
    except Exception:
        pass
' "${JUPYTER_RUNTIME_DIR}/jpserver-*.json")"
    fi
    if [ -n "${port}" ] && curl -fsS --max-time 5 -o /dev/null "http://127.0.0.1:${port}${base}api/status?token=${token}" 2>/dev/null; then
        ready=1
        break
    fi
    sleep 1
done
if [ "${ready}" -ne 1 ]; then
    tail -n 60 "${work}/jupyter.log" >&2
    exit 1
fi

PYTHONPATH=/opt/astra-viewer/pkg "${python}" - "http://127.0.0.1:${port}${base}" "${token}" <<'PY'
import json
import re
import sys
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

import neurodesk_astra_view.widget as widget_module

base, token = sys.argv[1:3]

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None

opener = build_opener(NoRedirect)

def fetch(path, auth=token):
    headers = {"Authorization": f"token {auth}"} if auth is not None else {}
    try:
        with opener.open(Request(base + path, headers=headers), timeout=30) as resp:
            return resp.status, resp.headers, resp.read()
    except HTTPError as err:
        return err.code, err.headers, err.read()

# Lab page offers the federated extension and serves its JS bundle.
st, _, body = fetch("lab")
assert st == 200, st
m = re.search(r'<script id="jupyter-config-data" type="application/json">(.*?)</script>', body.decode(), re.S)
assert m, "missing jupyter-config-data"
offered = {e["name"]: e for e in json.loads(m.group(1))["federated_extensions"]}
assert "scidesktop-astra-viewer" in offered, sorted(offered)
load_path = "lab/extensions/scidesktop-astra-viewer/static/" + offered["scidesktop-astra-viewer"]["load"].removeprefix("static/")
st, headers, js_body = fetch(load_path)
assert st == 200 and "javascript" in headers.get("Content-Type", "") and js_body, (st, headers)

# Unauthenticated and wrong-token requests are refused.
for bad_auth in (None, "wrong-token"):
    for endpoint in ("neurodesk-astra-view/graph?spec=demo/astra.yaml",
                     "neurodesk-astra-view/asset/esm",
                     "neurodesk-astra-view/asset/css"):
        st, _, _ = fetch(endpoint, auth=bad_auth)
        assert st in (302, 403), (bad_auth, endpoint, st)

# Authenticated assets match the anywidget frontend verbatim and send Cache-Control: no-cache.
st, headers, esm = fetch("neurodesk-astra-view/asset/esm")
assert st == 200 and "javascript" in headers.get("Content-Type", ""), (st, headers)
assert headers.get("Cache-Control") == "no-cache", headers
assert esm.decode("utf-8") == widget_module.AstraView._esm

st, headers, css = fetch("neurodesk-astra-view/asset/css")
assert st == 200 and "text/css" in headers.get("Content-Type", ""), (st, headers)
assert headers.get("Cache-Control") == "no-cache", headers
assert css.decode("utf-8") == widget_module.AstraView._css

# Authenticated graph endpoint returns strict RFC 8259 JSON (no bare NaN/Infinity).
def reject_nonfinite(token_str):
    raise ValueError(f"nonstandard JSON constant: {token_str}")

st, _, raw = fetch("neurodesk-astra-view/graph?spec=demo/astra.yaml&universe_id=low&run=demo/run-manifest.json")
assert st == 200, st
graph = json.loads(raw, parse_constant=reject_nonfinite)
assert graph["errors"] == [], graph["errors"]
assert graph["trust"]["level"] == "executed-unverified", graph["trust"]
assert [u["id"] for u in graph["meta"]["universes"]] == ["low"], graph["meta"]
score_nodes = [
    n for n in graph["nodes"]
    if n.get("kind") == "artifact" and ((n.get("artifact") or {}).get("preview") or {}).get("kind") == "metric"
]
assert score_nodes and score_nodes[0]["artifact"]["preview"]["value"] == "NaN", graph["nodes"]

# Confinement: traversal, absolute paths, symlink escapes, invalid universe_id,
# and confined run directories containing out-of-root evidence symlinks all return 404.
for bad in (
    "neurodesk-astra-view/graph?spec=../outside/astra.yaml",
    "neurodesk-astra-view/graph?spec=/etc/passwd",
    "neurodesk-astra-view/graph?spec=escape/astra.yaml",
    "neurodesk-astra-view/graph?spec=demo/astra.yaml&universe=escape/universes/low.yaml",
    "neurodesk-astra-view/graph?spec=demo/astra.yaml&universe_id=../outside",
    "neurodesk-astra-view/graph?spec=demo/astra.yaml&run=../outside/run-manifest.json",
    "neurodesk-astra-view/graph?spec=demo/astra.yaml&run=escaped-run",
):
    st, _, _ = fetch(bad)
    assert st == 404, (bad, st)
PY

# 5. Permissions and manifest check.
test -r /opt/scidesktop/manifest.d/astra-viewer.json
if find /opt/astra-viewer /usr/local/share/jupyter/labextensions/scidesktop-astra-viewer \
        /etc/scidesktop/jupyter_server_config.d/astra-viewer.py \
        ! -type l \( -perm /022 -o ! -readable \) -print | grep .; then
    echo "bad permissions on the files above" >&2
    exit 1
fi
echo "astra-viewer: labextension, server extension, widget and confinement checks passed"
