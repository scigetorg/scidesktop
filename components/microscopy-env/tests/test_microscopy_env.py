"""The microscopy-env component, in a session with EESSI mounted.

The microscopy kernel: bioimaging imports and OME-TIFF and OME-Zarr write/read
roundtrips via tifffile, zarr, ome-zarr, scikit-image and bioio. The default
python3 kernel stays on /opt/conda, and the domain's EESSI desktop launcher
tile (app-eessi-napari) registers.
"""
from harness.envs import run_kernels, servers_info, terminal_launchers_without_disable_server

KERNEL_CODE = """
import pathlib, site, sys, tempfile
import numpy as np
import scipy, pandas, matplotlib, seaborn, sklearn, dask, xarray, imageio, tifffile, imagecodecs, zarr, ome_zarr, bioio, watermark
from skimage.filters import gaussian
from ome_zarr.writer import write_image
from bioio import BioImage

assert sys.executable.startswith("/opt/microscopy-env/"), sys.executable
assert site.ENABLE_USER_SITE is False, f"expected user site disabled, got {site.ENABLE_USER_SITE}"
work = pathlib.Path(tempfile.mkdtemp())

# Synthetic 3D microscopy stack: Gaussian filter + OME-TIFF/BioImage roundtrip
vol = np.zeros((4, 16, 16), dtype=np.uint16)
vol[1:3, 4:12, 4:12] = 1000
filt = gaussian(vol.astype(np.float32), sigma=1.0)
assert filt.shape == vol.shape and float(filt.max()) > 0.0, (filt.shape, float(filt.max()))
tif_path = work / "stack.ome.tif"
tifffile.imwrite(tif_path, vol, ome=True, metadata={"axes": "ZYX"})
img = BioImage(tif_path)
assert img.dims.order == "TCZYX" and img.data.shape[-3:] == (4, 16, 16), img.data.shape
tif_zyx = img.get_image_data("ZYX")
assert tif_zyx.dtype == vol.dtype and np.array_equal(tif_zyx, vol), (tif_zyx.dtype, tif_zyx.shape)

# OME-Zarr write + BioImage/zarr read roundtrip
zarr_path = work / "sample.ome.zarr"
root = zarr.open_group(str(zarr_path), mode="w")
write_image(image=vol, group=root, axes="zyx")
zimg = BioImage(zarr_path)
assert zimg.data.shape[-3:] == (4, 16, 16), zimg.data.shape
zarr_zyx = zimg.get_image_data("ZYX")
assert zarr_zyx.dtype == vol.dtype and np.array_equal(zarr_zyx, vol), (zarr_zyx.dtype, zarr_zyx.shape)
print("MICRO_OK", img.data.shape, zimg.data.shape, round(float(filt.max()), 1))
"""


def test_microscopy_kernel(eessi_session):
    out, base = run_kernels(eessi_session, ("microscopy", KERNEL_CODE), ("python3", "import sys; print(sys.executable)"))
    assert "MICRO_OK" in out, out
    assert base.startswith("/opt/conda/"), base


def test_eessi_launcher_registers(eessi_session):
    assert '"app-eessi-napari"' in servers_info(eessi_session)


def test_eessi_terminal_launchers_disable_server(eessi_session):
    assert terminal_launchers_without_disable_server(eessi_session) == ""


def test_webknossos_launcher_link_enabled(eessi_session):
    """microdesktop enables the optional WEBKNOSSOS launcher tile via drop-in."""
    run = eessi_session.exec("/opt/conda/bin/python", "-c", """
import sys
sys.path.append("/opt/launcher-links/lib")
from scidesktop_launcher_links.handlers import collect_links

def webknossos_links(env):
    return [link for link in collect_links(environ=env) if link["id"] == "webknossos"]

assert webknossos_links({}) == []
links = webknossos_links({"SCIDESKTOP_WEBKNOSSOS_URL": "https://webknossos.example.org/jh-auth/login"})
assert len(links) == 1, links
assert links[0]["title"] == "WEBKNOSSOS", links
assert links[0]["url"] == "https://webknossos.example.org/jh-auth/login", links
assert links[0]["icon"] == "webknossos", links
""")
    assert run.returncode == 0, f"webknossos launcher link: {run.stdout}{run.stderr}"
