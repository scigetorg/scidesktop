"""The mrseq-env component in a dedicated session (Slurm disabled, no memory
cap, disposable home): the mrseq Jupyter kernel (PyPulseq, MRzeroCore, SigPy,
BART, FINUFFT/MRI-NUFFT, DIPY, SimpleITK, NiBabel, ED_MRI, TADRED, ipyniivue,
and friends), isolation of the base python3 kernel on /opt/conda, and CLI tools
in a login shell.
"""
import re
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from harness.envs import NIIVUE_CHECK, run_kernels
from harness.probes import http
from harness.session import TOKEN, Session, defer_sigterm

KERNEL_CODE = NIIVUE_CHECK + """
import contextlib, io, os, pathlib, site, sys, tempfile
import numpy as np, scipy, matplotlib, pandas, h5py, ismrmrd, nibabel as nib, pydicom
import pypulseq as pp, MRzeroCore as mr0, sigpy as sp, torch, skimage, dipy
import hydra, omegaconf, jax, edmri, tadred, voxelmorph, neurite, SimpleITK as sitk
import medutils, mrinufft, finufft, pytorch_lightning, torchmetrics, optuna
import pingouin, cv2, runstats, xmltodict, ipympl, jupytext, nbstripout, watermark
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
assert sum(int((rep.adc_usage > 0).sum()) for rep in mr0_seq) == adc.num_samples

# 2. Day 2: SigPy + BART + cfl + ISMRMRD roundtrip
img = sp.shepp_logan((32, 32))
assert np.allclose(sp.ifft(sp.fft(img)), img, atol=1e-6)
assert bart.bart(1, "phantom -x 16").shape == (16, 16)
rng = np.random.default_rng(0)
arr = (rng.standard_normal((8, 8)) + 1j * rng.standard_normal((8, 8))).astype(np.complex64)
cfl.writecfl(str(work / "x"), arr)
assert np.allclose(cfl.readcfl(str(work / "x")), arr)
dset = ismrmrd.Dataset(str(work / "raw.mrd"), "dataset", create_if_needed=True)
dset.append_array("kspace", arr)
dset.close()
dset = ismrmrd.Dataset(str(work / "raw.mrd"), "dataset", create_if_needed=False)
np.testing.assert_array_equal(dset.read_array("kspace", 0), arr)
dset.close()

# 3. The forward and adjoint nonuniform transforms must preserve the inner product.
traj = rng.uniform(-0.5, 0.5, (256, 2)).astype(np.float32)
op = mrinufft.get_operator("finufft")(traj, shape=(32, 32), n_coils=1, density=False)
image = (rng.standard_normal((32, 32)) + 1j * rng.standard_normal((32, 32))).astype(np.complex64)
k = op.op(image)
probe = (rng.standard_normal(k.shape) + 1j * rng.standard_normal(k.shape)).astype(np.complex64)
adjoint = op.adj_op(probe)
assert adjoint.shape == image.shape
np.testing.assert_allclose(np.vdot(k, probe), np.vdot(image, adjoint), rtol=5e-5, atol=1e-4)

# 4. Pass one frame of a NIfTI file to SimpleITK, which indexes arrays in reverse order.
vol = np.zeros((7, 8, 9, 4), dtype=np.float32)
vol[2, 3, 4, 1] = 42
nii_path = work / "dwi.nii.gz"
nib.save(nib.Nifti1Image(vol, np.eye(4)), nii_path)
loaded = nib.load(nii_path).get_fdata()
np.testing.assert_array_equal(loaded, vol)
frame = sitk.GetImageFromArray(loaded[..., 1])
assert frame.GetSize() == (9, 8, 7) and frame[4, 3, 2] == 42
check_niivue(nii_path)
from edmri.paths import CONFIG_PATH, RESULTS_PATH
assert (CONFIG_PATH / "optimise_default.yaml").is_file()
RESULTS_PATH.mkdir(parents=True, exist_ok=True)
probe = RESULTS_PATH / ".write-probe"
probe.write_text("ok")
probe.unlink()

print("MRSEQ_OK", pp.__version__, torch.__version__, mr0.__version__)
"""

TENSORBOARD_CODE = """
import http.client, os
get_ipython().run_line_magic("load_ext", "tensorboard")
get_ipython().run_line_magic("tensorboard", "--logdir /tmp/tb-smoke --port 6123")
path = os.environ["TENSORBOARD_PROXY_URL"].replace("%PORT%", "6123")

def status(**headers):
    c = http.client.HTTPConnection("127.0.0.1", 8888, timeout=30)
    c.request("GET", path, headers=headers)
    r = c.getresponse()
    return r.status, "TensorBoard" in r.read().decode()

print("PATH", path)
print("LOGGED_IN", *status(Authorization="token TOKEN"))
print("ANONYMOUS", *status())
""".replace("TOKEN", TOKEN)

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


def test_mrseq_kernel(mrseq_session):
    out, base = run_kernels(
        mrseq_session,
        ("mrseq", KERNEL_CODE),
        ("python3", "import sys; print(sys.executable)"),
        ws_timeout=180,
    )
    assert "MRSEQ_OK" in out, out
    assert base.startswith("/opt/conda/"), base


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
assert "SCIDESKTOP_BASE_URL" in setup and "scidesktop_komaui" in setup
print("EXAMPLES_OK", len(expected))
""",
    )
    assert run.returncode == 0 and "EXAMPLES_OK 7" in run.stdout, run.stdout + run.stderr


def test_ipympl_frontend_is_offered_to_jupyterlab(mrseq_session):
    """test/browser-smoke.sh draws the figure."""
    run = mrseq_session.sh("/opt/conda/bin/jupyter labextension list 2>&1")
    assert re.search(r"jupyter-matplotlib v\S+.*enabled.*OK", run.stdout), run.stdout


@pytest.mark.parametrize("base_url", ["/", "/user/mrseq-smoke/"])
def test_tensorboard_opens_through_the_session(new_session, base_url):
    """%tensorboard points at the session's own URL with no setup, and only
    someone logged in to the session gets TensorBoard there."""
    s = new_session(env={"SCIDESKTOP_SLURM": "no"}, base_url=base_url)
    out, = run_kernels(s, ("mrseq", TENSORBOARD_CODE), ws_timeout=180)
    assert f"PATH {base_url}proxy/6123/" in out, out
    assert "LOGGED_IN 200 True" in out, out
    assert re.search(r"ANONYMOUS (302|403) False", out), out


def test_notebook_komaui(mrseq_session):
    """Run the window part of setup.jl in IJulia, without downloading phantoms."""
    s = mrseq_session
    code = """
using KomaMRI
setup = read(joinpath(homedir(), "mritogetherthon-pipeline/day2/simulation/setup.jl"), String)
include_string(Main, setup[first(findfirst("uiPort =", setup)):end])
write("/tmp/window-port", string(w.server[].port))
timedwait(() -> isfile("/tmp/window-done"), 90)
close(w)
println("WINDOW_OK")
"""
    with ThreadPoolExecutor(max_workers=1) as pool:
        window = pool.submit(run_kernels, s, ("julia-1.14", code), ws_timeout=300)
        try:
            for _ in range(180):
                port = s.exec("cat", "/tmp/window-port").stdout.strip()
                if port or window.done():
                    break
                time.sleep(1)
            if window.done():
                window.result()
            assert port.isdecimal(), port
            reply = s.exec("curl", "-sS", "-m", "30", "-o", "/dev/null", "-w", "%{http_code}",
                           f"http://127.0.0.1:{port}/", user="2001:100")
            assert reply.stdout == "403", f"other user received HTTP {reply.stdout}: {reply.stderr}"
            status, html = http(s, "/komaui-notebook/", timeout=60)
            assert status == "200" and "<title>KomaUI</title>" in html, (status, html[:200])
        finally:
            s.exec("touch", "/tmp/window-done")
        assert "WINDOW_OK" in window.result()[0]
