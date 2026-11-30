"""The dermatology-env component, in a session with EESSI mounted.

The dermatology kernel: dermatology imaging, colorimetry (CIELAB/ITA), a
DICOM-VL roundtrip, an OpenSlide tiled-TIFF read, OME-TIFF/OME-Zarr bioio
roundtrips and 3D surface mesh analysis. The default python3 kernel stays on
/opt/conda, and the domain's EESSI desktop launcher tile (app-eessi-napari)
registers.
"""
import pytest
from harness.envs import run_kernels, servers_info, terminal_launchers_without_disable_server

KERNEL_CODE = """
import math, pathlib, site, sys, tempfile
import numpy as np
import scipy, pandas, matplotlib, seaborn, sklearn, statsmodels, dask, xarray, imageio, tifffile, imagecodecs, zarr, openslide, pydicom, colour, trimesh, ome_zarr, bioio, watermark
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, VLPhotographicImageStorage, generate_uid
from skimage.filters import gaussian
from ome_zarr.writer import write_image
from bioio import BioImage

assert sys.executable.startswith("/opt/dermatology-env/"), sys.executable
assert site.ENABLE_USER_SITE is False, f"expected user site disabled, got {site.ENABLE_USER_SITE}"
work = pathlib.Path(tempfile.mkdtemp())

# 1. Whole-slide tiled TIFF read via OpenSlide
rgb = np.full((64, 64, 3), [210, 165, 140], dtype=np.uint8)
rgb[16:48, 16:48] = [95, 55, 45]
wsi_path = work / "biopsy.tif"
tifffile.imwrite(wsi_path, rgb, tile=(32, 32), photometric="rgb")
slide = openslide.OpenSlide(str(wsi_path))
dims = slide.dimensions
assert dims == (64, 64), dims
region = np.asarray(slide.read_region((0, 0), 0, (64, 64)).convert("RGB"))
assert np.array_equal(region, rgb), region.shape
slide.close()

# 2. Colorimetry: sRGB -> CIELAB + Individual Typology Angle (ITA degrees)
xyz = colour.sRGB_to_XYZ(rgb[0, 0] / 255.0)
L, a, b = colour.XYZ_to_Lab(xyz)
ita = math.degrees(math.atan2(L - 50.0, b))
assert -90.0 < ita < 90.0, ita

# 3. DICOM-VL dermoscopy roundtrip via pydicom
fm = FileMetaDataset()
fm.MediaStorageSOPClassUID = VLPhotographicImageStorage
fm.MediaStorageSOPInstanceUID = generate_uid()
fm.TransferSyntaxUID = ExplicitVRLittleEndian
ds = FileDataset(str(work / "derm.dcm"), {}, file_meta=fm, preamble=b"\\0" * 128)
ds.SOPClassUID = fm.MediaStorageSOPClassUID
ds.SOPInstanceUID = fm.MediaStorageSOPInstanceUID
ds.Modality = "XC"
ds.PhotometricInterpretation = "RGB"
ds.SamplesPerPixel = 3
ds.PlanarConfiguration = 0
ds.Rows, ds.Columns = 64, 64
ds.BitsAllocated = 8
ds.BitsStored = 8
ds.HighBit = 7
ds.PixelRepresentation = 0
ds.PixelData = rgb.tobytes()
dcm_path = work / "derm.dcm"
ds.save_as(dcm_path, enforce_file_format=True)
reloaded = pydicom.dcmread(dcm_path)
assert reloaded.Modality == "XC" and np.array_equal(reloaded.pixel_array, rgb)

# 4. OME-TIFF & OME-Zarr bioio roundtrip
vol = np.zeros((4, 16, 16), dtype=np.uint16)
vol[1:3, 4:12, 4:12] = 1000
filt = gaussian(vol.astype(np.float32), sigma=1.0)
assert filt.shape == vol.shape and float(filt.max()) > 0.0
tif_path = work / "stack.ome.tif"
tifffile.imwrite(tif_path, vol, ome=True, metadata={"axes": "ZYX"})
img = BioImage(tif_path)
assert np.array_equal(img.get_image_data("ZYX"), vol)
zarr_path = work / "sample.ome.zarr"
root = zarr.open_group(str(zarr_path), mode="w")
write_image(image=vol, group=root, axes="zyx")
zimg = BioImage(zarr_path)
assert np.array_equal(zimg.get_image_data("ZYX"), vol)

# 5. 3D total-body photography surface mesh check via trimesh
mesh = trimesh.creation.icosphere(subdivisions=2, radius=10.0)
assert mesh.is_watertight and mesh.area > 0.0

print("DERM_OK", dims, round(ita, 1), round(float(mesh.area), 1))
"""


@pytest.mark.ports("dermatology-env-smoke.sh", "dermatology kernel, WSI/DICOM/colorimetry/3D mesh roundtrips passed")
def test_dermatology_kernel(eessi_session):
    out, base = run_kernels(eessi_session, ("dermatology", KERNEL_CODE), ("python3", "import sys; print(sys.executable)"))
    assert "DERM_OK" in out, out
    assert base.startswith("/opt/conda/"), base


@pytest.mark.ports("dermatology-env-smoke.sh", "JupyterLab launcher registers app-eessi-napari when EESSI is mounted")
def test_eessi_launcher_registers(eessi_session):
    assert '"app-eessi-napari"' in servers_info(eessi_session)


@pytest.mark.ports("dermatology-env-smoke.sh", "all xfce4-terminal EESSI desktop launchers pass --disable-server")
def test_eessi_terminal_launchers_disable_server(eessi_session):
    assert terminal_launchers_without_disable_server(eessi_session) == ""
