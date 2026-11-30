"""The neuroimaging-env component, in a session with EESSI mounted.

The neuroimaging CLIs on PATH, the patched ipyniivue shared frontend bundle
served behind Jupyter's login, and the neuroimaging kernel: the neuroimaging
stack, ipyniivue and a local DataLad create/save/get roundtrip using the
shared git-annex. The default python3 kernel stays on /opt/conda, and the
domain's EESSI desktop launcher tile (app-eessi-r-bioconductor) registers.
"""
import pytest
from harness.envs import run_kernels, servers_info, terminal_launchers_without_disable_server
from harness.session import TOKEN

CLIS = """
set -euo pipefail
nf-core --version >/dev/null
nipoppy --version >/dev/null
bosh version >/dev/null
nipypecli --help >/dev/null
osf --version >/dev/null
"""

# The patched ipyniivue shared bundle is served behind auth and refused without it.
ASSET_CHECK = """
import pathlib
import sys
import urllib.error
import urllib.request

base = "http://127.0.0.1:8888"
headers = {"Authorization": f"token {sys.argv[1]}"}
assets = list(pathlib.Path("/opt/neuroimaging-env/static").glob("scidesktop-ipyniivue.*.js"))
assert len(assets) == 1, assets
asset_path = f"/neuroimaging-ipyniivue/{assets[0].name}"
r_auth = urllib.request.Request(base + asset_path, headers=headers)
with urllib.request.urlopen(r_auth, timeout=15) as resp:
    assert resp.status == 200
    assert "javascript" in resp.headers.get("Content-Type", "")
    body = resp.read().decode("utf-8", errors="replace")
    assert "createWidgetDefinition" in body and "scidesktop-ipyniivue-model-cleanup" in body

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

no_redirect = urllib.request.build_opener(_NoRedirect)
try:
    with no_redirect.open(base + asset_path, timeout=15) as resp:
        assert resp.status in (302, 401, 403), f"unauthenticated asset returned {resp.status}"
except urllib.error.HTTPError as exc:
    assert exc.code in (302, 401, 403), f"unauthenticated asset returned {exc.code}"
"""

KERNEL_CODE = """
import os, pathlib, shutil, site, subprocess, sys, tempfile
import numpy as np
import nibabel as nib
import nipype, niwrap, pydra, nipoppy, ipyniivue, datalad, datalad_osf, osfclient, matplotlib, scipy, pandas, watermark, xnat
img = nib.Nifti1Image(np.ones((4, 4, 4), dtype=np.float32), np.eye(4))
nv = ipyniivue.NiiVue()
assert "scidesktop-ipyniivue-shared-bundle" in (pathlib.Path(ipyniivue.__file__).parent / "static/widget.js").read_text()
assert sys.executable.startswith("/opt/neuroimaging-env/"), sys.executable
assert site.ENABLE_USER_SITE is False, f"expected user site disabled, got {site.ENABLE_USER_SITE}"
assert shutil.which("git-annex") is not None, "PATH lost git-annex"
work = pathlib.Path(tempfile.mkdtemp())
os.environ["GIT_CONFIG_GLOBAL"] = str(work / "gitconfig")
subprocess.run(["git", "config", "--global", "user.name", "smoke"], check=True)
subprocess.run(["git", "config", "--global", "user.email", "smoke@example.invalid"], check=True)
from datalad import api as dl
ds = dl.create(str(work / "origin"), result_renderer="disabled")
(work / "origin" / "data.bin").write_bytes(b"neuro-datalad-ok")
dl.save(dataset=ds, message="add", result_renderer="disabled")
clone = dl.clone(source=str(work / "origin"), path=str(work / "clone"), result_renderer="disabled")
dl.get(dataset=clone, path=str(work / "clone" / "data.bin"), result_renderer="disabled")
assert (work / "clone" / "data.bin").read_bytes() == b"neuro-datalad-ok"
print("NEURO_OK", img.shape, type(nv).__name__)
"""


@pytest.mark.ports("neuroimaging-env-smoke.sh", "neuroimaging CLIs (nf-core, nipoppy, bosh, nipypecli, osf) available on PATH")
def test_neuroimaging_clis_on_path(eessi_session):
    run = eessi_session.sh(CLIS)
    assert run.returncode == 0, (run.stdout + run.stderr)[-2000:]


@pytest.mark.ports("neuroimaging-env-smoke.sh", "neuroimaging kernel, DataLad roundtrip, and patched ipyniivue asset passed")
def test_neuroimaging_kernel(eessi_session):
    """git's global config goes to a file in the kernel's own folder, so the
    session's home is left as it was."""
    run = eessi_session.exec("/opt/conda/bin/python", "-c", ASSET_CHECK, TOKEN, user=None)
    assert run.returncode == 0, f"patched ipyniivue asset:\n{(run.stdout + run.stderr)[-2000:]}"
    out, base = run_kernels(eessi_session, ("neuroimaging", KERNEL_CODE), ("python3", "import sys; print(sys.executable)"))
    assert "NEURO_OK (4, 4, 4) NiiVue" in out, out
    assert base.startswith("/opt/conda/"), base


@pytest.mark.ports("neuroimaging-env-smoke.sh", "JupyterLab launcher registers app-eessi-r-bioconductor when EESSI is mounted")
def test_eessi_launcher_registers(eessi_session):
    assert '"app-eessi-r-bioconductor"' in servers_info(eessi_session)


@pytest.mark.ports("neuroimaging-env-smoke.sh", "all xfce4-terminal EESSI desktop launchers pass --disable-server")
def test_eessi_terminal_launchers_disable_server(eessi_session):
    assert terminal_launchers_without_disable_server(eessi_session) == ""
