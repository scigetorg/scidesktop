"""What patch_ecoplots.py replaced, in the installed terndata.ecoplots.
Runs without network: the vocabulary service is a local stand-in, and the
download that importing ecoplots starts goes to a closed port."""
import importlib.util
import json
import math
import os
import sqlite3
import tempfile
import time
from pathlib import Path
from unittest import mock

for name in ("orjson", "diskcache"):
    assert importlib.util.find_spec(name) is None, f"{name} is installed"

os.environ["TERNDATA_ECOPLOTS_API_BASE_URL"] = "http://127.0.0.1:9"

from terndata.ecoplots import EcoPlots
from terndata.ecoplots import _scidesktop_json as fast_json
from terndata.ecoplots import _utils, _vocab_cache
from terndata.ecoplots._config import VOCAB_FACETS
from terndata.ecoplots._scidesktop_cache import Cache

work = Path(tempfile.mkdtemp())

assert fast_json.dumps({"b": "é", "a": [1, 2.5]}, option=fast_json.OPT_SORT_KEYS) == '{"a":[1,2.5],"b":"é"}'.encode()
assert fast_json.loads(b'{"a": null}') == {"a": None}
for bad in (lambda: fast_json.loads("NaN"), lambda: fast_json.dumps(math.nan)):
    try:
        bad()
    except ValueError:
        continue
    raise AssertionError("NaN accepted")

with Cache(work / "cache") as cache:
    assert cache.get("site_id", {}) == {}
    cache.set("site_id", {"A": "uri"}, expire=60)
    cache.set("old", 1, expire=-1)
    assert cache.get("old") is None
    try:
        with cache.transact():
            cache.set("site_id", {})
            raise RuntimeError
    except RuntimeError:
        pass
with Cache(work / "cache") as cache:
    assert cache.get("site_id") == {"A": "uri"}, "rolled back and persisted"


class Response:
    def __init__(self, facet=None):
        self.status_code, self.text, self.facet = 200, "v1", facet
        self.headers = {"X-Index-Version": "v1", "ETag": "e"}

    def raise_for_status(self):
        pass

    def json(self):
        return {self.facet: {"Label": f"https://example.org/{self.facet}"}}


def fake_get(url, **_):
    return Response(None if url.endswith("/cache/version") else url.rsplit("/", 1)[1])


vocab = str(work / "vocab")
with mock.patch.object(_vocab_cache, "CACHE_DIR", vocab), mock.patch.object(_utils, "CACHE_DIR", vocab), \
        mock.patch.object(_vocab_cache.requests, "get", fake_get):
    _vocab_cache.refresh_vocabularies()
    facet = next(iter(VOCAB_FACETS))
    assert _vocab_cache.refresh_vocabularies()[facet] == {"Label": f"https://example.org/{facet}"}
    _vocab_cache.wait_for_vocabularies()
stored = sqlite3.connect(f"{vocab}/scidesktop-labels.sqlite3").execute("SELECT value, expires FROM labels").fetchall()
assert len(stored) == len(VOCAB_FACETS) + 1 and all(json.loads(value) for value, _ in stored), stored
assert any(expires and expires > time.time() for _, expires in stored), stored

project = EcoPlots().save(str(work / "plots.ecoproj"))
assert EcoPlots.load(project)._filters == EcoPlots()._filters
print("ecoplots patch ok")
