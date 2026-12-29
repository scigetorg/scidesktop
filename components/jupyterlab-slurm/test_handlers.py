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
  - Configless Slurm (SLURM_CONF_SERVER or DNS SRV) works on the stock dangling
    /etc/slurm/slurm.conf symlink, while failed DNS SRV lookup translates into
    friendly session-aware messages (503 on squeue/sacct/job/sbatch, 200 with
    success=false and errorMessage on scancel/scontrol so Queue tab toasts
    preserve errorMessage).
  - Explicit missing/empty SLURM_CONF short-circuits promptly without echoing
    paths; controller outages preserve 503 in JobDetailsHandler even when sacct
    reports accounting storage disabled; unhandled internal exceptions stay 500.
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
        #   ok               -> normal queue / job details / sacct accounting-disabled
        #   sleep            -> sleeps 30s to prove pre-check short-circuits explicit bad SLURM_CONF
        #   no-config        -> mimics Slurm 25.11 DNS SRV failure on dangling symlink
        #   unreachable      -> scontrol/squeue/sbatch/scancel fail with controller unreachable,
        #                       while sacct fails with real scidesktop "accounting storage is disabled"
        #   unreachable-dbok -> scontrol fails with controller unreachable, sacct returns a completed job
        #   notfound         -> scontrol says invalid job id, sacct says accounting storage disabled
        common_guard = f"""
mode="$(cat "{mode_file}")"
if [ "$mode" = "sleep" ]; then
    sleep 30
    exit 1
fi
if [ "$mode" = "no-config" ]; then
    echo "squeue: error: resolve_ctls_from_dns_srv: res_nsearch error: Unknown host" >&2
    echo "squeue: fatal: Could not establish a configuration source" >&2
    exit 1
fi
"""
        controller_guard = common_guard + """
if [ "$mode" = "unreachable" ] || [ "$mode" = "unreachable-dbok" ]; then
    echo "slurm_load_jobs error: Unable to contact slurm controller (connect failure)" >&2
    exit 1
fi
"""
        squeue_bin = write_script(
            slurm_bin / "squeue",
            controller_guard + "echo '123 scidesktop testjob jovyan R 0:05 1 node1'",
        )
        # Real scidesktop configures AccountingStorageType=accounting_storage/none,
        # so sacct exits immediately with "Slurm accounting storage is disabled"
        # even when slurmctld is unreachable.
        sacct_bin = write_script(
            slurm_bin / "sacct",
            common_guard
            + """if [ "$mode" = "unreachable-dbok" ]; then
    echo "123|testjob|jovyan|scidesktop|acct|1|COMPLETED|0:0|2026-12-29T00:00:00|2026-12-29T00:01:00|00:01:00|2026-12-29T00:00:00|01:00:00|normal|node1|1|1|100M|10M|00:00:01|00:00:01|00:00:00|0|0|/tmp|/tmp/out|/tmp/err|sbatch /tmp/job.sh|0:0|cpu=1|cpu=1"
    exit 0
fi
echo "Slurm accounting storage is disabled" >&2
exit 1""",
        )
        scontrol_bin = write_script(
            slurm_bin / "scontrol",
            controller_guard
            + """if [ "$mode" = "notfound" ]; then
    echo "slurm_load_jobs error: Invalid job id specified" >&2
    exit 1
fi
echo "JobId=123 JobName=testjob UserId=jovyan(1000) JobState=RUNNING Partition=scidesktop" """,
        )
        scancel_bin = write_script(slurm_bin / "scancel", controller_guard + "exit 0")
        sbatch_bin = write_script(
            slurm_bin / "sbatch",
            controller_guard + "echo 'Submitted batch job 124'",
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
        os.environ.pop("SLURM_CONF_SERVER", None)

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

            # 6. Stock dangling /etc/slurm/slurm.conf symlink MUST NOT block configless
            #    clusters (SLURM_CONF_SERVER or DNS SRV) when SLURM_CONF is unset.
            run_conf.unlink()
            mode_file.write_text("ok", encoding="utf-8")
            os.environ["SCIDESKTOP_SLURM"] = "no"
            os.environ["SLURM_CONF_SERVER"] = "slurmctld.example.org:6817"
            code, _, resp_body = await req("/jupyterlab_slurm/squeue", headers=tok_hdr)
            assert code == 200 and "testjob" in resp_body, f"SLURM_CONF_SERVER blocked: {code} {resp_body}"
            os.environ.pop("SLURM_CONF_SERVER", None)

            # DNS SRV configless cluster on stock dangling symlink also runs unhindered.
            code, _, resp_body = await req("/jupyterlab_slurm/squeue", headers=tok_hdr)
            assert code == 200 and "testjob" in resp_body, f"DNS SRV configless blocked: {code} {resp_body}"

            # 7. Disabled Slurm (SCIDESKTOP_SLURM=no, stock dangling symlink, no DNS SRV):
            #    squeue/sacct/job/sbatch -> 503; scancel/scontrol -> 200 with success=false
            #    and friendly errorMessage so Queue tab toasts display errorMessage;
            #    unauthenticated access still fails closed with 403.
            mode_file.write_text("no-config", encoding="utf-8")
            code, _, resp_body = await req("/jupyterlab_slurm/squeue")
            assert code == 403, f"unauth while disabled must stay 403: {code} {resp_body}"

            for method, ep, body in (
                ("GET", "/jupyterlab_slurm/squeue", None),
                ("GET", "/jupyterlab_slurm/sacct", None),
                ("GET", "/jupyterlab_slurm/job/123", None),
                ("POST", "/jupyterlab_slurm/sbatch", '{"inputPath":"/tmp/job.sh"}'),
            ):
                hdr = {**tok_hdr, "Content-Type": "application/json"} if body else tok_hdr
                code, _, resp_body = await req(ep, method=method, headers=hdr, body=body)
                parsed = json.loads(resp_body)
                assert code == 503, f"disabled {method} {ep}: expected 503, got {code} {resp_body}"
                assert parsed["success"] is False, parsed
                assert "Slurm is disabled in this session." in (parsed.get("errorMessage") or ""), parsed

            for method, ep, body in (
                ("PATCH", "/jupyterlab_slurm/scontrol/hold", '{"job_ids":["123"]}'),
                ("DELETE", "/jupyterlab_slurm/scancel?job_ids=123", None),
            ):
                hdr = {**tok_hdr, "Content-Type": "application/json"} if body else tok_hdr
                code, _, resp_body = await req(ep, method=method, headers=hdr, body=body)
                parsed = json.loads(resp_body)
                assert code == 200, f"disabled {method} {ep}: expected 200 so UI shows errorMessage, got {code} {resp_body}"
                assert parsed["success"] is False, parsed
                assert "Slurm is disabled in this session." in (parsed.get("errorMessage") or ""), parsed

            # Foreign-UID / not-started session queue (SCIDESKTOP_SLURM=yes, dangling symlink).
            os.environ["SCIDESKTOP_SLURM"] = "yes"
            code, _, resp_body = await req("/jupyterlab_slurm/squeue", headers=tok_hdr)
            parsed = json.loads(resp_body)
            assert code == 503 and parsed.get("errorMessage") == "Slurm is not running in this session.", (
                code, resp_body
            )

            # Unreachable SLURM_CONF_SERVER translates config-source failure cleanly without leaking host.
            os.environ["SLURM_CONF_SERVER"] = "internal-ctl.private:6817"
            code, _, resp_body = await req("/jupyterlab_slurm/squeue", headers=tok_hdr)
            parsed = json.loads(resp_body)
            assert code == 503, (code, resp_body)
            assert parsed.get("errorMessage") == "Slurm is unavailable: could not fetch configuration from SLURM_CONF_SERVER.", parsed
            assert "internal-ctl.private" not in resp_body, resp_body
            os.environ.pop("SLURM_CONF_SERVER", None)

            # 8. Explicit missing or empty SLURM_CONF short-circuits BEFORE spawning Slurm's
            #    60 s s_p_parse_file retry loop (proven via sleep-30 stub) without leaking path.
            mode_file.write_text("sleep", encoding="utf-8")
            for bad_conf in ("", "/nonexistent/private-cluster/slurm.conf"):
                os.environ["SLURM_CONF"] = bad_conf
                t0 = time.monotonic()
                code, _, resp_body = await req("/jupyterlab_slurm/squeue", headers=tok_hdr)
                assert time.monotonic() - t0 < 5.0, f"SLURM_CONF={bad_conf!r} did not short-circuit"
                parsed = json.loads(resp_body)
                assert code == 503, (bad_conf, code, resp_body)
                assert "configured SLURM_CONF file is missing or unreadable" in (parsed.get("errorMessage") or ""), parsed
                assert "private-cluster" not in resp_body, resp_body
            os.environ.pop("SLURM_CONF", None)

            # 9. Controller unreachable with valid config and real accounting_storage/none:
            #    JobDetailsHandler preserves scontrol's 503 instead of sacct turning it into 404,
            #    scancel/scontrol stay 200 with errorMessage, and squeue/sbatch return 503.
            run_conf.write_text("ClusterName=scidesktop\n", encoding="utf-8")
            mode_file.write_text("unreachable", encoding="utf-8")
            for method, ep, body in (
                ("GET", "/jupyterlab_slurm/squeue", None),
                ("GET", "/jupyterlab_slurm/job/123", None),
                ("POST", "/jupyterlab_slurm/sbatch", '{"inputPath":"/tmp/job.sh"}'),
            ):
                hdr = {**tok_hdr, "Content-Type": "application/json"} if body else tok_hdr
                code, _, resp_body = await req(ep, method=method, headers=hdr, body=body)
                parsed = json.loads(resp_body)
                assert code == 503, f"unreachable {method} {ep}: expected 503, got {code} {resp_body}"
                assert "unable to contact slurm controller" in (parsed.get("errorMessage") or "").lower(), parsed

            for method, ep, body in (
                ("PATCH", "/jupyterlab_slurm/scontrol/hold", '{"job_ids":["123"]}'),
                ("DELETE", "/jupyterlab_slurm/scancel?job_ids=123", None),
            ):
                hdr = {**tok_hdr, "Content-Type": "application/json"} if body else tok_hdr
                code, _, resp_body = await req(ep, method=method, headers=hdr, body=body)
                parsed = json.loads(resp_body)
                assert code == 200 and parsed["success"] is False, (method, ep, code, resp_body)
                assert "unable to contact slurm controller" in (parsed.get("errorMessage") or "").lower(), parsed

            # When slurmdbd/sacct IS available while slurmctld is unreachable, JobDetailsHandler still returns 200.
            mode_file.write_text("unreachable-dbok", encoding="utf-8")
            code, _, resp_body = await req("/jupyterlab_slurm/job/123", headers=tok_hdr)
            assert code == 200 and json.loads(resp_body)["data"]["source"] == "sacct", (code, resp_body)

            # 10. Internal unhandled exceptions (exitCode == -1) stay HTTP 500 (not masked as 503
            #     or 200), while actual command timeouts (exitCode == -1, "command timed out")
            #     return 503.
            with patch.object(h.SqueueHandler, "get_command", side_effect=RuntimeError("boom")):
                code, _, resp_body = await req("/jupyterlab_slurm/squeue", headers=tok_hdr)
                assert code == 500, f"internal squeue exception should stay 500: {code} {resp_body}"

            with patch.object(h.SacctHandler, "get_command", side_effect=RuntimeError("boom")):
                code, _, resp_body = await req("/jupyterlab_slurm/sacct", headers=tok_hdr)
                assert code == 500, f"internal sacct exception should stay 500: {code} {resp_body}"

            async def fake_sbatch_internal(_self, _script=None, _out=None):
                return {
                    "success": False,
                    "responseMessage": "Failure: sbatch",
                    "errorMessage": "Unhandled Exception: internal bug",
                    "exitCode": -1,
                    "data": {},
                }

            with patch.object(h.SbatchHandler, "run_command", fake_sbatch_internal):
                code, _, resp_body = await req(
                    "/jupyterlab_slurm/sbatch",
                    method="POST",
                    headers={**tok_hdr, "Content-Type": "application/json"},
                    body='{"inputPath":"/tmp/job.sh"}',
                )
                assert code == 500, f"internal sbatch exception should stay 500: {code} {resp_body}"

            async def fake_timeout(*_args, **_kwargs):
                return {"stdout": "", "stderr": "command timed out after 60.0s", "returncode": -1}

            with patch.object(h.SlurmCommandHandler, "_run_command", fake_timeout):
                code, _, resp_body = await req("/jupyterlab_slurm/squeue", headers=tok_hdr)
                assert code == 503, f"squeue timeout should return 503: {code} {resp_body}"
                code, _, resp_body = await req("/jupyterlab_slurm/sacct", headers=tok_hdr)
                assert code == 503, f"sacct timeout should return 503: {code} {resp_body}"
                code, _, resp_body = await req(
                    "/jupyterlab_slurm/sbatch",
                    method="POST",
                    headers={**tok_hdr, "Content-Type": "application/json"},
                    body='{"inputPath":"/tmp/job.sh"}',
                )
                assert code == 503, f"sbatch timeout should return 503: {code} {resp_body}"

            assert common.is_infra_failure(1, "squeue: fatal: Could not establish a configuration source")
            assert common.is_infra_failure(1, "squeue: fatal: Unable to process configuration file")
            assert common.is_infra_failure(-1, "command timed out after 60.0s")
            assert not common.is_infra_failure(-1, "Unhandled Exception: boom")
            print("jupyterlab-slurm handler, JupyterHub 5.5.5 auth/XSRF, and unavailable-Slurm tests passed")

        try:
            app.io_loop.run_sync(run_tests)
        finally:
            hub.shutdown()


if __name__ == "__main__":
    main()
