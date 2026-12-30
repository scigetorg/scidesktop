"""The notebook server and image hygiene, on every image.

The full and the flavour checks both run these, on the shared session: the
server answers and loads its extensions and settings, the shared folders stay
traversable, and the image keeps its security baseline.
"""
import json
import re

from harness.probes import http, jupyter_pid_has_no_new_privs
from harness.session import run_once


JUPYTER_AI_SERVER = re.compile(
    r"(jupyter_ai_acp_client|jupyter_ai_persona_manager|jupyter_ai_router|jupyterlab_chat|jupyter_live_content) .*OK")

# Run as root: no apt lists, no sudo or starter-suid, security packages above
# their patched floors, and no SUID/SGID binary or file capability on /.
HYGIENE_PY = r'''
import errno, glob, importlib.metadata as im, os, re, stat
assert not glob.glob("/var/lib/apt/lists/*_Packages*"), "leftover apt package lists"
assert not os.path.exists("/usr/bin/sudo"), "sudo should not be installed"
assert not os.path.exists("/opt/apptainer/libexec/apptainer/bin/starter-suid"), "starter-suid should not be installed"
def ver(pkg, n=2):
    nums = [int(m.group(0)) for m in re.finditer(r"\d+", im.version(pkg))]
    return tuple(nums[:n])
assert ver("PyJWT") >= (2, 10), im.version("PyJWT")
assert ver("cryptography") >= (44, 0), im.version("cryptography")
assert ver("tornado") >= (6, 5), im.version("tornado")
assert ver("fastmcp", 3) >= (3, 4, 10), im.version("fastmcp")
root_dev = os.stat("/").st_dev
suid, caps = [], []
def onerror(err):
    if err.errno != errno.ENOENT:
        raise err
for root, dirs, files in os.walk("/", onerror=onerror):
    kept = []
    for d in dirs:
        dp = os.path.join(root, d)
        try:
            st = os.lstat(dp)
        except FileNotFoundError:
            continue
        if st.st_dev == root_dev and not stat.S_ISLNK(st.st_mode):
            kept.append(d)
    dirs[:] = kept
    for f in files:
        p = os.path.join(root, f)
        try:
            st = os.lstat(p)
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(st.st_mode) or st.st_dev != root_dev:
            continue
        if st.st_mode & (stat.S_ISUID | stat.S_ISGID):
            suid.append(p)
        try:
            if "security.capability" in os.listxattr(p):
                caps.append(p)
        except OSError as exc:
            if exc.errno not in (errno.ENOENT, errno.EOPNOTSUPP):
                raise
assert not suid, f"unexpected SUID/SGID binaries: {suid}"
assert not caps, f"unexpected POSIX file capabilities: {caps}"
'''


def test_server_answers_with_its_settings(session):
    assert session.exec("curl", "-fsS", "-o", "/dev/null", "http://127.0.0.1:8888/api").returncode == 0
    # The server settings are in effect: hidden files are served.
    code, _ = http(session, "/api/contents/.bashrc?content=0")
    assert code == "200"


def test_resource_usage_reports_cpu_and_disk(session):
    """jupyter-resource-usage reports memory, CPU and home-partition disk metrics."""
    code, body = http(session, "/api/metrics/v1")
    assert code == "200", f"/api/metrics/v1 returned {code}: {body[:200]}"
    metrics = json.loads(body)
    assert "rss" in metrics, metrics
    assert isinstance(metrics.get("cpu_percent"), (int, float)), metrics
    assert isinstance(metrics.get("cpu_count"), int) and metrics["cpu_count"] >= 1, metrics
    assert isinstance(metrics.get("disk_used"), int) and metrics["disk_used"] >= 0, metrics
    assert isinstance(metrics.get("disk_total"), int) and metrics["disk_total"] > 0, metrics


def test_docker_healthcheck_ignores_mcp_runtime_record(session):
    run = session.exec("/opt/conda/bin/python", "-", "/etc/jupyter/docker_healthcheck.py", input=r'''
import json
import os
import runpy
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

with TemporaryDirectory() as directory:
    runtime_dir = Path(directory)
    os.environ["JUPYTER_RUNTIME_DIR"] = directory
    base = "http://127.0.0.1:8888"
    (runtime_dir / "jpserver-42.json").write_text(json.dumps({"url": base + "/"}))
    (runtime_dir / "jpserver-mcp-42.json").write_text(json.dumps({"url": base + "/mcp"}))
    glob = Path.glob

    def mcp_first(path, pattern):
        # Directory enumeration order varies across filesystems.
        return iter(sorted(glob(path, pattern), reverse=True))

    with patch.object(Path, "glob", mcp_first):
        runpy.run_path(sys.argv[1])
''')
    assert run.returncode == 0, f"Docker health check: {run.stdout}{run.stderr}"


def test_docker_healthcheck_drops_privileges_from_root(session):
    """The configured HEALTHCHECK command drops to NB_USER via run-as-user even
    when invoked as root (e.g. --user root containers), and docker_healthcheck.py
    itself refuses UID 0 when NB_USER != root."""
    hc = session.exec(
        "/opt/scidesktop/run-as-user", "/opt/conda/bin/python3", "-I", "/etc/jupyter/docker_healthcheck.py",
        user="0",
    )
    assert hc.returncode == 0, f"HEALTHCHECK via run-as-user from root failed: {hc.stdout}{hc.stderr}"
    direct_root = session.exec("/opt/conda/bin/python3", "-I", "/etc/jupyter/docker_healthcheck.py", user="0")
    assert direct_root.returncode != 0 and "refuses to run as root" in (direct_root.stdout + direct_root.stderr), (
        f"docker_healthcheck.py should refuse UID 0 when NB_USER != root: rc={direct_root.returncode} "
        f"out={direct_root.stdout} err={direct_root.stderr}"
    )


def test_jupyter_ai_extensions_load(session):
    """Jupyter AI's chat is part of the page JupyterLab loads, in every image.
    A persona appears in it for each coding agent an image has."""
    # NOT TESTED: OPENING A JUPYTER AI CHAT AND ITS AGENT PERSONAS. THAT NEEDS A BROWSER.
    _, page = http(session, "/lab")
    missing = [name for name in ("jupyterlab-chat-extension", "@jupyter-ai/acp-client", "@jupyter-ai/persona-manager")
               if f'"name": "{name}"' not in page]
    assert not missing, f"/lab does not load {missing}"

    run = session.sh("jupyter server extension list")
    listing = run.stdout + run.stderr
    loaded = [line for line in listing.splitlines() if JUPYTER_AI_SERVER.search(line)]
    assert len(loaded) == 5, f"5 Jupyter AI server extensions OK, got:\n{listing}"


def test_shared_folders_traversable(session):
    """A linked layer once made /usr/local/share unreadable."""
    folders = ["/usr/local/share", "/usr/local/bin", "/usr/local/etc", "/etc/profile.d", "/opt"]
    closed = session.out(f'for d in {" ".join(folders)}; do [ -x "$d" ] || echo "$d"; done', login=False)
    assert closed == ""


def test_systemd_installed(session):
    run = session.exec("/usr/bin/dpkg-query", "-W", "-f=${db:Status-Status}", "systemd")
    assert run.returncode == 0 and run.stdout.strip() == "installed", (
        f"systemd package status: {run.stdout}{run.stderr}"
    )


def test_webknossos_launcher_link_only_in_microdesktop(session):
    """SCIDESKTOP_WEBKNOSSOS_URL registers a WEBKNOSSOS tile only in microdesktop."""
    flavour = session.exec("printenv", "SCIDESKTOP_FLAVOUR").stdout.strip()
    run = session.exec("/opt/conda/bin/python", "-c", """
import sys
sys.path.append("/opt/launcher-links/lib")
from scidesktop_launcher_links.handlers import collect_links

flavour = sys.argv[1]
links = collect_links(environ={"SCIDESKTOP_WEBKNOSSOS_URL": "https://webknossos.example.org/jh-auth/login"})
wk_links = [l for l in links if l["id"] == "webknossos"]
if flavour == "microdesktop":
    assert len(wk_links) == 1, links
    assert wk_links[0]["title"] == "WEBKNOSSOS", links
    assert wk_links[0]["icon"] == "webknossos", links
else:
    assert wk_links == [], f"unexpected WEBKNOSSOS link in {flavour}: {links}"
""", flavour)
    assert run.returncode == 0, f"webknossos flavour gating ({flavour}): {run.stdout}{run.stderr}"


def test_openmetadata_launcher_link_only_in_enabled_flavours(session):
    """SCIDESKTOP_OPENMETADATA_URL registers an OpenMetadata tile only in datadesktop and microdesktop."""
    flavour = session.exec("printenv", "SCIDESKTOP_FLAVOUR").stdout.strip()
    run = session.exec("/opt/conda/bin/python", "-c", """
import sys
sys.path.append("/opt/launcher-links/lib")
from scidesktop_launcher_links.handlers import collect_links

flavour = sys.argv[1]
links = collect_links(environ={"SCIDESKTOP_OPENMETADATA_URL": "https://openmetadata.example.org"})
om_links = [l for l in links if l["id"] == "openmetadata"]
if flavour in {"datadesktop", "microdesktop"}:
    assert len(om_links) == 1, links
    assert om_links[0]["title"] == "OpenMetadata", links
    assert om_links[0]["icon"] == "openmetadata", links
else:
    assert om_links == [], f"unexpected OpenMetadata link in {flavour}: {links}"
""", flavour)
    assert run.returncode == 0, f"openmetadata flavour gating ({flavour}): {run.stdout}{run.stderr}"


def test_omop_launcher_links_only_in_omopdesktop(session):
    """SCIDESKTOP_{ATLAS,ARES,DATA2EVIDENCE,HECATE,SHINY}_URL register OHDSI tiles only in omopdesktop."""
    flavour = session.exec("printenv", "SCIDESKTOP_FLAVOUR").stdout.strip()
    run = session.exec("/opt/conda/bin/python", "-c", """
import sys
sys.path.append("/opt/launcher-links/lib")
from scidesktop_launcher_links.handlers import collect_links

flavour = sys.argv[1]
env = {
    "SCIDESKTOP_ATLAS_URL": "https://atlas.example.org/atlas",
    "SCIDESKTOP_ARES_URL": "https://ares.example.org",
    "SCIDESKTOP_DATA2EVIDENCE_URL": "https://d2e.example.org",
    "SCIDESKTOP_HECATE_URL": "https://hecate.example.org",
    "SCIDESKTOP_SHINY_URL": "https://shiny.example.org",
}
expected_ids = ["atlas", "ares", "data2evidence", "hecate", "ohdsi-shiny"]
links = [l for l in collect_links(environ=env) if l["id"] in expected_ids]
if flavour == "omopdesktop":
    assert [l["id"] for l in links] == expected_ids, links
else:
    assert links == [], f"unexpected OMOP launcher links in {flavour}: {links}"
""", flavour)
    assert run.returncode == 0, f"omop launcher flavour gating ({flavour}): {run.stdout}{run.stderr}"


def test_webapps_launcher_link_mapping_and_offline_gating(session, ref):
    """Every image maps its SCIDESKTOP_FLAVOUR to its SciGet/Neurodesk Webapps
    catalogue when online, and hides the tile when the container has no internet."""
    flavour = session.exec("printenv", "SCIDESKTOP_FLAVOUR").stdout.strip()
    run = session.exec("/opt/conda/bin/python", "-c", """
import sys
sys.path.append("/opt/launcher-links/lib")
from scidesktop_launcher_links.handlers import collect_links

expected = {
    "omopdesktop": "https://omopapps.sciget.org/",
    "neurodesktop": "https://webapps.neurodesk.org/",
    "microdesktop": "https://microscopyapps.sciget.org/",
    "datadesktop": "https://datascienceapps.sciget.org/",
    "dermdesktop": "https://dermatologyapps.sciget.org/",
    "genomicsdesktop": "https://genomicsapps.sciget.org/",
    "preclinicaldesktop": "https://preclinicalapps.sciget.org/",
    "scidesktop": "https://webapps.sciget.org/",
    "ecodesktop": "https://webapps.sciget.org/",
    "molecularimagingdesktop": "https://webapps.sciget.org/",
    "molecularmodelingdesktop": "https://webapps.sciget.org/",
    "engineeringdesktop": "https://webapps.sciget.org/",
    "astronomydesktop": "https://webapps.sciget.org/",
    "mrseqdesktop": "https://webapps.sciget.org/",
}
flavour = sys.argv[1]
want_url = expected.get(flavour, "https://webapps.sciget.org/")

online = [
    l for l in collect_links(
        environ={"SCIDESKTOP_FLAVOUR": flavour},
        connectivity_check=lambda _u: True,
    )
    if l["id"] == "webapps"
]
assert len(online) == 1, online
assert online[0]["title"] == "Webapps", online
assert online[0]["url"] == want_url, (flavour, online)
assert online[0]["icon"] == "webapps", online
assert online[0]["category"] == "Scidesktop", online

offline = [
    l for l in collect_links(
        environ={"SCIDESKTOP_FLAVOUR": flavour},
        connectivity_check=lambda _u: False,
    )
    if l["id"] == "webapps"
]
assert offline == [], (flavour, offline)
""", flavour)
    assert run.returncode == 0, f"webapps launcher mapping ({flavour}): {run.stdout}{run.stderr}"

    # Verify the real connectivity probe hides the Webapps tile with --network=none.
    offline_run = run_once(
        ref,
        """/opt/conda/bin/python - <<'PY'
import sys
sys.path.append("/opt/launcher-links/lib")
from scidesktop_launcher_links.handlers import collect_links

links = [l for l in collect_links() if l["id"] == "webapps"]
assert links == [], f"expected webapps tile hidden without network, got {links}"
print("WEBAPPS_OFFLINE_OK")
PY""",
        options=["--network", "none", "-e", "SCIDESKTOP_SLURM=no", "-e", "SCIDESKTOP_SCIGET_REFRESH=no"],
    )
    assert offline_run.returncode == 0 and "WEBAPPS_OFFLINE_OK" in offline_run.stdout, (
        f"webapps offline probe ({flavour}): {offline_run.stdout}{offline_run.stderr}"
    )


def test_getting_started_notebook(session):
    """Every image seeds the Sciget-branded ~/getting-started.ipynb with a
    valid installed kernel, exposed to Sciget Helpers."""
    run = session.exec("/opt/conda/bin/python", "-c", """
import json, subprocess
from pathlib import Path

nb_path = Path.home() / "getting-started.ipynb"
assert nb_path.is_file(), f"missing {nb_path}"
nb = json.loads(nb_path.read_text(encoding="utf-8"))
assert nb.get("nbformat") == 4 and nb.get("cells"), nb
intro = "".join(nb["cells"][0].get("source", []))
assert intro.startswith("# Getting Started with Sciget\\n"), intro[:120]
assert "Getting Started with Neurodesktop" not in intro, intro
kspec = (nb.get("metadata") or {}).get("kernelspec", {}).get("name")
specs = json.loads(subprocess.check_output(["jupyter", "kernelspec", "list", "--json"], text=True))["kernelspecs"]
assert kspec in specs, f"notebook kernel {kspec!r} not in installed kernels {sorted(specs)}"
""")
    assert run.returncode == 0, f"getting-started.ipynb: {run.stdout}{run.stderr}"
    code, body = http(session, "/scigethelpers/api/overview")
    assert code == "200", f"/scigethelpers/api/overview returned {code}"
    overview = json.loads(body)
    assert (overview.get("links") or {}).get("getting_started") == "getting-started.ipynb", overview


def test_image_hygiene(session):
    run = session.exec("/opt/conda/bin/python", "-c", HYGIENE_PY, user="root")
    assert run.returncode == 0, f"image hygiene: {run.stdout}{run.stderr}"
    assert jupyter_pid_has_no_new_privs(session)
