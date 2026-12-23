#!/usr/bin/env python3
"""Component self-test for mrseq-env (runs in the `test` stage on `os` + `bart`)."""
import contextlib
import io
import json
import os
import tempfile

import numpy as np
import scipy  # noqa: F401
import matplotlib  # noqa: F401
import pandas  # noqa: F401
import h5py  # noqa: F401
import ismrmrd  # noqa: F401
import nibabel  # noqa: F401
import pydicom  # noqa: F401
import pypulseq as pp
import MRzeroCore  # noqa: F401
import sigpy as sp
import torch
import skimage  # noqa: F401
import dipy  # noqa: F401
import hydra  # noqa: F401
import omegaconf  # noqa: F401
import jax  # noqa: F401
import edmri  # noqa: F401
import tadred  # noqa: F401
import voxelmorph  # noqa: F401
import neurite  # noqa: F401
import SimpleITK  # noqa: F401
import medutils  # noqa: F401
import mrinufft
import finufft  # noqa: F401
import pytorch_lightning  # noqa: F401
import torchmetrics  # noqa: F401
import optuna  # noqa: F401
import pingouin  # noqa: F401
import cv2  # noqa: F401
import runstats  # noqa: F401
import xmltodict  # noqa: F401
import ipyniivue  # noqa: F401
import ipympl  # noqa: F401
import jupytext  # noqa: F401
import nbstripout  # noqa: F401
import watermark  # noqa: F401
import bart
import cfl
import espirit  # noqa: F401

with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    import merlinpy  # noqa: F401
    import merlinth  # noqa: F401

# Check kernelspec
spec = json.load(open("/usr/local/share/jupyter/kernels/mrseq/kernel.json"))
assert os.access(spec["argv"][0], os.X_OK), spec["argv"]
assert spec["env"].get("PYTHONNOUSERSITE") == "1", spec["env"]
assert spec["env"].get("BART_TOOLBOX_PATH") == "/opt/bart", spec["env"]
assert spec["env"].get("WORKSHOP_NO_VENV") == "1", spec["env"]
assert spec["env"].get("TENSORBOARD_PROXY_URL") == "${SCIDESKTOP_BASE_URL}proxy/%PORT%/", spec["env"]

# Check that JupyterLab finds the kernel's own ipympl frontend
assert os.path.isfile("/usr/local/share/jupyter/labextensions/jupyter-matplotlib/package.json")

# Check Pulseq sequence design & timing
sys_opts = pp.Opts(max_grad=32, grad_unit="mT/m", max_slew=130, slew_unit="T/m/s")
seq = pp.Sequence(sys_opts)
seq.add_block(pp.make_block_pulse(flip_angle=0.1, duration=1e-3, system=sys_opts))
seq.add_block(pp.make_adc(num_samples=64, duration=3.2e-3, system=sys_opts))
ok, errors = seq.check_timing()
assert ok, errors

# Check SigPy FFT roundtrip
img = sp.shepp_logan((32, 32))
assert np.allclose(sp.ifft(sp.fft(img)), img, atol=1e-6)

# Check FINUFFT via MRI-NUFFT
rng = np.random.default_rng(0)
traj = rng.uniform(-0.5, 0.5, (256, 2)).astype(np.float32)
op = mrinufft.get_operator("finufft")(traj, shape=(32, 32), n_coils=1, density=False)
k = op.op((rng.standard_normal((32, 32)) + 1j * rng.standard_normal((32, 32))).astype(np.complex64))
assert op.adj_op(k).shape == (32, 32)

# Check BART CLI via bart.py & cfl.py
os.environ["BART_TOOLBOX_PATH"] = "/opt/bart"
os.environ["TOOLBOX_PATH"] = "/opt/bart"
assert bart.bart(1, "phantom -x 16").shape == (16, 16)
with tempfile.TemporaryDirectory() as d:
    arr = (rng.standard_normal((8, 8)) + 1j * rng.standard_normal((8, 8))).astype(np.complex64)
    cfl.writecfl(f"{d}/x", arr)
    assert np.allclose(cfl.readcfl(f"{d}/x"), arr)

# Check ED_MRI paths point to user-writable folder and config exists
from edmri.paths import CONFIG_PATH, RESULTS_PATH

assert (CONFIG_PATH / "optimise_default.yaml").is_file()
assert not str(RESULTS_PATH).startswith("/opt/"), RESULTS_PATH

print("mrseq-env ok:", spec["display_name"], "pypulseq:", pp.__version__, "torch:", torch.__version__)
