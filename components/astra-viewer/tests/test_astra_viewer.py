"""ASTRA provenance viewer (components/astra-viewer) in a running image:
verifies both the notebook widget API (`from neurodesk_astra_view import
AstraView` on /opt/conda/bin/python without PYTHONPATH) and the JupyterLab
file-browser extension + authenticated server extension under a nested base_url.
"""
import textwrap

from harness.session import TOKEN

CHECK_SCRIPT = textwrap.dedent("""\
    import importlib.util
    import json
    import re
    import subprocess
    import sys
    from pathlib import Path
    from urllib.error import HTTPError
    from urllib.request import HTTPRedirectHandler, Request, build_opener

    # 1. Delta deps stay off global sys.path until neurodesk_astra_view is imported.
    assert "/opt/astra-viewer/lib" not in sys.path, sys.path
    assert importlib.util.find_spec("rdflib") is None

    # Notebook API works directly on /opt/conda/bin/python with no PYTHONPATH.
    from neurodesk_astra_view import AstraView, build_graph
    import neurodesk_astra_view.widget as widget_module

    base, token = sys.argv[1:3]
    home = Path.home()
    demo = home / "astra-smoke-demo"
    demo.mkdir(parents=True, exist_ok=True)
    (demo / "input.txt").write_text("hello\\n", encoding="utf-8")
    (demo / "astra.yaml").write_text(
        'spec_version: "0.1.0"\\n'
        'label: "scidesktop-astra-smoke"\\n'
        'description: "Smoke test ASTRA spec"\\n'
        'inputs:\\n'
        '  raw_data:\\n'
        '    label: "Raw input"\\n'
        '    path: input.txt\\n'
        'decisions:\\n'
        '  threshold:\\n'
        '    label: "Threshold choice"\\n'
        '    rationale: "Controls output summary."\\n'
        '    options:\\n'
        '      low:\\n'
        '        label: "Low"\\n'
        'outputs:\\n'
        '  summary:\\n'
        '    label: "Summary"\\n'
        '    type: data\\n'
        '    format: txt\\n'
        '    inputs: [raw_data]\\n'
        '    decisions: [threshold]\\n'
        '    recipe:\\n'
        '      command: "echo ok > {output}"\\n'
        '      resources: {cpus: 1, memory: "1Gi"}\\n'
        'universes:\\n'
        '  low:\\n'
        '    label: "Low threshold universe"\\n'
        '    decisions:\\n'
        '      threshold: low\\n',
        encoding="utf-8",
    )
    subprocess.run(["git", "init", "-q"], cwd=demo, check=True)
    subprocess.run(["git", "config", "user.name", "scidesktop test"], cwd=demo, check=True)
    subprocess.run(["git", "config", "user.email", "test@scidesktop.invalid"], cwd=demo, check=True)
    subprocess.run(["git", "add", "astra.yaml", "input.txt"], cwd=demo, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=demo, check=True)
    (demo / "results").mkdir(parents=True, exist_ok=True)
    (demo / "results" / "summary.txt").write_text("ok\\n", encoding="utf-8")
    (demo / "run-manifest.json").write_text(json.dumps({
        "runtime": "slurm",
        "outputs": [{
            "output_id": "summary",
            "universe_id": "low",
            "status": "ok",
            "artifact": "results/summary.txt",
        }],
    }), encoding="utf-8")

    widget = AstraView(demo / "astra.yaml", universe="low")
    assert widget.graph["errors"] == [], widget.graph["errors"]
    assert build_graph(demo / "astra.yaml", "low")["trust"]["level"] == "spec-only"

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

    # 2. Federated extension is offered and its bundle contains viewer registrations.
    st, _, body = fetch("lab")
    assert st == 200, st
    m = re.search(r'<script id="jupyter-config-data" type="application/json">(.*?)</script>', body.decode(), re.S)
    assert m, "missing jupyter-config-data"
    offered = {e["name"]: e for e in json.loads(m.group(1))["federated_extensions"]}
    assert "scidesktop-astra-viewer" in offered, sorted(offered)
    static_dir = Path("/usr/local/share/jupyter/labextensions/scidesktop-astra-viewer/static")
    bundle = "\\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in static_dir.glob("*.js"))
    for needle in ("astra-yaml", "ASTRA Viewer", "neurodesk-astra-view",
                   "run-manifest.json", "manifest.json", "status.json", "ro-crate-metadata.json"):
        assert needle in bundle, needle

    # 3. Endpoints require auth, match widget assets, render graph + run evidence, and confine paths.
    for endpoint in ("neurodesk-astra-view/graph?spec=astra-smoke-demo/astra.yaml",
                     "neurodesk-astra-view/asset/esm",
                     "neurodesk-astra-view/asset/css"):
        st, _, _ = fetch(endpoint, auth=None)
        assert st in (302, 403), (endpoint, st)

    st, _, esm = fetch("neurodesk-astra-view/asset/esm")
    assert st == 200 and esm.decode("utf-8") == widget_module.AstraView._esm
    st, _, css = fetch("neurodesk-astra-view/asset/css")
    assert st == 200 and css.decode("utf-8") == widget_module.AstraView._css

    st, _, raw = fetch(
        "neurodesk-astra-view/graph?spec=astra-smoke-demo/astra.yaml"
        "&universe_id=low"
        "&run=astra-smoke-demo/run-manifest.json"
    )
    assert st == 200, st
    graph = json.loads(raw)
    assert graph["errors"] == [], graph["errors"]
    assert graph["trust"]["level"] == "executed-unverified", graph["trust"]

    st, _, _ = fetch("neurodesk-astra-view/graph?spec=/etc/passwd")
    assert st == 404, st
    print("ASTRA_VIEWER_OK")
""")


def test_astra_viewer_widget_and_endpoints(new_session):
    s = new_session(cpus=2, memory="2g", base_url="/user/smoke/")
    run = s.exec("/opt/conda/bin/python3", "-", f"http://127.0.0.1:8888{s.base_url}", TOKEN,
                 input=CHECK_SCRIPT)
    assert run.returncode == 0, run.stdout + run.stderr
    assert "ASTRA_VIEWER_OK" in run.stdout, run.stdout + run.stderr
