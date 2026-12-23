"""The part of orjson's interface terndata.ecoplots uses, on the standard
library's json. Added by scidesktop (patch_ecoplots.py)."""
import json

OPT_SORT_KEYS = 1


def _reject(constant):
    raise ValueError(f"{constant} is not valid JSON")


def loads(data):
    return json.loads(data, parse_constant=_reject)


def dumps(value, option=0):
    """Compact UTF-8 bytes, as orjson.dumps returns."""
    return json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=bool(option & OPT_SORT_KEYS),
    ).encode()
