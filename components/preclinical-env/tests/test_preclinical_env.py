"""The preclinical-env component, in a session with EESSI mounted.

The preclinical kernel: NIfTI (nibabel), SimpleITK resampling, a DICOM
roundtrip (pydicom), brkraw import and ipyniivue widget creation. The default
python3 kernel stays on /opt/conda, and the domain's EESSI desktop launcher
tile (app-eessi-napari) registers.
"""
import pytest
from harness.envs import run_kernels, servers_info, terminal_launchers_without_disable_server

KERNEL_CODE = """
import pathlib, site, sys, tempfile
import numpy as np
import scipy, pandas, matplotlib, seaborn, skimage, sklearn, statsmodels, dask, xarray, imageio, tifffile, zarr, pydicom, SimpleITK as sitk, nibabel as nib, nilearn, ipyniivue, brkraw, watermark
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, MRImageStorage, generate_uid

assert sys.executable.startswith("/opt/preclinical-env/"), sys.executable
assert site.ENABLE_USER_SITE is False, f"expected user site disabled, got {site.ENABLE_USER_SITE}"
work = pathlib.Path(tempfile.mkdtemp())

# 1. NIfTI small-animal isotropic 0.1 mm volume roundtrip via nibabel
vol = np.zeros((16, 16, 16), dtype=np.float32)
vol[4:12, 4:12, 4:12] = 42.0
affine = np.diag([0.1, 0.1, 0.1, 1.0])
nii_path = work / "mouse_t2.nii.gz"
nib.save(nib.Nifti1Image(vol, affine), nii_path)
reloaded_nii = nib.load(nii_path)
assert reloaded_nii.shape == (16, 16, 16) and np.allclose(reloaded_nii.get_fdata(), vol)

# 2. SimpleITK 3D Gaussian smoothing
sitk_img = sitk.GetImageFromArray(vol)
sitk_img.SetSpacing((0.1, 0.1, 0.1))
smoothed = sitk.SmoothingRecursiveGaussian(sitk_img, sigma=0.2)
assert smoothed.GetSize() == (16, 16, 16)

# 3. DICOM MR roundtrip via pydicom
slc = (vol[:, :, 8] * 10).astype(np.uint16)
fm = FileMetaDataset()
fm.MediaStorageSOPClassUID = MRImageStorage
fm.MediaStorageSOPInstanceUID = generate_uid()
fm.TransferSyntaxUID = ExplicitVRLittleEndian
ds = FileDataset(str(work / "mri.dcm"), {}, file_meta=fm, preamble=b"\\0" * 128)
ds.SOPClassUID = fm.MediaStorageSOPClassUID
ds.SOPInstanceUID = fm.MediaStorageSOPInstanceUID
ds.Modality = "MR"
ds.PhotometricInterpretation = "MONOCHROME2"
ds.SamplesPerPixel = 1
ds.Rows, ds.Columns = slc.shape
ds.BitsAllocated = 16
ds.BitsStored = 16
ds.HighBit = 15
ds.PixelRepresentation = 0
ds.PixelData = slc.tobytes()
dcm_path = work / "mri.dcm"
ds.save_as(dcm_path, enforce_file_format=True)
reloaded_dcm = pydicom.dcmread(dcm_path)
assert reloaded_dcm.Modality == "MR" and np.array_equal(reloaded_dcm.pixel_array, slc)

# 4. ipyniivue widget instantiation
nv = ipyniivue.NiiVue()
assert nv is not None

print("PRECLIN_OK", reloaded_nii.shape, sitk.Version_VersionString())
"""


@pytest.mark.ports("preclinical-env-smoke.sh", "preclinical kernel, NIfTI/SimpleITK/DICOM/brkraw/ipyniivue checks passed")
def test_preclinical_kernel(eessi_session):
    out, base = run_kernels(eessi_session, ("preclinical", KERNEL_CODE), ("python3", "import sys; print(sys.executable)"))
    assert "PRECLIN_OK" in out, out
    assert base.startswith("/opt/conda/"), base


@pytest.mark.ports("preclinical-env-smoke.sh", "JupyterLab launcher registers app-eessi-napari when EESSI is mounted")
def test_eessi_launcher_registers(eessi_session):
    assert '"app-eessi-napari"' in servers_info(eessi_session)


@pytest.mark.ports("preclinical-env-smoke.sh", "all xfce4-terminal EESSI desktop launchers pass --disable-server")
def test_eessi_terminal_launchers_disable_server(eessi_session):
    assert terminal_launchers_without_disable_server(eessi_session) == ""
