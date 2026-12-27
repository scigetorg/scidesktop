"""The part of orjson's interface h5grove uses, on the standard library's
json. Added by scidesktop (patch_h5web.py)."""
import datetime
import json
import math

import numpy as np

OPT_SERIALIZE_NUMPY = 16


def dumps(value, default, option=0):
    """The JSON orjson.dumps writes for `value`: compact UTF-8 bytes, with NaN
    and infinity as null. Only the digits of 16- and 32-bit floats in a table
    (compound type) can differ: all of them, because shortening a long table is
    slow."""
    in_table = isinstance(value, (np.ndarray, np.void)) and value.dtype.names

    def plain(item):
        """`item`, which json cannot write itself, as Python values."""
        if isinstance(item, (np.ndarray, np.generic)) and item.dtype.kind in "biuf" and item.dtype.itemsize <= 8:
            if item.dtype.kind == "f" and item.dtype.itemsize < 8 and not in_table:
                # The shortest digits that identify the number: 0.1, not 0.10000000149011612.
                item = item.astype("f4").astype(str).astype(float)
            return item.tolist()
        if isinstance(item, (np.ndarray, np.generic)) and item.dtype.kind == "M":
            return item.astype("datetime64[us]").tolist()
        if isinstance(item, datetime.date):
            return item.isoformat()
        return default(item)

    def finite(item):
        if item is None or isinstance(item, (str, int)):
            return item
        if isinstance(item, float):
            return item if math.isfinite(item) else None
        if isinstance(item, dict):
            return {key: finite(entry) for key, entry in item.items()}
        if isinstance(item, (list, tuple)):
            return [finite(entry) for entry in item]
        return finite(plain(item))

    def write(item):
        return json.dumps(item, default=plain, ensure_ascii=False, allow_nan=False, separators=(",", ":"))

    try:
        text = write(value)
    except ValueError:  # NaN or infinity
        text = write(finite(value))
    return text.encode()
