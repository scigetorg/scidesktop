#!/bin/bash
# End-to-end check of the mrseq-env component inside an assembled image:
#   - JupyterLab `mrseq` kernel executes Pulseq, MRzeroCore, SigPy, FINUFFT/MRI-NUFFT,
#     BART (CLI + bart.py/cfl.py), ESPIRiT, DIPY, SimpleITK, NiBabel, pydicom, ISMRMRD,
#     VoxelMorph, Neurite, medutils-mri, MERLIN, JAX, ED_MRI, TADRED, ipyniivue, ipympl
#   - ED_MRI CLI (`edmri-optimise` / `edmri-apply`) writes to user-writable RESULTS_PATH
#   - Base `python3` kernel remains isolated on /opt/conda
# Usage: ./test/mrseq-env-smoke.sh [image]
set -euo pipefail

IMAGE="${1:-mrseqdesktop}"
TOKEN="mrseq-smoke-token"
NAME="scidesktop-mrseq-smoke-$$"
FAILED=0
pass() { echo "  PASS  $*"; }
fail() { echo "  FAIL  $*"; FAILED=$((FAILED + 1)); }

cleanup() {
    docker rm -f "${NAME}" >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "=== mrseq-env smoke: ${IMAGE} ==="
docker run -d --name "${NAME}" --shm-size=1g \
    -e "JUPYTER_TOKEN=${TOKEN}" \
    -e "SCIDESKTOP_SLURM=no" \
    "${IMAGE}" >/dev/null

ready=0
for _ in $(seq 1 90); do
    if docker exec "${NAME}" curl -fsS -o /dev/null -H "Authorization: token ${TOKEN}" \
        "http://127.0.0.1:8888/api/kernelspecs" 2>/dev/null; then
        ready=1
        break
    fi
    sleep 1
done
if [ "${ready}" -ne 1 ]; then
    docker logs "${NAME}" > "/tmp/${NAME}.log" 2>&1 || true
    fail "Jupyter server became ready (log at /tmp/${NAME}.log)"
    exit 1
fi
pass "Jupyter server ready"

if docker exec "${NAME}" /opt/conda/bin/python - <<'PY'; then
import json, urllib.request, uuid
import websocket

BASE = "http://127.0.0.1:8888"
TOKEN = "mrseq-smoke-token"
HDR = {"Authorization": f"token {TOKEN}", "Content-Type": "application/json"}

def req(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, headers=HDR, method=method)
    with urllib.request.urlopen(r, timeout=60) as resp:
        raw = resp.read()
        return json.loads(raw) if raw else None

specs = req("GET", "/api/kernelspecs")["kernelspecs"]
assert "mrseq" in specs, sorted(specs)
assert "python3" in specs, sorted(specs)

def run_code(kernel_name, code):
    k = req("POST", "/api/kernels", {"name": kernel_name})
    kid = k["id"]
    try:
        ws = websocket.create_connection(
            f"ws://127.0.0.1:8888/api/kernels/{kid}/channels?token={TOKEN}",
            timeout=180,
        )
        msg_id = str(uuid.uuid4())
        ws.send(json.dumps({
            "header": {
                "msg_id": msg_id,
                "username": "smoke",
                "session": str(uuid.uuid4()),
                "msg_type": "execute_request",
                "version": "5.3",
            },
            "parent_header": {},
            "metadata": {},
            "content": {
                "code": code,
                "silent": False,
                "store_history": False,
                "user_expressions": {},
                "allow_stdin": False,
            },
            "buffers": [],
            "channel": "shell",
        }))
        out, err = [], []
        while True:
            msg = json.loads(ws.recv())
            if msg.get("parent_header", {}).get("msg_id") != msg_id:
                continue
            mtype = msg["msg_type"]
            if mtype == "stream":
                out.append(msg["content"]["text"])
            elif mtype == "error":
                err.append(f'{msg["content"]["ename"]}: {msg["content"]["evalue"]}')
            elif mtype == "status" and msg["content"]["execution_state"] == "idle":
                break
        ws.close()
        if err:
            raise AssertionError("; ".join(err))
        return "".join(out).strip()
    finally:
        req("DELETE", f"/api/kernels/{kid}")

mrseq_out = run_code("mrseq", """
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
""")
assert "MRSEQ_OK" in mrseq_out, mrseq_out

base_out = run_code("python3", "import sys; print(sys.executable)")
assert base_out.startswith("/opt/conda/"), base_out
print(mrseq_out)
PY
    pass "mrseq kernel passes end-to-end Pulseq, MRzero, BART, SigPy, FINUFFT, DIPY, ED_MRI & NiiVue checks"
else
    fail "mrseq kernel passes end-to-end Pulseq, MRzero, BART, SigPy, FINUFFT, DIPY, ED_MRI & NiiVue checks"
fi

if docker exec "${NAME}" bash -lc 'git-lfs --version && edmri-optimise --help >/dev/null && edmri-apply --help >/dev/null && mrseq-python -c "import pypulseq, MRzeroCore, bart, edmri, tadred"'; then
    pass "CLI tools (git-lfs, edmri-optimise, edmri-apply, mrseq-python) work in login shells"
else
    fail "CLI tools (git-lfs, edmri-optimise, edmri-apply, mrseq-python) work in login shells"
fi

echo
if [ "${FAILED}" -eq 0 ]; then
    echo "mrseq-env smoke: all checks passed"
else
    docker logs "${NAME}" > "/tmp/${NAME}.log" 2>&1 || true
    echo "mrseq-env smoke: ${FAILED} check(s) failed; container log at /tmp/${NAME}.log"
fi
exit "${FAILED}"
