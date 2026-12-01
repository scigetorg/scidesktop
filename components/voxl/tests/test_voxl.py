"""voxl desktop streaming (components/voxl) behind the Desktop (voxl) tile."""
from urllib.parse import urlsplit

import pytest
from harness.probes import http
from harness.session import Session

BASE_URL = "/user/voxl-smoke/"


@pytest.fixture(scope="module")
def voxl_session(ref):
    s = Session(ref, shm_size="2g", base_url=BASE_URL, env={"JUPYTERHUB_SERVICE_PREFIX": BASE_URL})
    try:
        yield s.run(timeout=120)
    finally:
        s.remove()


def _refused(code, target):
    return code in ("401", "403") or (
        code == "302" and urlsplit(target)[:3] == ("http", "127.0.0.1:8888", f"{BASE_URL}login"))


def test_voxl_tile_and_icon(voxl_session):
    code, body = http(voxl_session, "/server-proxy/servers-info", user=None)
    assert code == "200" and '"name": "desktop-voxl"' in body, f"servers-info: HTTP {code}: {body[-500:]}"
    code, body = http(voxl_session, "/server-proxy/icon/desktop-voxl", user=None)
    assert code == "200" and "<svg" in body, f"voxl icon: HTTP {code}: {body[:200]}"


def test_voxl_requires_login(voxl_session):
    answer = voxl_session.exec(
        "curl", "-s", "-o", "/dev/null", "-w", "%{http_code} %{redirect_url}",
        f"http://127.0.0.1:8888{BASE_URL}desktop-voxl/", user=None,
    ).stdout.split()
    assert _refused(*(answer + ["", ""])[:2]), f"unauthenticated /desktop-voxl/: HTTP {' '.join(answer)}"


def test_voxl_serves_web_client_with_private_shm_and_bearer_auth(voxl_session):
    code, body = http(voxl_session, "/desktop-voxl/", "-L", timeout=60, user=None)
    assert code == "200" and "<html" in body.lower(), f"/desktop-voxl/: HTTP {code}: {body[:300]}"

    # Verify /opt/voxl/bin/voxl and /opt/voxl/libexec/Xvfb are actually running
    # via /proc/<pid>/exe (never fooled by a matching shell command line), that
    # Xvfb's SysV shm framebuffer is mode 0600 with <=2 attachments, and that a
    # direct request to voxl's loopback port without the Bearer token gets 401.
    probe = voxl_session.exec(
        "/opt/conda/bin/python", "-c",
        r"""
import glob, os, urllib.request, urllib.error

voxl_pids, xvfb_pids = [], []
for p in glob.glob("/proc/[0-9]*"):
    try:
        exe = os.readlink(os.path.join(p, "exe"))
    except OSError:
        continue
    pid = int(os.path.basename(p))
    if exe == "/opt/voxl/bin/voxl":
        voxl_pids.append(pid)
    elif exe == "/opt/voxl/libexec/Xvfb":
        xvfb_pids.append(pid)

assert voxl_pids, "no running /opt/voxl/bin/voxl process"
assert xvfb_pids, "no running /opt/voxl/libexec/Xvfb process"

# Extract --port from voxl's cmdline and verify direct unauthenticated request -> 401.
argv = open(f"/proc/{voxl_pids[0]}/cmdline", "rb").read().decode().split("\x00")
port = None
for i, arg in enumerate(argv):
    if arg == "--port" and i + 1 < len(argv):
        port = int(argv[i + 1])
    elif arg.startswith("--port="):
        port = int(arg.split("=", 1)[1])
assert port, f"could not parse voxl port from {argv}"
try:
    urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5)
    raise AssertionError("direct loopback request without Bearer token unexpectedly succeeded")
except urllib.error.HTTPError as exc:
    assert exc.code == 401, f"expected 401 on direct loopback without Bearer token, got {exc.code}"

# Verify Xvfb's SysV shm framebuffer is 0600 and attached only by Xvfb (+ voxl).
found_shm = False
with open("/proc/sysvipc/shm") as f:
    for line in f.readlines()[1:]:
        parts = line.split()
        perms, cpid, nattch = int(parts[2], 8), int(parts[4]), int(parts[6])
        if cpid in xvfb_pids:
            found_shm = True
            assert (perms & 0o777) == 0o600, f"expected shm mode 0600, got {oct(perms)}"
            assert 1 <= nattch <= 2, f"unexpected shm nattch={nattch}"
assert found_shm, f"no SysV shm segment found for Xvfb PIDs {xvfb_pids}"
print(f"OK voxl={voxl_pids} xvfb={xvfb_pids} port={port}")
""",
        user=None,
    )
    assert probe.returncode == 0 and probe.stdout.strip().startswith("OK "), \
        f"voxl runtime probe failed: rc={probe.returncode} out={probe.stdout} err={probe.stderr}"
