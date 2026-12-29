#!/usr/bin/env python3
"""Component-level handler tests run in the jupyterlab-slurm Dockerfile test stage.

Exercises the real patched jupyterlab_slurm wheel behind the real
JupyterHubSingleUser (5.5.5) and Jupyter Server (2.x) authentication and XSRF
stack:
  - Unauthenticated, insufficient-scope, and missing/wrong-XSRF CORS requests
    fail closed with HTTP 403.
  - Token-authenticated and cookie+XSRF browser requests succeed on GET routes
    and pass XSRF on mutating routes (POST/PATCH/DELETE).
  - UserFetchHandler returns the OS process identity (and numeric UID fallback
    when pwd.getpwuid raises KeyError), not the Hub login name.
  - Disabled/unavailable Slurm (SCIDESKTOP_SLURM=no, dangling session symlink,
    missing SLURM_CONF, unreachable controller) returns HTTP 503 promptly with
    clear messages while keeping unauthenticated requests fail-closed (403) and
    leaving normal Slurm errors (accounting disabled, missing job id) intact.
"""

from __future__ import annotations

import http.server
import importlib.metadata
import json
import os
from pathlib import Path
import pwd
import socket
import sys
import tempfile
import threading
import time
from unittest.mock import patch

sys.path.append("/opt/jupyterlab-slurm/lib")

import jupyterlab_slurm
import jupyterlab_slurm._common as common
import jupyterlab_slurm.handlers as h
import tornado.httpclient
import tornado.web
from jupyterhub.singleuser.extension import JupyterHubSingleUser

assert jupyterlab_slurm.__version__ == importlib.metadata.version("jupyterlab-slurm")
handlers_src = Path(h.__file__).read_text(encoding="utf-8")
assert "scidesktop-slurm-process-identity" in handlers_src
assert "scidesktop-slurm-unavailable-check" in handlers_src


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def write_script(path: Path, body: str) -> Path:
    path.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def main() -> None:
    hub_port = free_port()
    srv_port = free_port()

    class FakeHub(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            auth = self.headers.get("Authorization", "")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("X-JupyterHub-Version", "5.5.5")
            self.end_headers()
            if self.path.rstrip("/") == "/hub/api":
                body = {"version": "5.5.5"}
            elif auth == "token good-token":
                body = {
                    "name": "hub-user-not-in-passwd",
                    "admin": False,
                    "kind": "user",
                    "groups": [],
                    "roles": [],
                    "scopes": ["access:servers!server=hub-user-not-in-passwd/"],
                }
            elif auth == "token no-scope-token":
                body = {
                    "name": "limited-user",
                    "admin": False,
                    "kind": "user",
                    "groups": [],
                    "roles": [],
                    "scopes": ["read:users:name"],
                }
            else:
                body = {}
            self.wfile.write(json.dumps(body).encode())

    hub = http.server.HTTPServer(("127.0.0.1", hub_port), FakeHub)
    threading.Thread(target=hub.serve_forever, daemon=True).start()

    with tempfile.TemporaryDirectory(prefix="jlslurm-test-") as tmp:
        root = Path(tmp)
        slurm_bin = root / "opt-slurm" / "bin"
        slurm_bin.mkdir(parents=True)
        etc_slurm = root / "etc-slurm"
        etc_slurm.mkdir()
        run_conf = root / "run-slurm" / "conf" / "slurm.conf"
        default_conf = etc_slurm / "slurm.conf"
        default_conf.symlink_to(run_conf)

        mode_file = root / "stub-mode"
        mode_file.write_text("ok", encoding="utf-8")

        # Shared stub behavior controlled by mode_file:
        #   ok          -> normal queue / job details / sacct accounting-disabled
        #   sleep       -> would sleep 30s if the unavailable pre-check failed
        #   unreachable -> exits 1 with "Unable to contact slurm controller"
        #   notfound    -> exits 1 with "Invalid job id specified"
        common_guard = f"""
mode="$(cat "{mode_file}")"
if [ "$mode" = "sleep" ]; then
    sleep 30
    exit 1
fi
if [ "$mode" = "unreachable" ]; then
    echo "slurm_load_jobs error: Unable to contact slurm controller (connect failure)" >&2
    exit 1
fi
"""
        squeue_bin = write_script(
            slurm_bin / "squeue",
            common_guard + "echo '123 scidesktop testjob jovyan R 0:05 1 node1'",
        )
        sacct_bin = write_script(
            slurm_bin / "sacct",
            common_guard
            + """if [ "$mode" = "notfound" ]; then
    exit 0
fi
echo "Slurm accounting storage is disabled" >&2
exit 1""",
        )
        scontrol_bin = write_script(
            slurm_bin / "scontrol",
            common_guard
            + """if [ "$mode" = "notfound" ]; then
    echo "slurm_load_jobs error: Invalid job id specified" >&2
    exit 1
fi
echo "JobId=123 JobName=testjob UserId=jovyan(1000) JobState=RUNNING Partition=scidesktop" """,
        )
        scancel_bin = write_script(slurm_bin / "scancel", common_guard + "exit 0")
        sbatch_bin = write_script(
            slurm_bin / "sbatch",
            common_guard + "echo 'Submitted batch job 124'",
        )

        # Point the patched handlers at our synthetic Slurm bin/config paths.
        h._SCIDESKTOP_SLURM_BIN_PREFIX = str(slurm_bin)
        h._SCIDESKTOP_DEFAULT_SLURM_CONF = str(default_conf)
        h._SCIDESKTOP_SESSION_SLURM_CONF = str(run_conf)

        # Start with a valid readable session config.
        run_conf.parent.mkdir(parents=True)
        run_conf.write_text("ClusterName=scidesktop\n", encoding="utf-8")

        os.environ.update({
            "JUPYTERHUB_API_TOKEN": "good-token",
            "JUPYTERHUB_API_URL": f"http://127.0.0.1:{hub_port}/hub/api",
            "JUPYTERHUB_USER": "hub-user-not-in-passwd",
            "JUPYTERHUB_CLIENT_ID": "jupyterhub-user-hub-user-not-in-passwd",
            "JUPYTERHUB_SERVICE_PREFIX": "/user/hub-user-not-in-passwd/",
            "JUPYTERHUB_BASE_URL": "/",
            "JUPYTERHUB_SERVICE_URL": f"http://127.0.0.1:{srv_port}/user/hub-user-not-in-passwd/",
            "JUPYTERHUB_OAUTH_CALLBACK_URL": "/user/hub-user-not-in-passwd/oauth_callback",
            "JUPYTERHUB_OAUTH_ACCESS_SCOPES": '["access:servers!server=hub-user-not-in-passwd/"]',
            "SCIDESKTOP_SLURM": "yes",
        })
        os.environ.pop("SLURM_CONF", None)

        app = JupyterHubSingleUser.initialize_server(argv=[
            f"--port={srv_port}",
            "--ip=127.0.0.1",
            "--ServerApp.open_browser=False",
            f"--SlurmCommandPaths.squeue_path={squeue_bin}",
            f"--SlurmCommandPaths.sacct_path={sacct_bin}",
            f"--SlurmCommandPaths.scontrol_path={scontrol_bin}",
            f"--SlurmCommandPaths.scancel_path={scancel_bin}",
            f"--SlurmCommandPaths.sbatch_path={sbatch_bin}",
        ])

        expected_user = pwd.getpwuid(os.geteuid()).pw_name

        async def run_tests() -> None:
            client = tornado.httpclient.AsyncHTTPClient()
            base = f"http://127.0.0.1:{srv_port}/user/hub-user-not-in-passwd"

            async def req(path: str, method: str = "GET", headers=None, body=None):
                kwargs = dict(
                    method=method,
                    headers=headers or {},
                    raise_error=False,
                    follow_redirects=False,
                )
                if body is not None:
                    kwargs["body"] = body
                    if method == "DELETE":
                        kwargs["allow_nonstandard_methods"] = True
                r = await client.fetch(base + path, **kwargs)
                return r.code, r.headers, r.body.decode(errors="replace")

            # 1. Unauthenticated requests fail closed with 403 across all endpoints.
            for method, ep, body in (
                ("GET", "/jupyterlab_slurm/status", None),
                ("GET", "/jupyterlab_slurm/user", None),
                ("GET", "/jupyterlab_slurm/ui-config", None),
                ("GET", "/jupyterlab_slurm/squeue", None),
                ("GET", "/jupyterlab_slurm/sacct", None),
                ("GET", "/jupyterlab_slurm/job/123", None),
                ("POST", "/jupyterlab_slurm/sbatch", "{}"),
                ("PATCH", "/jupyterlab_slurm/scontrol/hold", '{"job_ids":["123"]}'),
                ("DELETE", "/jupyterlab_slurm/scancel?job_ids=123", None),
            ):
                code, _, resp_body = await req(ep, method=method, body=body)
                assert code == 403, f"unauth {method} {ep}: {code} {resp_body}"

            # 2. Insufficient JupyterHub scope fails closed with 403.
            code, _, resp_body = await req(
                "/jupyterlab_slurm/squeue",
                headers={"Authorization": "token no-scope-token"},
            )
            assert code == 403, f"no-scope /squeue: {code} {resp_body}"

            # 3. Valid token succeeds and /user resolves the OS user, not Hub login.
            tok_hdr = {"Authorization": "token good-token"}
            code, _, resp_body = await req("/jupyterlab_slurm/status", headers=tok_hdr)
            assert code == 200 and json.loads(resp_body)["success"] is True, (code, resp_body)

            code, _, resp_body = await req("/jupyterlab_slurm/user", headers=tok_hdr)
            assert code == 200 and json.loads(resp_body)["data"]["user"] == expected_user, (code, resp_body)

            with patch("pwd.getpwuid", side_effect=KeyError("missing")):
                code, _, resp_body = await req("/jupyterlab_slurm/user", headers=tok_hdr)
                assert code == 200 and json.loads(resp_body)["data"]["user"] == str(os.geteuid()), (code, resp_body)

            code, _, resp_body = await req("/jupyterlab_slurm/squeue", headers=tok_hdr)
            assert code == 200 and "testjob" in resp_body, (code, resp_body)

            # 4. Browser OAuth cookie + XSRF matrix (matches live JupyterHub 5.5.5).
            hub_auth = app.identity_provider.hub_auth
            auth_cookie = tornado.web.create_signed_value(
                app.web_app.settings["cookie_secret"], hub_auth.cookie_name, "good-token"
            ).decode()
            code, nav_hdrs, _ = await req(
                "/lab",
                headers={
                    "Cookie": f"{hub_auth.cookie_name}={auth_cookie}",
                    "Sec-Fetch-Mode": "navigate",
                },
            )
            xsrf = next(
                (
                    sc.split(";", 1)[0].split("=", 1)[1]
                    for sc in nav_hdrs.get_list("Set-Cookie")
                    if sc.startswith("_xsrf=")
                ),
                None,
            )
            assert code == 200 and xsrf, (code, nav_hdrs.get_list("Set-Cookie"))
            cookie_hdr = f"{hub_auth.cookie_name}={auth_cookie}; _xsrf={xsrf}"
            cors_base = {
                "Cookie": cookie_hdr,
                "Sec-Fetch-Mode": "cors",
                "Sec-Fetch-Site": "same-origin",
            }

            # Bare CORS fetch() without X-XSRFToken (or wrong X-XSRFToken) fails closed with 403.
            for ep in ("/jupyterlab_slurm/status", "/jupyterlab_slurm/squeue"):
                code, _, resp_body = await req(ep, headers=cors_base)
                assert code == 403, f"cookie cors no-xsrf GET {ep}: {code} {resp_body}"
                code, _, resp_body = await req(ep, headers={**cors_base, "X-XSRFToken": "wrong-token"})
                assert code == 403, f"cookie cors bad-xsrf GET {ep}: {code} {resp_body}"

            # Browser ServerConnection.makeRequest (cookie + matching X-XSRFToken) succeeds.
            cors_ok = {**cors_base, "X-XSRFToken": xsrf}
            for ep in (
                "/jupyterlab_slurm/status",
                "/jupyterlab_slurm/user",
                "/jupyterlab_slurm/ui-config",
                "/jupyterlab_slurm/squeue",
                "/jupyterlab_slurm/job/123",
            ):
                code, _, resp_body = await req(ep, headers=cors_ok)
                assert code == 200 and json.loads(resp_body)["success"] is True, (ep, code, resp_body)

            for method, ep, body in (
                ("POST", "/jupyterlab_slurm/sbatch", "{}"),
                ("PATCH", "/jupyterlab_slurm/scontrol/hold", '{"job_ids":[]}'),
                ("DELETE", "/jupyterlab_slurm/scancel?job_ids=invalid", None),
            ):
                hdr_ok = {**cors_ok, "Content-Type": "application/json"} if body else cors_ok
                hdr_no = {**cors_base, "Content-Type": "application/json"} if body else cors_base
                code_ok, _, resp_ok = await req(ep, method=method, headers=hdr_ok, body=body)
                code_no, _, resp_no = await req(ep, method=method, headers=hdr_no, body=body)
                assert code_ok == 400, f"{method} {ep} with xsrf: {code_ok} {resp_ok}"
                assert code_no == 403, f"{method} {ep} without xsrf: {code_no} {resp_no}"

            # 5. Normal non-infra Slurm errors keep their upstream HTTP status codes.
            code, _, resp_body = await req("/jupyterlab_slurm/sacct", headers=tok_hdr)
            parsed = json.loads(resp_body)
            assert code == 200 and parsed["success"] is False, (code, resp_body)
            assert "accounting storage is disabled" in parsed["errorMessage"].lower(), parsed

            mode_file.write_text("notfound", encoding="utf-8")
            code, _, resp_body = await req("/jupyterlab_slurm/job/999", headers=tok_hdr)
            assert code == 404, f"missing job id should stay 404: {code} {resp_body}"

            # 6. Disabled Slurm (SCIDESKTOP_SLURM=no, dangling session symlink):
            #    fast HTTP 503 with clear message, while unauthenticated stays 403.
            run_conf.unlink()
            mode_file.write_text("sleep", encoding="utf-8")
            os.environ["SCIDESKTOP_SLURM"] = "no"

            code, _, resp_body = await req("/jupyterlab_slurm/squeue")
            assert code == 403, f"unauth while disabled must stay 403: {code} {resp_body}"

            t0 = time.monotonic()
            for method, ep, body in (
                ("GET", "/jupyterlab_slurm/squeue", None),
                ("GET", "/jupyterlab_slurm/sacct", None),
                ("GET", "/jupyterlab_slurm/job/123", None),
                ("POST", "/jupyterlab_slurm/sbatch", '{"inputPath":"/tmp/job.sh"}'),
                ("PATCH", "/jupyterlab_slurm/scontrol/hold", '{"job_ids":["123"]}'),
                ("DELETE", "/jupyterlab_slurm/scancel?job_ids=123", None),
            ):
                hdr = {**tok_hdr, "Content-Type": "application/json"} if body else tok_hdr
                code, _, resp_body = await req(ep, method=method, headers=hdr, body=body)
                parsed = json.loads(resp_body)
                assert code == 503, f"disabled {method} {ep}: expected 503, got {code} {resp_body}"
                assert parsed["success"] is False, parsed
                assert "Slurm is disabled in this session." in (parsed.get("errorMessage") or ""), parsed
            assert time.monotonic() - t0 < 5.0, "disabled Slurm short-circuit must not invoke hanging CLI"

            # 7. Foreign-UID / not-started session queue (SCIDESKTOP_SLURM=yes, dangling symlink).
            os.environ["SCIDESKTOP_SLURM"] = "yes"
            code, _, resp_body = await req("/jupyterlab_slurm/squeue", headers=tok_hdr)
            parsed = json.loads(resp_body)
            assert code == 503 and parsed.get("errorMessage") == "Slurm is not running in this session.", (
                code, resp_body
            )

            # 8. Missing external SLURM_CONF: fast 503 without leaking the path.
            os.environ["SLURM_CONF"] = "/nonexistent/private-cluster/slurm.conf"
            t0 = time.monotonic()
            code, _, resp_body = await req("/jupyterlab_slurm/squeue", headers=tok_hdr)
            assert time.monotonic() - t0 < 5.0
            parsed = json.loads(resp_body)
            assert code == 503, (code, resp_body)
            assert "configured SLURM_CONF file is missing or unreadable" in (parsed.get("errorMessage") or ""), parsed
            assert "private-cluster" not in resp_body, resp_body
            os.environ.pop("SLURM_CONF", None)

            # 9. Controller unreachable with valid config: HTTP 503 across all handlers.
            run_conf.write_text("ClusterName=scidesktop\n", encoding="utf-8")
            mode_file.write_text("unreachable", encoding="utf-8")
            for method, ep, body in (
                ("GET", "/jupyterlab_slurm/squeue", None),
                ("GET", "/jupyterlab_slurm/sacct", None),
                ("GET", "/jupyterlab_slurm/job/123", None),
                ("POST", "/jupyterlab_slurm/sbatch", '{"inputPath":"/tmp/job.sh"}'),
                ("PATCH", "/jupyterlab_slurm/scontrol/hold", '{"job_ids":["123"]}'),
                ("DELETE", "/jupyterlab_slurm/scancel?job_ids=123", None),
            ):
                hdr = {**tok_hdr, "Content-Type": "application/json"} if body else tok_hdr
                code, _, resp_body = await req(ep, method=method, headers=hdr, body=body)
                assert code == 503, f"unreachable {method} {ep}: expected 503, got {code} {resp_body}"

            assert common.is_infra_failure(1, "squeue: fatal: Could not establish a configuration source")
            assert common.is_infra_failure(1, "squeue: fatal: Unable to process configuration file")
            print("jupyterlab-slurm handler, JupyterHub 5.5.5 auth/XSRF, and unavailable-Slurm tests passed")

        try:
            app.io_loop.run_sync(run_tests)
        finally:
            hub.shutdown()


if __name__ == "__main__":
    main()
