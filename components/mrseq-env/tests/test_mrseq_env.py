"""The mrseq-env component in a dedicated session (Slurm disabled, no memory
cap, disposable home): the mrseq Jupyter kernel (PyPulseq, MRzeroCore, SigPy,
BART, FINUFFT/MRI-NUFFT, DIPY, SimpleITK, NiBabel, ED_MRI, TADRED, ipyniivue,
and friends), isolation of the base python3 kernel on /opt/conda, and CLI tools
in a login shell.
"""
import pytest
from harness.envs import run_kernels
from harness.session import Session, defer_sigterm

KERNEL_CODE = """
import contextlib, io, os, pathlib, site, sys, tempfile
import numpy as np, scipy, matplotlib, pandas, h5py, ismrmrd, nibabel as nib, pydicom
import pypulseq as pp, MRzeroCore as mr0, sigpy as sp, torch, skimage, dipy
import hydra, omegaconf, jax, edmri, tadred, voxelmorph, neurite, SimpleITK as sitk
import medutils, mrinufft, finufft, pytorch_lightning, torchmetrics, optuna
import pingouin, cv2, runstats, xmltodict, ipyniivue, ipympl, jupytext, nbstripout, watermark
import bart, cfl, espirit
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    import merlinpy, merlinth

assert sys.executable.startswith("/opt/mrseq-env/"), sys.executable
assert site.ENABLE_USER_SITE is False, site.ENABLE_USER_SITE
assert os.environ.get("BART_TOOLBOX_PATH") == "/opt/bart"
assert os.environ.get("WORKSHOP_NO_VENV") == "1"

work = pathlib.Path(tempfile.mkdtemp())

# 1. Day 1: PyPulseq sequence design + write + MRzeroCore import
system = pp.Opts(max_grad=32, grad_unit="mT/m", max_slew=130, slew_unit="T/m/s")
seq = pp.Sequence(system)
rf, gz, _ = pp.make_sinc_pulse(flip_angle=np.pi / 8, duration=2e-3, slice_thickness=5e-3,
                               apodization=0.5, time_bw_product=4, system=system, return_gz=True)
gx = pp.make_trapezoid(channel="x", flat_area=64 / 0.256, flat_time=3.2e-3, system=system)
adc = pp.make_adc(num_samples=64, duration=gx.flat_time, delay=gx.rise_time, system=system)
seq.add_block(rf, gz)
seq.add_block(gx, adc)
ok, errors = seq.check_timing()
assert ok, errors
seq_path = work / "smoke.seq"
seq.write(str(seq_path))
mr0_seq = mr0.Sequence.import_file(str(seq_path))
assert mr0_seq is not None

# 2. Day 2: SigPy + BART + cfl + ISMRMRD roundtrip
img = sp.shepp_logan((32, 32))
assert np.allclose(sp.ifft(sp.fft(img)), img, atol=1e-6)
assert bart.bart(1, "phantom -x 16").shape == (16, 16)
rng = np.random.default_rng(0)
arr = (rng.standard_normal((8, 8)) + 1j * rng.standard_normal((8, 8))).astype(np.complex64)
cfl.writecfl(str(work / "x"), arr)
assert np.allclose(cfl.readcfl(str(work / "x")), arr)
dset = ismrmrd.Dataset(str(work / "raw.mrd"), "dataset", create_if_needed=True)
dset.close()
assert (work / "raw.mrd").is_file()

# 3. Day 3: FINUFFT via MRI-NUFFT + SimpleITK
traj = rng.uniform(-0.5, 0.5, (256, 2)).astype(np.float32)
op = mrinufft.get_operator("finufft")(traj, shape=(32, 32), n_coils=1, density=False)
k = op.op((rng.standard_normal((32, 32)) + 1j * rng.standard_normal((32, 32))).astype(np.complex64))
assert op.adj_op(k).shape == (32, 32)
assert sitk.GetImageFromArray(np.zeros((8, 8, 8), dtype=np.float32)).GetSize() == (8, 8, 8)

# 4. Day 4: NIfTI + ED_MRI writable RESULTS_PATH + ipyniivue
vol = np.ones((8, 8, 8, 4), dtype=np.float32)
nib.save(nib.Nifti1Image(vol, np.eye(4)), work / "dwi.nii.gz")
assert nib.load(work / "dwi.nii.gz").shape == (8, 8, 8, 4)
from edmri.paths import CONFIG_PATH, RESULTS_PATH
assert (CONFIG_PATH / "optimise_default.yaml").is_file()
RESULTS_PATH.mkdir(parents=True, exist_ok=True)
probe = RESULTS_PATH / ".write-probe"
probe.write_text("ok")
probe.unlink()
assert ipyniivue.NiiVue() is not None

print("MRSEQ_OK", pp.__version__, torch.__version__, mr0.__version__)
"""

CLIS = (
    'git-lfs --version'
    ' && edmri-optimise --help >/dev/null'
    ' && edmri-apply --help >/dev/null'
    ' && mrseq-python -c "import pypulseq, MRzeroCore, bart, edmri, tadred"'
)


@pytest.fixture(scope="module")
def mrseq_session(ref):
    """Dedicated session matching mrseq-env-smoke.sh: Slurm disabled, no memory
    cap for PyTorch/JAX/MRzeroCore imports, and a disposable home for ED_MRI's
    ~/.cache/edmri/results write probe."""
    s = Session(ref, env={"SCIDESKTOP_SLURM": "no"})
    try:
        yield s.run()
    finally:
        with defer_sigterm():
            s.remove()


@pytest.mark.ports(
    "mrseq-env-smoke.sh",
    "Jupyter server ready",
    "mrseq kernel passes end-to-end Pulseq, MRzero, BART, SigPy, FINUFFT, DIPY, ED_MRI & NiiVue checks",
)
def test_mrseq_kernel(mrseq_session):
    out, base = run_kernels(
        mrseq_session,
        ("mrseq", KERNEL_CODE),
        ("python3", "import sys; print(sys.executable)"),
        ws_timeout=180,
    )
    assert "MRSEQ_OK" in out, out
    assert base.startswith("/opt/conda/"), base


@pytest.mark.ports(
    "mrseq-env-smoke.sh",
    "CLI tools (git-lfs, edmri-optimise, edmri-apply, mrseq-python) work in login shells",
)
def test_mrseq_clis_in_login_shell(mrseq_session):
    run = mrseq_session.sh(CLIS)
    assert run.returncode == 0, (run.stdout + run.stderr)[-2000:]


def test_example_notebooks_seeded(mrseq_session):
    run = mrseq_session.exec(
        "/opt/mrseq-env/bin/python",
        "-c",
        """
import json, pathlib
root = pathlib.Path.home() / "mritogetherthon-pipeline"
expected = {
    "day1/placenta_b_optimisation.ipynb": "mrseq",
    "day1/pulseq/notebooks/level1_beginner.ipynb": "mrseq",
    "day1/pulseq/notebooks/level2_advanced.ipynb": "mrseq",
    "day1/pulseq/notebooks/level3_expert.ipynb": "mrseq",
    "day1/pulseq/notebooks/solution.ipynb": "mrseq",
    "day2/reconstruction/day2_dwi_epi_reconstruction.ipynb": "mrseq",
    "day2/simulation/day2_dwi_epi_simulation.ipynb": "julia-1.14",
}
for rel, kernel in expected.items():
    p = root / rel
    assert p.is_file(), f"missing {p}"
    ks = json.loads(p.read_text())["metadata"]["kernelspec"]["name"]
    assert ks == kernel, f"{rel}: expected kernel {kernel}, got {ks}"
setup = (root / "day2/simulation/setup.jl").read_text()
assert 'uiHost = "127.0.0.1"' in setup
assert "JUPYTERHUB_SERVICE_PREFIX" in setup
print("EXAMPLES_OK", len(expected))
""",
    )
    assert run.returncode == 0 and "EXAMPLES_OK 7" in run.stdout, run.stdout + run.stderr
