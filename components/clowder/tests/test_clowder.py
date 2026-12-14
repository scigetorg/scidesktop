"""The clowder CLI component (components/clowder) in an assembled image.

Checks the command on PATH in a login shell, the optional SCIDESKTOP_CLOWDER_URL
launcher tile drop-in, an offline mock Clowder v1/v2 pull & push roundtrip,
profile storage in $HOME, and foreign-UID profile ownership refusal.
"""

from __future__ import annotations

import json

from harness.session import NB_USER


def test_clowder_cli_on_path_and_manifest(session):
    ver = session.sh("clowder --version")
    assert ver.returncode == 0 and ver.stdout.strip().startswith("clowder "), ver.stdout + ver.stderr
    help_out = session.sh("clowder --help")
    assert help_out.returncode == 0
    for subcmd in ("profile", "check", "ls", "pull", "push"):
        assert subcmd in help_out.stdout, help_out.stdout
    manifest = session.sh("cat /opt/scidesktop/manifest.d/clowder.json")
    data = json.loads(manifest.stdout)
    assert isinstance(data.get("cli_sha256"), str) and len(data["cli_sha256"]) == 64, data


def test_clowder_launcher_link_dropin(session):
    run = session.exec(
        "/opt/conda/bin/python3",
        "-c",
        """
import sys
sys.path.append("/opt/launcher-links/lib")
from scidesktop_launcher_links.handlers import collect_links

def clowder_links(env):
    return [link for link in collect_links(environ=env) if link["id"] == "clowder"]

assert clowder_links({}) == []
links = clowder_links({"SCIDESKTOP_CLOWDER_URL": "https://clowder.example.org/v2"})
assert len(links) == 1, links
assert links[0]["title"] == "Clowder", links
assert links[0]["url"] == "https://clowder.example.org/v2", links
assert links[0]["icon"] == "external", links
""",
        user=NB_USER,
    )
    assert run.returncode == 0, run.stdout + run.stderr


def test_clowder_mock_v1_v2_pull_push_and_profiles(session):
    script = r"""
import json, os, subprocess, tempfile, threading
from email.parser import BytesParser
from email.policy import default as email_policy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

blobs = {"f1": b"microscopy-v1-bytes", "f2": b"microscopy-v2-bytes"}
v2_files = [{"id": "f2", "name": "b.tif", "bytes": len(blobs["f2"]), "version_num": 1}]

def parse_mp(ct, body):
    raw = f"Content-Type: {ct}\r\nMIME-Version: 1.0\r\n\r\n".encode() + body
    msg = BytesParser(policy=email_policy).parsebytes(raw)
    return {p.get_param("name", header="content-disposition"): (p.get_filename(), p.get_payload(decode=True)) for p in msg.iter_parts()}

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        return
    def _json(self, code, data):
        raw = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)
    def do_GET(self):
        if self.path == "/v1/api/status":
            return self._json(200, {"version": {"id": "1.27"}})
        if self.path == "/v1/api/datasets/d1/folders":
            return self._json(200, [])
        if self.path == "/v1/api/datasets/d1/files?max=-1":
            return self._json(200, [{"id": "f1", "filename": "a.tif", "size": str(len(blobs["f1"]))}])
        if self.path == "/v1/api/files/f1/blob":
            raw = blobs["f1"]
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if self.path == "/v2/api/v2/status":
            return self._json(200, {"version": "2.4"})
        if self.path.startswith("/v2/api/v2/datasets/d2/folders"):
            return self._json(200, {"metadata": {"skip": 0, "limit": 100, "total_count": 0}, "data": []})
        if self.path.startswith("/v2/api/v2/datasets/d2/files"):
            return self._json(200, {"metadata": {"skip": 0, "limit": 100, "total_count": len(v2_files)}, "data": v2_files})
        if self.path.startswith("/v2/api/v2/files/"):
            fid = self.path.split("/")[5].split("?")[0]
            raw = blobs[fid]
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        self._json(404, {"error": self.path})
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        if self.path.startswith("/v2/api/v2/datasets/d2/files"):
            parts = parse_mp(self.headers["Content-Type"], body)
            fname, payload = parts["file"]
            fid = "f_up"
            blobs[fid] = payload
            rec = {"id": fid, "name": fname, "bytes": len(payload), "version_num": 1}
            v2_files.append(rec)
            return self._json(200, rec)
        self._json(404, {"error": self.path})

srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
try:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        env = {**os.environ, "XDG_CONFIG_HOME": str(root / "xdg")}

        # Save profile via stdin key & set default
        add = subprocess.run(
            ["clowder", "profile", "add", "c2", "--url", f"http://127.0.0.1:{port}/v2", "--api-key-stdin", "--default", "--json"],
            input="demo-key\n", env=env, capture_output=True, text=True, check=False,
        )
        assert add.returncode == 0, add.stdout + add.stderr

        # Pull from v1 (env-only) and v2 (saved profile)
        for tag, ver, dsid, fname, expected, extra in (
            ("v1", "1", "d1", "a.tif", blobs["f1"], ["--url", f"http://127.0.0.1:{port}/v1"]),
            ("v2", "2", "d2", "b.tif", blobs["f2"], ["--profile", "c2"]),
        ):
            dest = root / tag
            r = subprocess.run(
                ["clowder", "pull", dsid, str(dest), *extra, "--json"],
                env=env, capture_output=True, text=True, check=False,
            )
            assert r.returncode == 0, f"{tag}: {r.stdout}\n{r.stderr}"
            payload = json.loads(r.stdout)
            assert payload["ok"] and payload["api_version"] == ver, payload
            assert (dest / fname).read_bytes() == expected

        # Push local file to v2 and verify roundtrip
        up = root / "upload.tif"
        up.write_bytes(b"pushed-microscopy-data")
        pr = subprocess.run(
            ["clowder", "push", str(up), "--dataset", "d2", "--profile", "c2", "--json"],
            env=env, capture_output=True, text=True, check=False,
        )
        assert pr.returncode == 0, pr.stdout + pr.stderr
        assert json.loads(pr.stdout)["counts"] == {"pushed": 1}
        assert blobs["f_up"] == b"pushed-microscopy-data"

        # Loose-mode profile file is refused
        pfile = root / "xdg" / "clowder" / "profiles.json"
        os.chmod(pfile, 0o644)
        bad = subprocess.run(["clowder", "profile", "list"], env=env, capture_output=True, text=True)
        assert bad.returncode != 0 and "0600" in bad.stderr, bad.stdout + bad.stderr
    print("CLOWDER_SMOKE_OK")
finally:
    srv.shutdown()
    srv.server_close()
"""
    run = session.exec("/opt/conda/bin/python3", "-", user=NB_USER, input=script)
    assert run.returncode == 0 and "CLOWDER_SMOKE_OK" in run.stdout, run.stdout + run.stderr


def test_clowder_refuses_foreign_uid_profile_file(new_session):
    """Under a foreign UID (HPC pattern), clowder refuses a profile owned by another UID."""
    s = new_session()
    setup = s.sh(
        "clowder profile add jovyan-prof --url https://clowder.example.org --api-key-stdin <<< 'secret-key'"
    )
    assert setup.returncode == 0, setup.stdout + setup.stderr
    foreign = s.exec(
        "bash",
        "-c",
        "HOME=/home/jovyan clowder profile list",
        user="12345:0",
    )
    assert foreign.returncode != 0, foreign.stdout + foreign.stderr
    assert "owned by UID" in foreign.stderr or "Permission denied" in foreign.stderr, foreign.stderr
