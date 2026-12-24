"""Run inside the image by test_jupyterlab_neuroglancer.py: writes small TIFF
files and compares the tiles jupyterlab_neuroglancer.tiff makes of them with
the pixels written. Then files that are broken or hostile, which must be
refused with a reason."""
import os
import shutil
import struct
import sys
import tempfile
import zlib
from unittest.mock import patch

sys.path.append("/opt/jupyterlab-neuroglancer/lib")
import imagecodecs
import numpy as np
import tifffile
from jupyterlab_neuroglancer import tiff

os.chdir(tempfile.mkdtemp())
rng = np.random.default_rng(0)
opened = []
sys.addaudithook(lambda event, args: opened.append(str(args[0])) if event == "open" else None)


def check(passed, message):
    if not passed:
        sys.exit(f"FAIL {message}")
    print("ok", message)


def read(path, level=0):
    """The whole level, put together from its tiles."""
    lv = tiff.open_image(path).levels[level]
    out = np.zeros((*lv.frames, lv.height, lv.width, lv.channels), lv.dtype)
    for index in np.ndindex(*lv.grid):
        *frame, y, x = index[: len(lv.frames) + 2]
        tile = np.frombuffer(lv.tile(list(index)), lv.dtype).reshape(*lv.side, lv.channels)
        part = out[(*frame, slice(y * lv.side[0], (y + 1) * lv.side[0]), slice(x * lv.side[1], (x + 1) * lv.side[1]))]
        part[:] = tile[: part.shape[0], : part.shape[1]]
    return out.reshape(lv.shape)


def same(name, pixels, expected=None, **options):
    tifffile.imwrite(name, pixels, **options)
    check((read(name) == (pixels if expected is None else expected)).all(), f"{name}: every pixel is right")


def refused(name, reason):
    try:
        tiff.respond(name, "zarr.json")
    except tiff.Unreadable as error:
        check(reason in str(error), f"{name}: refused, {error}")
    else:
        check(False, f"{name}: refused")


stack = rng.integers(0, 60000, (2, 3, 2, 70, 600), "u2")
same("stack.ome.tif", stack, metadata={"axes": "TZCYX", "PhysicalSizeX": 0.1, "PhysicalSizeXUnit": "µm"})
view = tiff.open_image("stack.ome.tif").metadata()["attributes"]
check(view["scidesktop"]["micrometers"] == [None, None, None, 0.1, 0.1] and len(view["omero"]["channels"]) == 2,
      "pixel size and one entry per channel")
same("lzw.tif", stack[0, 0, 0], compression="lzw", predictor=True, byteorder=">", rowsperstrip=8)
same("bigtile.tif", rng.integers(0, 255, (1100, 1300), "u1"), compression="zlib", tile=(2048, 2048))
rgb = rng.integers(0, 255, (3, 70, 600), "u1")
same("planar.tif", rgb, np.moveaxis(rgb, 0, -1), photometric="rgb", planarconfig="separate")
with tifffile.TiffWriter("slide.tif") as out:
    slide = rng.integers(0, 255, (1024, 768, 3), "u1")
    out.write(slide, subifds=1, tile=(256, 256), compression="jpeg", photometric="rgb")
    out.write(slide[::4, ::4], subfiletype=1, tile=(256, 256), compression="jpeg", photometric="rgb")
for level in (0, 1):
    check((read("slide.tif", level) == tifffile.imread("slide.tif", level=level)).all(), f"slide.tif: level {level}")
check(tiff.open_image("slide.tif").levels[0].rgb, "slide.tif is a colour image")

# A flat plane has no small image to request when zoomed out. The two
# resolutions must cover the same area, including at odd-sized edges.
pixels = rng.integers(0, 65535, (1031, 4101), "u2")
for name, options in [("raw.tiff", {}), ("strips.tif", dict(rowsperstrip=17, compression="zlib")),
                      ("tiles.tif", dict(tile=(256, 256), compression="zlib"))]:
    tifffile.imwrite(name, pixels, **options)
    image = tiff.open_image(name)
    check(len(image.levels) > 1, f"{name}: a flat image has a reduced view")
    preview = read(name, len(image.levels) - 1)
    y, x = [((np.arange(n) + 0.5) * full / n).astype(int) for n, full in zip(preview.shape, pixels.shape)]
    check(np.array_equal(preview, pixels[np.ix_(y, x)]), f"{name}: preview samples the right pixels")
    check(np.array_equal(read(name), pixels), f"{name}: original pixels at full resolution")

# A reduced view changes only the spatial grid of each plane.
planes = rng.integers(0, 65535, (4, 16, 4096), "u2")
tifffile.imwrite("calibrated.tif", planes, imagej=True, resolution=(10, 10),
                 metadata={"axes": "ZYX", "unit": "mm", "spacing": 0.2})
view = tiff.open_image("calibrated.tif").metadata()["attributes"]["scidesktop"]
check(view["micrometers"] == [200, 100, 100], "ImageJ spacing in micrometres")
check(np.array_equal(read("calibrated.tif", 1), planes[:, 1::2, 1::2]), "every slice keeps its own preview")

# Use a distinct stored overview so a sample from the base page cannot pass.
colour = rng.integers(0, 256, (32, 4096, 3), "u1")
with tifffile.TiffWriter("pyramid.tif") as out:
    out.write(np.zeros((64, 8192, 3), "u1"), photometric="rgb", subifds=1)
    out.write(colour, photometric="rgb", tile=(1024, 1024), compression="zlib", subfiletype=1)
tifffile.imwrite("tall.tif", planes[0, 0, :, None], tile=(256, 256), compression="zlib")
for name, level, expected in [("pyramid.tif", 2, colour[1::2, 1::2]), ("tall.tif", 1, planes[0, 0, 1::2, None])]:
    tiff.open_image(name)  # The opening check reads a stored tile.
    before = tiff.BLOCKS.total
    check(np.array_equal(read(name, level), expected), f"{name}: samples the smallest stored level")
    check(tiff.BLOCKS.total == before, f"{name}: the preview does not fill the block cache")

# Samples in a single overview tile can be megabytes apart on disk.
tifffile.imwrite("wide.tif", shape=(2, 2**22), dtype="uint16")
wide = tiff.open_image("wide.tif")
with patch.object(wide, "read", wraps=wide.read) as reads:
    wide.levels[-1].tile([0, 0])
    check(max(call.args[1] for call in reads.call_args_list) <= 1 << 20, "wide.tif: bounded reads for the overview")

# Decoded tiles outlive the image they came from. After other files have pushed
# it out and it is opened again, each level must still get its own.
with tifffile.TiffWriter("levels.tif") as out:
    for number, side in enumerate((1024, 512, 256)):
        out.write(np.full((side, side), number + 1, "u1"), tile=(256, 256), compression="zlib",
                  subifds=0 if number else 2, subfiletype=int(number > 0))
for number in range(9):
    shutil.copy("levels.tif", f"other{number}.tif")
wrong = 0
for _ in range(40):
    wrong += sum((read("levels.tif", level) != level + 1).any() for level in range(3))
    for number in range(9):
        tiff.open_image(f"other{number}.tif")
check(not wrong, "levels.tif: every level keeps its own tiles when opened again")


def hostile(name, compression, data, width=64, height=64, offset=8, description=b"\0" * 4):
    """A TIFF file of one 8-bit strip that says what we want it to."""
    end = 8 + len(data)
    tags = [(256, 4, 1, width), (257, 4, 1, height), (258, 3, 1, 8), (259, 3, 1, compression), (262, 3, 1, 1),
            (270, 2, len(description), end), (273, 4, 1, offset), (277, 3, 1, 1), (278, 4, 1, height),
            (279, 4, 1, len(data))]
    with open(name, "wb") as file:
        file.write(b"II*\0" + struct.pack("<I", end + len(description)) + data + description)
        file.write(struct.pack("<H", len(tags)) + b"".join(struct.pack("<HHII", *tag) for tag in tags) + bytes(4))


hostile("cut.tif", 1, bytes(4096), offset=5000)
refused("cut.tif", "incomplete")
hostile("huge.tif", 8, zlib.compress(bytes(100)), 2**31 - 1, 2**31 - 1)
refused("huge.tif", "blocks of")
hostile("damaged.tif", 8, b"not zlib data")
refused("damaged.tif", "cannot be read")
hostile("bomb.tif", 8, zlib.compress(bytes(1 << 26)))
refused("bomb.tif", "cannot be read")
jpeg = bytearray(imagecodecs.jpeg_encode(np.zeros((64, 64), "u1")))
at = jpeg.index(b"\xff\xc0") + 5
jpeg[at : at + 4] = struct.pack(">HH", 65000, 65000)
hostile("jpeg.tif", 7, bytes(jpeg))
refused("jpeg.tif", "false size")

# An OME-TIFF can name other files. They are never opened.
hostile("other.tif", 1, bytes(4096))
own, other = "urn:uuid:" + "a" * 8 + "-0000-0000-0000-" + "0" * 12, "urn:uuid:" + "b" * 8 + "-0000-0000-0000-" + "0" * 12
hostile("set.ome.tif", 1, bytes(4096), description=f"""<?xml version="1.0"?>
<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06" UUID="{own}"><Image ID="Image:0"><Pixels ID="Pixels:0"
DimensionOrder="XYZCT" Type="uint8" SizeX="64" SizeY="64" SizeZ="2" SizeC="1" SizeT="1"><Channel ID="Channel:0:0"/>
<TiffData FirstZ="0" IFD="0" PlaneCount="1"><UUID FileName="set.ome.tif">{own}</UUID></TiffData>
<TiffData FirstZ="1" IFD="0" PlaneCount="1"><UUID FileName="other.tif">{other}</UUID></TiffData>
</Pixels></Image></OME>""".encode() + b"\0")
opened.clear()
refused("set.ome.tif", "set of files")
check(not [name for name in opened if "other" in name], "the other file was not opened")
