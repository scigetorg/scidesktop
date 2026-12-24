#!/usr/bin/env python3
"""Keep jupyter-islide from filling the memory of the session.

    patch_islide.py <the installed islide folder>

jupyter-islide 0.7.7 reads any region it is asked for, at 4 bytes a pixel:
read_crop(viewport_bbox()) on a zoomed-out view asks for the whole slide at
full size, and opening a slide without a small overview level does the same.
The kernel is then killed without a message. Its read_crop() also takes a
lower level but keeps the full-size width and height, so that a lower level
saves nothing.

This refuses a read above MAX_READ_PIXELS with a message, before anything is
allocated, and gives read_crop() the size at the level it reads. The build
stops if upstream changes the text this replaces.
"""
import sys
from pathlib import Path

BACKEND = [
    ("\nclass OpenSlideBackend:\n", '''
#: The largest region one read may return: 400 MB, twice that while it is converted.
MAX_READ_PIXELS = 100_000_000


def _check_read_size(size, advice: str) -> None:
    w, h = (int(v) for v in size)
    if w * h > MAX_READ_PIXELS:
        raise ValueError(
            f"this would read {w:,} x {h:,} pixels ({w * h * 4 / 1e9:.1f} GB of memory); "
            f"the limit is {MAX_READ_PIXELS:,} pixels. {advice}"
        )


class OpenSlideBackend:
'''),
    ("        return self._os.read_region(tuple(location), int(level), tuple(size))\n",
     '''        _check_read_size(size, "Read a smaller region or a lower-resolution level, "
                         "for example read_crop(bbox, level=1).")
        return self._os.read_region(tuple(location), int(level), tuple(size))
'''),
    ("        return self._os.get_thumbnail(tuple(size))\n",
     '''        # get_thumbnail() reads the whole of this level.
        need = max(d / s for d, s in zip(self.meta.dimensions, size))
        level = max((i for i, ds in enumerate(self.meta.level_downsamples) if ds <= need), default=0)
        _check_read_size(self.meta.level_dimensions[level], "The slide has no smaller overview level: "
                         "convert it to a pyramidal image, for example in QuPath.")
        return self._os.get_thumbnail(tuple(size))
'''),
]
WIDGET = [
    ("        return self.backend.read_region((x0, y0), level, (x1 - x0, y1 - y0))\n",
     '''        ds = self._meta.level_downsamples[level]
        return self.backend.read_region(
            (x0, y0), level, (max(1, round((x1 - x0) / ds)), max(1, round((y1 - y0) / ds)))
        )
'''),
]


def edit(path, edits):
    text = path.read_text(encoding="utf-8")
    for old, new in edits:
        if text.count(old) != 1:
            raise SystemExit(f"patch_islide: expected {old!r} once in {path}, found {text.count(old)}")
        text = text.replace(old, new)
    path.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    edit(Path(sys.argv[1]) / "backend.py", BACKEND)
    edit(Path(sys.argv[1]) / "widget.py", WIDGET)
