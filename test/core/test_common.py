"""The notebook server and image hygiene, on every image.

The full and the flavour checks both run these, on the shared session: the
server answers and loads its extensions and settings, the shared folders stay
traversable, and the image keeps its security baseline.
"""
import json
import re

from harness.probes import http, jupyter_pid_has_no_new_privs


JUPYTER_AI_SERVERS = {
    "jupyter_ai_acp_client", "jupyter_ai_persona_manager", "jupyter_ai_router", "jupyterlab_chat", "jupyter_live_content",
}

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


def test_docker_healthcheck_handles_base_path_https_and_unix_socket(session):
    """docker_healthcheck.py probes base paths, self-signed HTTPS, ignores HTTP proxies,
    skips non-HTTP(S) UNIX socket URLs, and rejects 5xx status codes."""
    run = session.exec("/opt/conda/bin/python", "-", "/etc/jupyter/docker_healthcheck.py", input=r'''
import http.server
import json
import os
import runpy
import ssl
import subprocess
import sys
import threading
import urllib.error
from pathlib import Path
from tempfile import TemporaryDirectory

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass
    def do_GET(self):
        if self.path == "/user/alice%20test/api":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"version":"test"}')
        else:
            self.send_response(503)
            self.end_headers()

with TemporaryDirectory() as tmp:
    tmp_path = Path(tmp)
    rt = tmp_path / "rt"
    rt.mkdir()
    for k in ("NO_PROXY", "no_proxy"):
        os.environ.pop(k, None)
    os.environ["JUPYTER_RUNTIME_DIR"] = str(rt)
    os.environ["HTTP_PROXY"] = "http://127.0.0.1:1"
    os.environ["HTTPS_PROXY"] = "http://127.0.0.1:1"
    os.environ["http_proxy"] = "http://127.0.0.1:1"
    os.environ["https_proxy"] = "http://127.0.0.1:1"

    # 1. Non-HTTP(S) UNIX socket URL exits cleanly with 0.
    (rt / "jpserver-1.json").write_text(json.dumps({"url": "http+unix://%2Ftmp%2Fj.sock/"}))
    exited_zero = False
    try:
        runpy.run_path(sys.argv[1])
    except SystemExit as exc:
        assert exc.code == 0, exc
        exited_zero = True
    assert exited_zero, "expected non-HTTP(S) URL to exit(0)"

    # 2. Self-signed HTTPS with base path + space succeeds while proxies are ignored.
    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    subprocess.run([
        "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
        "-keyout", str(key), "-out", str(cert), "-days", "1", "-subj", "/CN=127.0.0.1",
    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(certfile=str(cert), keyfile=str(key))
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        (rt / "jpserver-1.json").write_text(json.dumps({"url": f"https://127.0.0.1:{port}/user/alice test/"}))
        ok_exit = False
        try:
            runpy.run_path(sys.argv[1])
            ok_exit = True
        except SystemExit as exc:
            assert exc.code == 0, exc
            ok_exit = True
        assert ok_exit, "expected HTTPS healthcheck with space in path to succeed"
        # 3. Non-200 status raises an error reporting HTTP 503.
        (rt / "jpserver-1.json").write_text(json.dumps({"url": f"https://127.0.0.1:{port}/bad/"}))
        got_503 = False
        try:
            runpy.run_path(sys.argv[1])
        except (urllib.error.HTTPError, RuntimeError) as exc:
            assert "503" in str(exc), exc
            got_503 = True
        assert got_503, "expected HTTP 503 failure for non-200 healthcheck"
        # 4. A newer malformed stale URL falls through to a healthy subsequent record.
        (rt / "jpserver-1.json").unlink()
        good_rec = rt / "jpserver-999998.json"
        bad_rec = rt / "jpserver-999999.json"
        good_rec.write_text(json.dumps({"url": f"https://127.0.0.1:{port}/user/alice test/"}))
        bad_rec.write_text(json.dumps({"url": "http://[bad/"}))
        os.utime(good_rec, (1_700_000_000, 1_700_000_000))
        os.utime(bad_rec, (1_800_000_000, 1_800_000_000))
        fallback_ok = False
        try:
            runpy.run_path(sys.argv[1])
            fallback_ok = True
        except SystemExit as exc:
            assert exc.code == 0, exc
            fallback_ok = True
        assert fallback_ok, "expected malformed stale URL to fall through to healthy record"
    finally:
        server.shutdown()
''')
    assert run.returncode == 0, f"Docker healthcheck matrix: {run.stdout}{run.stderr}"


def test_start_notebook_dispatch(session):
    """start-notebook.py execs sibling jupyter-<cmd> directly only for the packaged
    jupyter dispatcher, preserves custom jupyter wrappers on PATH, falls back when
    absent or RESTARTABLE=yes, and dispatches to start-singleuser.py on JUPYTERHUB_API_TOKEN."""
    run = session.exec("/opt/conda/bin/python", "-", "/usr/local/bin/start-notebook.py", input=r'''
import os
import runpy
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

script = sys.argv[1]
packaged_jupyter = Path(sys.prefix) / "bin" / "jupyter"
packaged_lab = Path(sys.prefix) / "bin" / "jupyter-lab"
assert packaged_jupyter.is_file() and packaged_lab.is_file()

def run_case(env_updates, argv_tail):
    recorded = {}
    def fake_execvp(file, args):
        recorded["file"] = file
        recorded["args"] = list(args)
        raise SystemExit(0)
    with patch.dict(os.environ, env_updates, clear=False), \
         patch.object(sys, "argv", [script, *argv_tail]), \
         patch.object(os, "execvp", side_effect=fake_execvp):
        try:
            runpy.run_path(script)
        except SystemExit:
            pass
    return recorded

for k in ("JUPYTERHUB_API_TOKEN", "RESTARTABLE", "DOCKER_STACKS_JUPYTER_CMD", "NOTEBOOK_ARGS"):
    os.environ.pop(k, None)

# 1. Packaged jupyter on PATH resolves sibling jupyter-lab directly.
r = run_case({"NOTEBOOK_ARGS": "--port 9999"}, ["--no-browser"])
assert r["file"] == str(packaged_lab.resolve()), r
assert r["args"] == [str(packaged_lab.resolve()), "--port", "9999", "--no-browser"], r

# 2. Missing sibling falls back to `jupyter <cmd>`.
r = run_case({"DOCKER_STACKS_JUPYTER_CMD": "customsub"}, ["--flag"])
assert r["file"] == "jupyter" and r["args"] == ["jupyter", "customsub", "--flag"], r

# 3. RESTARTABLE=yes preserves run-one-constantly jupyter <cmd>.
r = run_case({"RESTARTABLE": "yes"}, ["--flag"])
assert r["file"] == "run-one-constantly" and r["args"] == ["run-one-constantly", "jupyter", "lab", "--flag"], r

# 4. JUPYTERHUB_API_TOKEN delegates to /usr/local/bin/start-singleuser.py.
r = run_case({"JUPYTERHUB_API_TOKEN": "tok"}, ["--debug"])
assert r["file"] == "/usr/local/bin/start-singleuser.py" and r["args"] == ["/usr/local/bin/start-singleuser.py", "--debug"], r

# 5. Custom `jupyter` wrapper on PATH (even with sibling `jupyter-lab`) is NOT bypassed.
with TemporaryDirectory() as tmp:
    custom_dir = Path(tmp)
    wrapper = custom_dir / "jupyter"
    wrapper.write_text("#!/bin/sh\necho CUSTOM_JUPYTER_WRAPPER \"$@\"\n")
    wrapper.chmod(0o755)
    sibling = custom_dir / "jupyter-lab"
    sibling.write_text("#!/bin/sh\necho WRONG_SIBLING \"$@\"\n")
    sibling.chmod(0o755)
    env = dict(os.environ, PATH=f"{custom_dir}:{os.environ['PATH']}")
    out = subprocess.check_output([sys.executable, script, "--probe"], env=env, text=True)
    assert "CUSTOM_JUPYTER_WRAPPER lab --probe" in out, out
    assert "WRONG_SIBLING" not in out, out

# 6. Activated virtualenv with its own python, custom `jupyter`, and sibling `jupyter-lab`
#    is NOT bypassed when start-notebook.py runs via its `#!/usr/bin/env python` shebang.
with TemporaryDirectory() as tmp:
    venv_dir = Path(tmp) / "venv"
    venv_bin = venv_dir / "bin"
    venv_bin.mkdir(parents=True)
    (venv_dir / "pyvenv.cfg").write_text(f"home = {Path(sys.executable).parent}\ninclude-system-site-packages = false\n")
    (venv_bin / "python").symlink_to(sys.executable)
    wrapper = venv_bin / "jupyter"
    wrapper.write_text("#!/bin/sh\necho CUSTOM_VENV_WRAPPER \"$@\"\n")
    wrapper.chmod(0o755)
    sibling = venv_bin / "jupyter-lab"
    sibling.write_text("#!/bin/sh\necho WRONG_VENV_SIBLING \"$@\"\n")
    sibling.chmod(0o755)
    env = dict(os.environ, PATH=f"{venv_bin}:{os.environ['PATH']}")
    out = subprocess.check_output([script, "--probe"], env=env, text=True)
    assert "CUSTOM_VENV_WRAPPER lab --probe" in out, out
    assert "WRONG_VENV_SIBLING" not in out, out
''')
    assert run.returncode == 0, f"start-notebook dispatch: {run.stdout}{run.stderr}"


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
    code, page = http(session, "/lab")
    assert code == "200", page[:300]
    missing = [name for name in ("jupyterlab-chat-extension", "@jupyter-ai/acp-client", "@jupyter-ai/persona-manager")
               if f'"name": "{name}"' not in page]
    assert not missing, f"/lab does not load {missing}"

    run = session.sh("jupyter server extension list")
    listing = run.stdout + run.stderr
    loaded = set(re.findall(r"\b(\w+) [^\n]*OK", listing))
    missing = JUPYTER_AI_SERVERS - loaded
    assert run.returncode == 0 and not missing, f"missing {missing} in server extensions:\n{listing}"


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


def test_version_manifest_complete(session):
    """The notebook user can read each component's metadata and sees it in Sciget Helpers."""
    run = session.exec("python3", "-c", """
import json
from pathlib import Path

files = list(Path("/opt/scidesktop/manifest.d").glob("*.json"))
for path in files:
    json.loads(path.read_text())
print(json.dumps(sorted(path.stem for path in files)))
""")
    assert run.returncode == 0, run.stderr
    names = json.loads(run.stdout)
    required = {"os-ubuntu", "startup", "jupyter-env", "selkies", "apptainer", "lmod", "sciget", "slurm", "launcher-links"}
    assert required <= set(names), required - set(names)
    code, body = http(session, "/scigethelpers/api/overview")
    assert code == "200", body[:300]
    assert sorted(json.loads(body)["info"]["components"]) == names


def test_eessi_terminal_launchers_disable_server(session):
    """A terminal reusing another process would lose the module environment."""
    run = session.exec("python3", "-c", """
from configparser import ConfigParser
from pathlib import Path
import shlex

terminals = set()
for path in Path("/etc/scidesktop/eessi-apps.d").glob("*.desktop"):
    entry = ConfigParser(interpolation=None)
    entry.read(path)
    argv = shlex.split(entry["Desktop Entry"]["Exec"])
    for i, word in enumerate(argv):
        if Path(word).name == "xfce4-terminal":
            terminals.add(path.stem)
            options = argv[i+1:]
            assert "--disable-server" in options, (path, argv)
            for end in ("-e", "-x", "--", "--execute", "--command"):
                if end in options:
                    assert options.index("--disable-server") < options.index(end), (path, argv)
assert {"eessi-r", "eessi-julia"} <= terminals, terminals
""")
    assert run.returncode == 0, run.stderr


def test_offline_launcher_shows_only_configured_services_for_this_image(session, new_session):
    """Explicit service URLs work offline. The auto-detected Webapps tile needs a network."""
    services = [
        ("CLOWDER", "clowder", "Clowder", "external", {"microdesktop"}),
        ("OPENMETADATA", "openmetadata", "OpenMetadata", "openmetadata", {"datadesktop", "microdesktop"}),
        ("WEBKNOSSOS", "webknossos", "WEBKNOSSOS", "webknossos", {"microdesktop"}),
        ("ATLAS", "atlas", "ATLAS 3", "compass", {"omopdesktop"}),
        ("ARES", "ares", "Ares", "metrics", {"omopdesktop"}),
        ("DATA2EVIDENCE", "data2evidence", "Data2Evidence", "pipeline", {"omopdesktop"}),
        ("HECATE", "hecate", "Hecate", "search", {"omopdesktop"}),
        ("SHINY", "ohdsi-shiny", "OHDSI Shiny", "dashboard", {"omopdesktop"}),
    ]

    def launcher_links(running):
        code, body = http(running, "/scidesktop-launcher-links/links")
        assert code == "200", body[:300]
        return json.loads(body)["links"]

    ids = {name for _, name, *_ in services}
    assert not [link for link in launcher_links(session) if link["id"] in ids]

    env = {f"SCIDESKTOP_{key}_URL": f"https://example.org/{key}" for key, *_ in services}
    docs = {"id": "local-docs", "title": "Docs", "url": "https://example.org/docs"}
    env.update(SCIDESKTOP_LAUNCHER_LINKS=json.dumps([docs]), SCIDESKTOP_SLURM="no", SCIDESKTOP_SCIGET_REFRESH="no")
    s = new_session(env=env, options=["--network", "none"])
    flavour = s.out("printenv SCIDESKTOP_FLAVOUR", login=False)
    actual = [(link["id"], link["title"], link["icon"], link["url"]) for link in launcher_links(s)
              if link["id"] in ids | {"webapps", docs["id"]}]
    expected = [(name, title, icon, env[f"SCIDESKTOP_{key}_URL"])
                for key, name, title, icon, images in services if flavour in images]
    expected.append((docs["id"], docs["title"], "external", docs["url"]))
    assert actual == expected, (flavour, actual, expected)


def test_webapps_launcher_uses_the_installed_catalogue(session):
    """Check the default URL the assembled image would probe, without an external request."""
    flavour = session.out("printenv SCIDESKTOP_FLAVOUR", login=False)
    expected = {
        "omopdesktop": "https://omopapps.sciget.org/",
        "neurodesktop": "https://webapps.neurodesk.org/",
        "microdesktop": "https://microscopyapps.sciget.org/",
        "datadesktop": "https://datascienceapps.sciget.org/",
        "dermdesktop": "https://dermatologyapps.sciget.org/",
        "genomicsdesktop": "https://genomicsapps.sciget.org/",
        "preclinicaldesktop": "https://preclinicalapps.sciget.org/",
    }
    run = session.exec("/opt/conda/bin/python", "-c", """
import json, sys
sys.path.append("/opt/launcher-links/lib")
from scidesktop_launcher_links.handlers import collect_links

probed = []
links = collect_links(connectivity_check=lambda url: probed.append(url) or True)
print(json.dumps([probed, [link for link in links if link["id"] == "webapps"]]))
""")
    assert run.returncode == 0, run.stderr
    probed, (tile,) = json.loads(run.stdout)
    assert probed == [tile["url"]] == [expected.get(flavour, "https://webapps.sciget.org/")]
    assert tile["caption"].endswith(" Webapps in a new browser tab")
    assert (tile["title"], tile["category"], tile["icon"]) == ("Webapps", "Scidesktop", "webapps")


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
