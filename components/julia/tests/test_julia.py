"""Julia (components/julia) in a dedicated session (Slurm disabled, no memory
cap, disposable home): the julia-1.14 kernel running Pkg.activate("/opt/julia/env")
and a KomaMRI Bloch simulation, and the on-demand KomaUI jupyter-server-proxy
launcher tile under a nested JupyterHub-like base URL.
"""
import re

import pytest
from harness.envs import run_kernels, servers_info
from harness.probes import external_ports, http
from harness.session import Session, defer_sigterm

KERNEL_CODE = """
import Pkg
Pkg.activate("/opt/julia/env")
Pkg.instantiate()
using Downloads, p7zip_jll, KomaMRI, KomaMRICore, KomaMRIFiles, KomaMRIFiles.MAT
sys = Scanner()
seq = PulseDesigner.EPI_example()
obj = brain_phantom2D()[1:50:end]
raw = simulate(obj, seq, sys)
@assert length(raw.profiles) > 0
println("JULIA_KOMAMRI_OK ", VERSION, " ", pkgversion(KomaMRI), " ", length(raw.profiles))
"""


@pytest.fixture(scope="module")
def julia_session(ref):
    """Dedicated session matching julia-smoke.sh: Slurm disabled, no memory cap
    for KomaMRI JIT compilation, and a disposable home for Julia's ~/.julia depot."""
    s = Session(ref, env={"SCIDESKTOP_SLURM": "no"})
    try:
        yield s.run()
    finally:
        with defer_sigterm():
            s.remove()


def _assert_komaui_serves(session):
    code, html = http(session, "/komaui/", timeout=120)
    assert code == "200", f"GET /komaui/ returned HTTP {code}: {html[:300]}"
    assert "<title>KomaUI</title>" in html, html[:500]
    base = session.base_url.rstrip("/")
    expected_prefix = f"{base}/komaui/assets/"
    assets = re.findall(r'(?:src|href)="([^"]+)"', html)
    prefixed = [a for a in assets if a.startswith(expected_prefix)]
    assert prefixed, f"expected assets under {expected_prefix}; got {assets[:10]}"
    rel_asset = prefixed[0].removeprefix(base)
    asset_code, _ = http(session, rel_asset, timeout=30)
    assert asset_code == "200", f"GET {rel_asset} returned HTTP {asset_code}"
    assert external_ports(session) == "8888"


def test_julia_kernel(julia_session):
    (out,) = run_kernels(julia_session, ("julia-1.14", KERNEL_CODE), ws_timeout=300)
    assert "JULIA_KOMAMRI_OK" in out, out


def test_komaui_launcher_starts_and_serves(julia_session):
    assert '"komaui"' in servers_info(julia_session)
    _assert_komaui_serves(julia_session)


def test_komaui_serves_under_nested_base_url(ref):
    """KomaUI behind a JupyterHub-style /user/<name>/ base URL serves HTML and
    assets prefixed under /user/<name>/komaui/assets/ with no 500 or 404."""
    s = Session(ref, base_url="/user/test/", env={"SCIDESKTOP_SLURM": "no"})
    try:
        s.run()
        _assert_komaui_serves(s)
    finally:
        with defer_sigterm():
            s.remove()


def test_komaui_session_header(julia_session):
    """The launcher and its assets use the session's header on the Bonito port."""
    s = julia_session
    _assert_komaui_serves(s)
    port = s.out("""pid=$(pgrep -fo '^/opt/julia/dist/bin/julia .*/komaui$') &&
        tr '\\0' '\\n' < /proc/$pid/cmdline | tail -2 | head -1""", login=False)
    assert port.isdecimal(), port
    for headers in ([], ["-H", "Connection: Upgrade", "-H", "Upgrade: websocket",
                         "-H", "Sec-WebSocket-Version: 13", "-H", "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ=="]):
        run = s.exec("curl", "-sS", "-m", "10", "-o", "/dev/null", "-w", "%{http_code}", *headers,
                     f"http://127.0.0.1:{port}/", user="2001:100")
        assert run.stdout == "403", f"other user received HTTP {run.stdout}: {run.stderr}"
