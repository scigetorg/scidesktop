"""Julia (components/julia) in a dedicated session (Slurm disabled, no memory
cap, disposable home): the julia-1.13 kernel running Pkg.activate("/opt/julia/env")
and a KomaMRI Bloch simulation, and the KomaUI jupyter-server-proxy launcher
registration.
"""
import pytest
from harness.envs import run_kernels, servers_info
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


@pytest.mark.ports(
    "julia-smoke.sh",
    "Jupyter server ready",
    "julia-1.13 kernel runs Pkg.activate('/opt/julia/env') and KomaMRI Bloch simulation",
)
def test_julia_kernel(julia_session):
    (out,) = run_kernels(julia_session, ("julia-1.13", KERNEL_CODE), ws_timeout=300)
    assert "JULIA_KOMAMRI_OK" in out, out


@pytest.mark.ports("julia-smoke.sh", "JupyterLab launcher registers KomaUI proxy on port 9384")
def test_komaui_launcher_registers(julia_session):
    assert '"komaui"' in servers_info(julia_session)
