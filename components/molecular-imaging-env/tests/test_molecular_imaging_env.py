"""The molecular-imaging-env component, in a session with EESSI mounted.

The molecular-imaging kernel: NIfTI (nibabel), SimpleITK smoothing, a DICOM
PET roundtrip (pydicom and highdicom) and ipyniivue widget creation. The
default python3 kernel stays on /opt/conda, and the domain's EESSI desktop
launcher tile (app-eessi-napari) registers.
"""
import pytest
from harness.envs import run_kernels, servers_info, terminal_launchers_without_disable_server

KERNEL_CODE = """
import pathlib, site, sys, tempfile
import numpy as np
import scipy, pandas, matplotlib, seaborn, skimage, sklearn, statsmodels, pydicom, highdicom, SimpleITK as sitk, nibabel as nib, nilearn, ipyniivue, watermark
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, PositronEmissionTomographyImageStorage, generate_uid

assert sys.executable.startswith("/opt/molecular-imaging-env/"), sys.executable
assert site.ENABLE_USER_SITE is False, f"expected user site disabled, got {site.ENABLE_USER_SITE}"
work = pathlib.Path(tempfile.mkdtemp())

# 1. NIfTI PET SUV volume roundtrip via nibabel
vol = np.zeros((16, 16, 16), dtype=np.float32)
vol[5:11, 5:11, 5:11] = 8.5
affine = np.diag([2.0, 2.0, 2.0, 1.0])
nii_path = work / "pet_suv.nii.gz"
nib.save(nib.Nifti1Image(vol, affine), nii_path)
reloaded_nii = nib.load(nii_path)
assert reloaded_nii.shape == (16, 16, 16) and np.allclose(reloaded_nii.get_fdata(), vol)

# 2. SimpleITK 3D smoothing
sitk_img = sitk.GetImageFromArray(vol)
sitk_img.SetSpacing((2.0, 2.0, 2.0))
smoothed = sitk.SmoothingRecursiveGaussian(sitk_img, sigma=2.0)
assert smoothed.GetSize() == (16, 16, 16)

# 3. DICOM PT roundtrip via pydicom + highdicom UID check
slc = (vol[:, :, 8] * 100).astype(np.uint16)
fm = FileMetaDataset()
fm.MediaStorageSOPClassUID = PositronEmissionTomographyImageStorage
fm.MediaStorageSOPInstanceUID = highdicom.UID()
fm.TransferSyntaxUID = ExplicitVRLittleEndian
ds = FileDataset(str(work / "pet.dcm"), {}, file_meta=fm, preamble=b"\\0" * 128)
ds.SOPClassUID = fm.MediaStorageSOPClassUID
ds.SOPInstanceUID = fm.MediaStorageSOPInstanceUID
ds.Modality = "PT"
ds.PhotometricInterpretation = "MONOCHROME2"
ds.SamplesPerPixel = 1
ds.Rows, ds.Columns = slc.shape
ds.BitsAllocated = 16
ds.BitsStored = 16
ds.HighBit = 15
ds.PixelRepresentation = 0
ds.PixelData = slc.tobytes()
dcm_path = work / "pet.dcm"
ds.save_as(dcm_path, enforce_file_format=True)
reloaded_dcm = pydicom.dcmread(dcm_path)
assert reloaded_dcm.Modality == "PT" and np.array_equal(reloaded_dcm.pixel_array, slc)

# 4. ipyniivue widget instantiation
nv = ipyniivue.NiiVue()
assert nv is not None

print("MOLIMG_OK", reloaded_nii.shape, sitk.Version_VersionString())
"""


@pytest.mark.ports("molecular-imaging-env-smoke.sh", "molecular-imaging kernel, NIfTI/SimpleITK/DICOM/highdicom/ipyniivue checks passed")
def test_molecular_imaging_kernel(eessi_session):
    out, base = run_kernels(eessi_session, ("molecular-imaging", KERNEL_CODE), ("python3", "import sys; print(sys.executable)"))
    assert "MOLIMG_OK" in out, out
    assert base.startswith("/opt/conda/"), base


@pytest.mark.ports("molecular-imaging-env-smoke.sh", "JupyterLab launcher registers app-eessi-napari when EESSI is mounted")
def test_eessi_launcher_registers(eessi_session):
    assert '"app-eessi-napari"' in servers_info(eessi_session)


@pytest.mark.ports("molecular-imaging-env-smoke.sh", "all xfce4-terminal EESSI desktop launchers pass --disable-server")
def test_eessi_terminal_launchers_disable_server(eessi_session):
    assert terminal_launchers_without_disable_server(eessi_session) == ""
