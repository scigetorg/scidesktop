"""The microscopy-env component, in a session with EESSI mounted.

The microscopy kernel: bioimaging imports and OME-TIFF, OME-Zarr, HDF5 (h5py)
and MRC2014 (mrcfile) write/read roundtrips via tifffile, zarr, ome-zarr,
scikit-image, h5py, mrcfile and bioio; the CZI, LIF and ND2 readers and the
anybioimage viewer. The default python3 kernel stays on /opt/conda, and
Applications includes napari.
"""
from harness.envs import eessi_applications, run_kernels, terminal_launchers_without_disable_server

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


# The smallest CZI, LIF and ND2 files that hold these two 16-bit channels are
# written here, because no microscope's sample file may be kept in the repository.
READERS_CODE = r"""
import pathlib, struct, tempfile
import numpy as np, czifile, liffile, nd2
from bioio import BioImage

work = pathlib.Path(tempfile.mkdtemp())
vol = (np.arange(2 * 8 * 12, dtype="<u2") * 317 + 7).reshape(2, 8, 12)  # CYX, above 8 bits
C, Y, X = vol.shape


def write_czi(path):
    # ZISRAW segments: file header, one subblock per channel, then the directory.
    def segment(name, data):
        return struct.pack("<16sqq", name, len(data), len(data)) + data

    def entry(c, position):
        dims = b"".join(struct.pack("<4siifi", d, start, size, start, size) for d, start, size in ((b"X", 0, X), (b"Y", 0, Y), (b"C", c, 1)))
        return struct.pack("<2siqiiB5si", b"DV", 1, position, 0, 0, 0, b"", 3) + dims  # pixel type 1: Gray16

    header = 32 + 512
    size = len(segment(b"", bytes(16 + 240 + Y * X * 2)))
    positions = [header + c * size for c in range(C)]
    blocks = b""
    for c, position in enumerate(positions):
        prefix = struct.pack("<iiq", 0, 0, Y * X * 2) + entry(c, position)
        blocks += segment(b"ZISRAWSUBBLOCK", prefix.ljust(256, b"\0") + vol[c].tobytes())
    directory = header + len(blocks)
    entries = b"".join(entry(c, p) for c, p in enumerate(positions))
    guid = bytes(range(16))
    head = struct.pack("<iiii16s16siqqiq", 1, 0, 0, 0, guid, guid, 0, directory, 0, 0, 0).ljust(512, b"\0")
    path.write_bytes(segment(b"ZISRAWFILE", head) + blocks + segment(b"ZISRAWDIRECTORY", struct.pack("<i124x", C) + entries))


def write_lif(path):
    # An XML header in UTF-16, then the named memory block with the pixels.
    channels = "".join(f'<ChannelDescription DataType="0" ChannelTag="0" Resolution="16" NameOfMeasuredQuantity="" Min="0" Max="65535" Unit="" LUTName="Gray" IsLUTInverted="0" BytesInc="{c * Y * X * 2}" BitInc="0"/>' for c in range(C))
    dims = f'<DimensionDescription DimID="1" NumberOfElements="{X}" Origin="0" Length="1e-6" Unit="m" BytesInc="2" BitInc="0"/><DimensionDescription DimID="2" NumberOfElements="{Y}" Origin="0" Length="1e-6" Unit="m" BytesInc="{X * 2}" BitInc="0"/>'
    xml = (
        '<LMSDataContainerHeader Version="2"><Element Name="t" Visibility="1"><Children><Element Name="cells" Visibility="1"><Data><Image>'
        f"<ImageDescription><Channels>{channels}</Channels><Dimensions>{dims}</Dimensions></ImageDescription>"
        f'</Image></Data><Memory Size="{vol.nbytes}" MemoryBlockID="MemBlock_1"/></Element></Children></Element></LMSDataContainerHeader>'
    )
    text, name = xml.encode("utf-16-le"), "MemBlock_1".encode("utf-16-le")
    path.write_bytes(
        struct.pack("<iibi", 0x70, len(text) + 5, 0x2A, len(xml)) + text
        + struct.pack("<iibqbi", 0x70, len(name) + 14, 0x2A, vol.nbytes, 0x2A, len(name) // 2) + name + vol.tobytes()
    )


def write_nd2(path):
    # Version 2 chunks: signature, attributes in XML, one interleaved frame, chunk map.
    def xml(values):
        def node(key, value):
            if isinstance(value, dict):
                return f'<{key} runtype="CLxListVariant">' + "".join(node(*kv) for kv in value.items()) + f"</{key}>"
            kind = {str: "CLxStringW", int: "lx_uint32", float: "double"}[type(value)]
            return f'<{key} runtype="{kind}" value="{value}"/>'
        return ('<?xml version="1.0" encoding="UTF-8"?><variant version="1.0">' + node("no_name", values) + "</variant>").encode()

    attributes = dict(uiWidth=X, uiWidthBytes=X * C * 2, uiHeight=Y, uiComp=C, uiBpcInMemory=16, uiBpcSignificant=16, uiSequenceCount=1)
    planes = {f"a{c}": dict(uiCompCount=1, uiSampleIndex=c, sDescription=f"ch{c}", pFluorescentProbe=dict(m_sName="dye")) for c in range(C)}
    metadata = dict(bCalibrated=1, dCalibration=0.5, sPicturePlanes=dict(uiCount=C, sPlaneNew=planes))
    out, table = b"", b""

    def chunk(name, data):
        return struct.pack("<IIQ", 0x0ABECEDA, len(name), len(data)) + name + data

    out += chunk(b"ND2 FILE SIGNATURE CHUNK NAME01!", b"Ver2.1".ljust(64, b"\0"))
    for name, data in ((b"ImageAttributes!", xml(attributes)), (b"ImageMetadataSeq|0!", xml(metadata)), (b"ImageDataSeq|0!", bytes(8) + np.moveaxis(vol, 0, -1).tobytes())):
        table += name + struct.pack("<QQ", len(out), len(data))
        # Pixels start 4096 bytes into an image chunk, after an 8-byte time stamp.
        out += chunk(name.ljust(4072, b"\0") if name.startswith(b"ImageDataSeq") else name, data)
    end = b"ND2 CHUNK MAP SIGNATURE 0000001!" + struct.pack("<Q", len(out))
    path.write_bytes(out + chunk(b"ND2 FILEMAP SIGNATURE NAME 0001!", table + end))


for write, name in ((write_czi, "cells.czi"), (write_lif, "cells.lif"), (write_nd2, "cells.nd2")):
    write(work / name)

for name, read in (("cells.czi", czifile.imread), ("cells.lif", liffile.imread), ("cells.nd2", nd2.imread)):
    got = np.squeeze(read(work / name))
    assert got.dtype == np.uint16 and np.array_equal(got, vol), (name, got.dtype, got.shape)
for name in ("cells.lif", "cells.nd2"):  # bioio finds its plugins by itself
    got = BioImage(work / name).get_image_data("CYX")
    assert np.array_equal(got, vol), (name, got.shape)

# What the browser sends when a rectangle is drawn becomes a table row.
from anybioimage import BioImageViewer
viewer = BioImageViewer()
viewer.set_image(BioImage(work / "cells.lif"))
viewer.add_mask((vol[0] > 1000).astype(np.uint8), name="cells")
box = dict(id="roi_1", x=2, y=1, width=5, height=4, t=0, z=0)
viewer._handle_msg({"content": {"data": {"method": "update", "state": {"_rois_data": [box]}, "buffer_paths": []}}, "buffers": []})
assert viewer.rois_df.to_dict("records") == [box], viewer.rois_df
print("READERS_OK", len(viewer.rois_df))
"""


HDF5_MRC_CODE = """
import pathlib, tempfile
import h5py
import mrcfile
import numpy as np

work = pathlib.Path(tempfile.mkdtemp())

# HDF5 chunked dataset write/read roundtrip with attributes
vol = np.arange(4 * 16 * 16, dtype=np.float32).reshape(4, 16, 16)
h5_path = work / "volume.h5"
with h5py.File(h5_path, "w") as f:
    ds = f.create_dataset("raw/volume", data=vol, chunks=(2, 8, 8), compression="gzip")
    ds.attrs["voxel_size_nm"] = (10.0, 4.0, 4.0)
with h5py.File(h5_path, "r") as f:
    got_h5 = f["raw/volume"][:]
    assert f["raw/volume"].chunks == (2, 8, 8), f["raw/volume"].chunks
    assert np.allclose(f["raw/volume"].attrs["voxel_size_nm"], (10.0, 4.0, 4.0))
    assert got_h5.dtype == vol.dtype and np.array_equal(got_h5, vol), (got_h5.dtype, got_h5.shape)

# MRC2014 3D cryo-EM/tomography volume write/read + mmap roundtrip
mrc_path = work / "tomo.mrc"
with mrcfile.new(mrc_path, overwrite=True) as mrc:
    mrc.set_data(vol)
    mrc.voxel_size = (4.0, 4.0, 10.0)
    mrc.update_header_stats()
with mrcfile.open(mrc_path, mode="r") as mrc:
    assert mrc.is_volume(), "expected 3D MRC volume"
    assert mrc.data.dtype == vol.dtype and np.array_equal(mrc.data, vol), (mrc.data.dtype, mrc.data.shape)
    assert np.isclose(mrc.voxel_size.x, 4.0) and np.isclose(mrc.voxel_size.z, 10.0), mrc.voxel_size
with mrcfile.mmap(mrc_path, mode="r") as mrc:
    assert isinstance(mrc.data, np.memmap), type(mrc.data)
    assert np.array_equal(mrc.data, vol)
print("HDF5_MRC_OK", h5py.__version__, mrcfile.__version__)
"""


def test_microscopy_kernel(eessi_session):
    out, base = run_kernels(eessi_session, ("microscopy", KERNEL_CODE), ("python3", "import sys; print(sys.executable)"))
    assert "MICRO_OK" in out, out
    assert base.startswith("/opt/conda/"), base


def test_hdf5_and_mrc_roundtrip(eessi_session):
    """h5py chunked HDF5 and mrcfile MRC2014 3D volume (+ mmap) roundtrips work in the microscopy kernel."""
    (out,) = run_kernels(eessi_session, ("microscopy", HDF5_MRC_CODE))
    assert "HDF5_MRC_OK" in out, out


def test_vendor_files_and_viewer(eessi_session):
    """CZI, LIF and ND2 pixels come back unchanged, and a region drawn in anybioimage reaches Python."""
    (out,) = run_kernels(eessi_session, ("microscopy", READERS_CODE))
    assert "READERS_OK 1" in out, out


def test_eessi_launcher_registers(eessi_session):
    assert "napari" in eessi_applications(eessi_session)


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
