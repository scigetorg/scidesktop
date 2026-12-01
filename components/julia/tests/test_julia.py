"""Julia (components/julia) in the shared session: the julia-1.13 kernel
running Pkg.activate("/opt/julia/env") and a KomaMRI Bloch simulation, and the
KomaUI jupyter-server-proxy launcher registration.
"""
import pytest
from harness.envs import run_kernels, servers_info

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


@pytest.mark.ports(
    "julia-smoke.sh",
    "Jupyter server ready",
    "julia-1.13 kernel runs Pkg.activate('/opt/julia/env') and KomaMRI Bloch simulation",
)
def test_julia_kernel(session):
    (out,) = run_kernels(session, ("julia-1.13", KERNEL_CODE), ws_timeout=300)
    assert "JULIA_KOMAMRI_OK" in out, out


@pytest.mark.ports("julia-smoke.sh", "JupyterLab launcher registers KomaUI proxy on port 9384")
def test_komaui_launcher_registers(session):
    assert '"komaui"' in servers_info(session)
