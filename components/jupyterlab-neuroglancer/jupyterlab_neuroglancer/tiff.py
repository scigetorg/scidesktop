"""TIFF images as OME-Zarr 0.5, the form Neuroglancer reads.

Neuroglancer cannot read TIFF. `TiffImage` answers for the files an OME-Zarr
folder would hold (`zarr.json`, `0/zarr.json`, `0/c/0/1/2`...) and decodes only
the tiles asked for. tifffile finds the pages and decodes their strips and
tiles; this module checks them, because the file may be broken or hostile.
"""

import copy
import io
import itertools
import json
import os
import re
import struct
import threading
from collections import OrderedDict
from concurrent.futures import Future

import numpy as np
import tifffile

TILE = 512  # side of the tiles served when the file's own are not usable
MAX_BLOCK = 256 << 20  # largest strip or tile decoded, in bytes
CACHE = 256 << 20  # decoded strips and tiles kept, in bytes
MAX_PAGES = 100_000
# Codecs whose output size is known before they run (see _check_size).
CODECS = {1, 5, 7, 8, 32773, 32946, 33003, 33004, 33005, 34712, 50000}
COLORS = ["00FF00", "FF00FF", "00FFFF", "FFFF00", "FF0000", "0000FF"]
UNITS = {"micrometer": 1, "nanometer": 1e-3, "millimeter": 1e3, "centimeter": 1e4, "meter": 1e6, "inch": 25400}


class Unreadable(Exception):
    """Why an image cannot be shown, in words for the user."""


class OnceCache:
    """The most recent results up to a total size. Requests for a result that
    is being computed wait for it instead of computing it again."""

    def __init__(self, limit, size):
        self.limit, self.size, self.total = limit, size, 0
        self.lock, self.items = threading.Lock(), OrderedDict()

    def get(self, key, make):
        with self.lock:
            future = self.items.get(key)
            if mine := future is None:
                future = self.items[key] = Future()
            self.items.move_to_end(key)
        if mine:
            try:
                future.set_result(make())
            except BaseException as error:
                with self.lock:
                    del self.items[key]
                future.set_exception(error)
            else:
                with self.lock:
                    self.total += self.size(future.result())
                    while self.total > self.limit:
                        old = next((k for k, f in self.items.items() if f.done() and k != key), None)
                        if old is None:
                            break
                        self.total -= self.size(self.items.pop(old).result())
        return future.result()


IMAGES = OnceCache(8, lambda image: 1)
BLOCKS = OnceCache(CACHE, lambda block: block.nbytes)


def open_image(path):
    """The image in the file at `path`, opened once until the file changes."""
    stat = os.stat(path)
    key = (path, stat.st_ino, stat.st_mtime_ns, stat.st_size)
    return IMAGES.get(key, lambda: TiffImage(path, key))


class TiffImage:
    def __init__(self, path, key):
        self.key, self.lock = key, threading.Lock()
        self.file = open(path, "rb", buffering=0)
        self.size = os.fstat(self.file.fileno()).st_size
        # OwnFile: tifffile must not open the other files an image can name.
        tif = tifffile.TiffFile(OwnFile(self.file), name=os.path.basename(path), _multifile=False)
        if len(tif.pages) > MAX_PAGES:
            raise Unreadable(f"It has more than {MAX_PAGES} pages.")
        if not tif.series:
            raise Unreadable("It holds no image, or the file is incomplete.")
        self.series = max(tif.series, key=lambda series: series.size)
        if (tif.is_ome or tif.is_imagej) and self.series.kind == "generic":
            raise Unreadable("Its description does not match the images in it: "
                             "the file is incomplete, or one of a set of files that belong together.")
        self.levels = [Level(self, number, series) for number, series in enumerate(self.series.levels)]
        # A file that is cut short or damaged fails here, with a message.
        self.smallest = self.levels[-1]
        self.smallest.tile([n // 2 for n in self.smallest.grid])
        # Fitting a flat TIFF to the window would fetch every full-size tile.
        # Extend the stored pyramid without materialising any of its planes.
        level = self.smallest
        while max(level.height, level.width) > 2048:
            level = level.reduced()
            self.levels.append(level)

    def read(self, offset, count):
        data = os.pread(self.file.fileno(), count, offset)
        if len(data) != count:
            raise Unreadable("The file is incomplete: image data is missing.")
        return data

    def metadata(self):
        base = self.levels[0]
        size = {axis: self._micrometers(axis) for axis in base.axes}
        size["X"], size["Y"] = size["X"] or size["Y"], size["Y"] or size["X"]
        scale = [size[axis] for axis in base.axes]
        axes = [
            {"name": name, "type": {"c": "channel", "s": "channel", "t": "time"}.get(name[0], "space")}
            | ({"unit": "micrometer"} if known else {})
            for name, known in zip(base.names, scale)
        ]
        datasets = []
        for number, level in enumerate(self.levels):
            # OME-Zarr places the centre of a voxel: half a voxel puts the
            # corner of every level at 0.
            zoom = [a / b for a, b in zip(base.shape, level.shape)]
            step = [z * (s or 1.0) for z, s in zip(zoom, scale)]
            shift = [n / 2 for n in step]
            datasets.append({"path": str(number), "coordinateTransformations": [
                {"type": "scale", "scale": step}, {"type": "translation", "translation": shift}]})
        ome = {"version": "0.5", "multiscales": [{"name": "", "axes": axes, "datasets": datasets}]}
        channels = [] if base.rgb else self._channels()
        view = {"axes": base.names, "shape": base.shape, "micrometers": scale, "rgb": base.rgb}
        return {"zarr_format": 3, "node_type": "group", "attributes": {"ome": ome, "omero": {"channels": channels}, "scidesktop": view}}

    def _channels(self):
        """A colour and a contrast range for each channel, from the middle of
        the smallest level. Left to itself Neuroglancer shows either the range
        of the data or that of the data type, depending on what loads first."""
        level = self.smallest
        channel = next((level.axes.index(axis) for axis in "CS" if axis in level.axes), None)
        count = 1 if channel is None else level.shape[channel]
        if count > 32:
            return []
        colors = itertools.cycle(COLORS) if count > 1 else ["FFFFFF"]
        channels = []
        for number, color in zip(range(count), colors):
            index = [n // 2 for n in level.grid]
            if channel is not None and channel < len(level.frames):
                index[channel] = number
            data = np.frombuffer(level.tile(index) or b"", level.dtype).reshape(-1, level.channels)
            data = data[:, number if channel is not None and channel >= len(level.frames) else 0]
            data = data[np.isfinite(data) & (data != 0)]
            low, start, end, high = np.percentile(data, (0, 0.5, 99.8, 100)).tolist() if data.size else (0, 0, 1, 1)
            if end <= start:
                start, high = min(start, 0), max(high, 1)
                end = high
            channels.append({"active": True, "label": f"channel {number + 1}", "color": color,
                             "window": {"min": min(low, 0), "max": high, "start": start, "end": end}})
        return channels

    def _micrometers(self, axis):
        unit = UNITS.get(self.series.coord_units.get(axis))
        size = self.series.coord_scales.get(axis)
        return size * unit if axis in "XYZ" and unit and size and 0 < size * unit < 1e9 else None


class OwnFile(io.BufferedReader):
    """An open file without the descriptor by which tifffile recognizes a file
    on disk, so it does not look for others beside it."""

    def fileno(self):
        raise OSError("not a file on disk")


class Level:
    """One resolution of the image: an array cut into tiles."""

    def __init__(self, image, number, series):
        self.image, self.number, self.series, self.page = image, number, series, series.keyframe
        page = self.page
        planes, depth, self.height, self.width, self.samples = page.shaped
        self.channels = planes * self.samples
        if page.dtype is None or not series.size:
            raise Unreadable("It holds no image, or the file is incomplete.")
        if depth > 1:
            raise Unreadable("Its tiles are three-dimensional.")
        if page.compression not in CODECS:
            raise Unreadable(f"Its compression ({getattr(page.compression, 'name', page.compression)}) is not supported.")
        # The page is the last axes of the series; the others count pages.
        axes, shape = series.axes, series.shape
        split = next((i for i in range(len(shape)) if np.prod(shape[i:], dtype=object) == page.size), None)
        if split is None or not {"Y", "X"} <= set(axes[split:]):
            raise Unreadable(f"Its layout ({axes}) is not supported.")
        frames = [(axis, n) for axis, n in zip(axes[:split], shape[:split]) if n > 1]
        self.frames = [n for _, n in frames]
        self.rgb = self.channels in (3, 4) and page.photometric in (2, 6) and page.dtype.kind == "u"
        self.axes = [axis for axis, _ in frames] + ["Y", "X"] + ["S"] * (self.channels > 1)
        self.names = [f"{axis.lower()}{i or ''}" for axis, i in
                      ((axis, self.axes[:n].count(axis)) for n, axis in enumerate(self.axes))]

        self.block = (page.tilelength, page.tilewidth) if page.is_tiled else (min(page.rowsperstrip, self.height), self.width)
        self.cache_blocks = True
        self.blocks = [-(-n // b) for n, b in zip((self.height, self.width), self.block)]
        # The file's own tiles where they are handy, else square ones.
        self.side = self.block if page.is_tiled and all(128 <= b <= 1024 for b in self.block) else (TILE, TILE)
        self.stored = page.dtype.newbyteorder(page.parent.byteorder)
        kind, bits = page.dtype.kind, page.dtype.itemsize * 8
        if kind == "b":
            self.dtype = np.dtype("uint8")
        elif kind == "f" or (kind == "i" and bits == 64):
            self.dtype = np.dtype("float32")
        elif kind in "ui":
            self.dtype = page.dtype.newbyteorder("=")
        else:
            raise Unreadable(f"Its values ({page.dtype}) are not supported.")
        # One run of uncompressed data for the whole series, or for each page.
        self.run = bool(page.is_contiguous) and series.dataoffset is not None
        self.pages = [page] if self.run else [p for p in series if p is not None]
        self.raw = self.run or bool(page.is_contiguous) and all(
            a + n == b for p in self.pages for a, n, b in zip(p.dataoffsets, p.databytecounts, p.dataoffsets[1:]))
        if not self.raw and self._block_bytes() > MAX_BLOCK:
            raise Unreadable(f"It is stored in blocks of {self._block_bytes() >> 20} MB. Save it in tiles to view it here.")
        page.decode  # noqa: B018 - tifffile builds the decoder once, not thread-safe
        self._check_data()

    def _block_bytes(self):
        return self.block[0] * self.block[1] * self.samples * max(1, self.page.dtype.itemsize)

    @property
    def shape(self):
        return [*self.frames, self.height, self.width] + [self.channels] * (self.channels > 1)

    @property
    def grid(self):
        return [*self.frames, -(-self.height // self.side[0]), -(-self.width // self.side[1])] + [1] * (self.channels > 1)

    def reduced(self):
        """One more zoom level, sharing the page and decoded blocks of the
        smallest stored level. Only the output grid changes."""
        level = copy.copy(self)
        level.height, level.width = (self.height + 1) // 2, (self.width + 1) // 2
        level.side = (TILE, TILE)
        # A full tile at half resolution spans 2 * TILE source pixels per side.
        # Keep strips and oversized tiles that adjacent requests can reuse.
        level.cache_blocks = not self.page.is_tiled or max(self.block) > 2 * TILE
        return level

    def _check_data(self):
        """Every strip and tile the file lists must lie inside the file."""
        needed = self.blocks[0] * self.blocks[1] * (self.channels // self.samples)
        for page in self.pages:
            offsets, counts = page.dataoffsets, page.databytecounts
            if self.raw and offsets:
                end = offsets[0] + page.nbytes * (int(np.prod(self.frames, dtype=object)) if self.run else 1)
            else:
                end = max((a + n for a, n in zip(offsets, counts)), default=0)
            # Some scanners leave out the last row of tiles.
            if end > self.image.size or len(offsets) < needed - self.blocks[1] or len(counts) < len(offsets):
                raise Unreadable("The file is incomplete: image data is missing.")

    def metadata(self):
        chunk = [1] * len(self.frames) + list(self.side) + [self.channels] * (self.channels > 1)
        codec = {"name": "bytes"} | ({"configuration": {"endian": "little"}} if self.dtype.itemsize > 1 else {})
        return {"zarr_format": 3, "node_type": "array", "shape": self.shape, "data_type": self.dtype.name,
                "chunk_grid": {"name": "regular", "configuration": {"chunk_shape": chunk}},
                "chunk_key_encoding": {"name": "default", "configuration": {"separator": "/"}},
                "fill_value": 0, "codecs": [codec], "dimension_names": self.names, "attributes": {}}

    def tile(self, index):
        """The bytes of one tile, or None where the image has none."""
        if len(index) != len(self.grid) or any(i >= n for i, n in zip(index, self.grid)):
            return None
        *frame, row, column = index[: len(self.frames) + 2]
        number = int(np.ravel_multi_index(frame, self.frames)) if frame else 0
        with self.image.lock:  # tifffile reads pages when they are first used
            page = self.series[0 if self.run else number]
        if page is None:
            return None
        top, left = row * self.side[0], column * self.side[1]
        bottom, right = min(top + self.side[0], self.height), min(left + self.side[1], self.width)
        # Sample at pixel centres in the stored page, even for odd-sized
        # levels. Only the row and column indices of this tile are needed.
        height, width = self.page.shaped[2:4]
        rows = (2 * np.arange(top, bottom) + 1) * height // (2 * self.height)
        cols = (2 * np.arange(left, right) + 1) * width // (2 * self.width)
        tile = np.zeros((*self.side, self.channels), self.dtype)
        for plane in range(self.channels // self.samples):
            target = tile[..., plane * self.samples : (plane + 1) * self.samples]
            if self.raw:
                self._copy_raw(page, number, plane, rows, cols, target)
                continue
            high, wide = self.block
            for y, x in itertools.product(np.unique(rows // high), np.unique(cols // wide)):
                y, x = int(y), int(x)
                segment = (plane * self.blocks[0] + y) * self.blocks[1] + x
                block = self._block(page, number, segment)
                if block is None:
                    continue
                dy = slice(*rows.searchsorted([y * high, (y + 1) * high]))
                dx = slice(*cols.searchsorted([x * wide, (x + 1) * wide]))
                target[dy, dx] = block[np.ix_(rows[dy] - y * high, cols[dx] - x * wide)]
        if self.page.dtype.kind == "b":
            tile *= 255
        return tile.tobytes()

    def _copy_raw(self, page, number, plane, rows, cols, target):
        """Uncompressed data is read row by row, whatever the size of its strips."""
        height, width = self.page.shaped[2:4]
        pixel = self.samples * self.stored.itemsize
        start = page.dataoffsets[0] + plane * height * width * pixel
        if self.run:
            start += number * page.nbytes
        left, right = int(cols[0]), int(cols[-1]) + 1
        # Distant samples on a very wide slide must not become one giant read.
        if (right - left) * pixel > 1 << 20 and len(cols) > 1:
            mid = len(cols) // 2
            self._copy_raw(page, number, plane, rows, cols[:mid], target[:, :mid])
            self._copy_raw(page, number, plane, rows, cols[mid:], target[:, mid:])
            return
        select = slice(None) if right - left == len(cols) else cols - left
        for dest, y in enumerate(rows):
            row = self.image.read(start + (int(y) * width + left) * pixel, (right - left) * pixel)
            target[dest, :len(cols)] = np.frombuffer(row, self.stored).reshape(-1, self.samples)[select]

    def _block(self, page, number, segment):
        if segment >= len(page.dataoffsets) or not page.dataoffsets[segment] or not page.databytecounts[segment]:
            return None

        def decode():
            data = self.image.read(page.dataoffsets[segment], page.databytecounts[segment])
            self._check_size(data)
            tables = {"jpegtables": page.jpegtables, "jpegheader": self.page.jpegheader}
            return self.page.decode(data, segment, **tables)[0][0]

        if not self.cache_blocks:
            return decode()
        return BLOCKS.get((self.image.key, self.number, number, segment), decode)

    def _check_size(self, data):
        """JPEG and JPEG 2000 data state their own size, which in a hostile
        file is far larger than the tile they are in."""
        if self.page.compression == 7:
            sizes = jpeg_sizes((self.page.jpegheader or b"") + data)
        elif self.page.compression in (33003, 33004, 33005, 34712):
            sizes = [(w * h * n) for m in re.finditer(rb"\xff\x4f\xff\x51.{4}(.{8}).{24}(..)", data, re.S)
                     for w, h, n in [struct.unpack(">IIH", m[1] + m[2])]]
        else:
            return
        if not sizes or max(sizes) > 4 * self.block[0] * self.block[1] * self.samples:
            raise Unreadable("A tile in it states a false size.")


def jpeg_sizes(data):
    """The sizes in a JPEG stream's frame headers, up to its first scan."""
    sizes, at = [], 2
    while data[at : at + 1] == b"\xff" and (marker := data[at + 1 : at + 2]) not in (b"", b"\xda"):
        if marker in b"\xc0\xc1\xc2\xc3\xc5\xc6\xc7\xc9\xca\xcb\xcd\xce\xcf":
            height, width, samples = struct.unpack_from(">HHB", data, at + 5)
            sizes.append(height * width * samples)
        at += 2 + int.from_bytes(data[at + 2 : at + 4], "big")
    return sizes


def respond(path, key):
    """What the OME-Zarr folder of the TIFF at `path` holds at `key`: bytes,
    None if nothing. Raises Unreadable."""
    try:
        image = open_image(path)
        if key == "zarr.json":
            return json.dumps(image.metadata()).encode()
        number, _, rest = key.partition("/")
        level = image.levels[int(number)] if int(number) < len(image.levels) else None
        if level is None:
            return None
        if rest == "zarr.json":
            return json.dumps(level.metadata()).encode()
        return level.tile([int(i) for i in rest.split("/")[1:]])
    except Unreadable:
        raise
    except Exception as error:  # tifffile and its codecs raise many kinds
        raise Unreadable(f"It cannot be read as a TIFF image ({str(error)[:200] or type(error).__name__}).") from error
