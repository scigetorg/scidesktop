"""The dermatology-env component, in a session with EESSI mounted.

The dermatology kernel: dermatology imaging, colorimetry (CIELAB/ITA), a
DICOM-VL roundtrip, an OpenSlide tiled-TIFF read, the slide viewer and its
memory limit, OME-TIFF/OME-Zarr bioio
roundtrips and 3D surface mesh analysis. The default python3 kernel stays on
/opt/conda, and Applications includes napari.
"""
from harness.envs import eessi_applications, run_kernels, terminal_launchers_without_disable_server

KERNEL_CODE = """
import math, pathlib, site, sys, tempfile
import numpy as np
import scipy, pandas, matplotlib, seaborn, sklearn, statsmodels, dask, xarray, imageio, tifffile, imagecodecs, zarr, openslide, pydicom, colour, trimesh, ome_zarr, bioio, islide, watermark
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

# 6. Slide viewer: regions equal OpenSlide's, and a read that would fill the
# session's memory is refused with advice.
def write_slide(path, sides):
    tile = np.full((512, 512, 3), [200, 120, 160], dtype=np.uint8)
    tile[:100, :200] = [60, 40, 120]
    with tifffile.TiffWriter(path) as tif:
        for level, side in enumerate(sides):
            tif.write((tile for _ in range((side // 512) ** 2)), shape=(side, side, 3), dtype=np.uint8, tile=(512, 512),
                      photometric="rgb", compression="zlib", subfiletype=int(level > 0))

def refusal(read):
    try:
        read()
    except ValueError as e:
        return str(e)
    raise AssertionError("a read of the whole slide was not refused")

slide_path = str(work / "slide.tif")
write_slide(slide_path, [10240, 2560, 512])
viewer = islide.SlideViewer(slide_path)
osr = openslide.OpenSlide(slide_path)
for level, size in ((0, (700, 300)), (1, (175, 75))):
    crop = viewer.read_crop((1000, 480, 1700, 780), level=level)
    assert crop.size == size, crop.size
    assert np.array_equal(np.asarray(crop), np.asarray(osr.read_region((1000, 480), level, size)))
message = refusal(lambda: viewer.read_crop(viewer.viewport_bbox()))
assert "Read a smaller region or a lower-resolution level" in message, message
assert viewer.read_crop(viewer.viewport_bbox(), level=1).size == (2560, 2560)
viewer.close()
write_slide(work / "flat.tif", [10240])
message = refusal(lambda: islide.SlideViewer(str(work / "flat.tif")))
assert "no smaller overview level" in message, message

print("DERM_OK", dims, round(ita, 1), round(float(mesh.area), 1))
"""


def test_dermatology_kernel(eessi_session):
    out, base = run_kernels(eessi_session, ("dermatology", KERNEL_CODE), ("python3", "import sys; print(sys.executable)"))
    assert "DERM_OK" in out, out
    assert base.startswith("/opt/conda/"), base


def test_eessi_launcher_registers(eessi_session):
    assert "napari" in eessi_applications(eessi_session)


def test_eessi_terminal_launchers_disable_server(eessi_session):
    assert terminal_launchers_without_disable_server(eessi_session) == ""
