#!/usr/bin/env python3
"""Checks a JupyterLab file viewer the way JupyterLab reaches it: through the
notebook server, under a nested URL. Called by the viewer components' build
tests (components/viewer-test) and image tests (test/harness/viewer.py).

    viewer-check.py <base url> <token> <component, one of EXTENSIONS below>

Standard library only, but for the HDF5 viewer's sample file, which its own
h5py writes. It checks what JupyterLab needs to open a file in the viewer: the
extension is offered to the page, its code and the viewer's own files are
served, and a sample file saved in the home comes back byte for byte, behind
the login, from the address the viewer downloads it from. (NiiVue's server
extension serves its packaged JavaScript without a login, as upstream wrote it;
that is code anyone can download from PyPI, never a user's file.) It does not
draw the image: that needs a browser.
"""

import base64
import gzip
import io
import json
import re
import sqlite3
import struct
import sys
import tempfile
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

BASE, TOKEN, VIEWER = sys.argv[1:4]
BASE_PATH = urlsplit(BASE).path
# The JupyterLab extension each component ships.
EXTENSIONS = {
    "jupyterlab-geojson": "@jupyterlab/geojson-extension",
    "jupyterlab-h5web": "jupyterlab-h5web",
    "jupyterlab-niivue": "@niivue/jupyter",
    "jupyterlab-seqeyes": "jupyterlab-seqeyes",
    "jupyterlab-freebrowse": "jupyterlab-freebrowse",
    "jupyterlab-neuroglancer": "jupyterlab-neuroglancer",
    "jupyterlab-tabular-viewer": "@stellarshenson/jupyterlab-tabular-data-viewer-extension",
}
FAILED = 0


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


opener = build_opener(NoRedirect)


def fetch(path, authenticated=True, data=None, method=None):
    """(status, headers, body); a refusal is an answer, not an error."""
    headers = {"Authorization": f"token {TOKEN}"} if authenticated else {}
    if data is not None:
        headers["Content-Type"] = "application/json"
    try:
        with opener.open(Request(BASE + path, data=data, headers=headers, method=method), timeout=60) as response:
            return response.status, response.headers, response.read()
    except HTTPError as error:
        return error.code, error.headers, error.read()


def check(passed, message, detail=""):
    global FAILED
    if passed:
        print(f"  ok    {message}")
    else:
        FAILED += 1
        print(f"  FAIL  {message}{': ' + str(detail)[:300] if detail != '' else ''}")
    return passed


def nifti():
    """A 4x4x4 NIfTI-1 volume of 8-bit voxels, gzipped as .nii.gz files are."""
    header = bytearray(348)
    struct.pack_into("<i", header, 0, 348)
    struct.pack_into("<8h", header, 40, 3, 4, 4, 4, 1, 1, 1, 1)
    struct.pack_into("<hh", header, 70, 2, 8)
    struct.pack_into("<8f", header, 76, 1, 1, 1, 1, 1, 1, 1, 1)
    struct.pack_into("<f", header, 108, 352)
    header[344:348] = b"n+1\0"
    return gzip.compress(bytes(header) + bytes(4) + bytes(range(64)), mtime=0)


def tiff():
    """A 30x20 RGB TIFF, uncompressed: header, tags, then the pixels."""
    pixels = bytes(i % 251 for i in range(30 * 20 * 3))
    tags = [(256, 3, 30), (257, 3, 20), (258, 3, 8), (259, 3, 1), (262, 3, 2), (273, 4, 202), (277, 3, 3),
            (278, 3, 20), (279, 4, len(pixels))]
    directory = struct.pack("<H", len(tags)) + b"".join(struct.pack("<HHII", c, t, 1, v) for c, t, v in tags)
    return b"II*\0" + struct.pack("<I", 8) + directory.ljust(194, b"\0") + pixels


def geojson():
    return json.dumps({"type": "Feature", "properties": {"site": "Karawatha"},
                       "geometry": {"type": "Point", "coordinates": [153.09, -27.63]}}).encode()


def hdf5():
    """A compressed variable with a missing value, as NetCDF-4 files hold them."""
    sys.path.append("/opt/jupyterlab-h5web/lib")
    import h5py
    import numpy
    buffer = io.BytesIO()
    with h5py.File(buffer, "w") as file:
        variable = file.create_dataset("temperature", data=[[20.5, float("nan")], [0.1, 3]], dtype="f4",
                                       compression="gzip", shuffle=True)
        file["table"] = numpy.array([(1, 2.5), (2, float("nan"))], dtype=[("id", "i4"), ("value", "f4")])
        variable.attrs["units"] = "degC"
        variable.attrs["valid_max"] = variable.dtype.type(0.1)
        variable.attrs["_FillValue"] = float("nan")
        time = numpy.array("2026-12-25T06:30", dtype="M8[s]")
        variable.attrs.create("start", time.astype(h5py.opaque_dtype(time.dtype)))
    return buffer.getvalue()


# The file each viewer is checked with: its kind, extension and content.
SAMPLES = {
    "jupyterlab-geojson": ("GeoJSON", ".geojson", geojson),
    "jupyterlab-h5web": ("NetCDF-4", ".nc", hdf5),
}
extension = EXTENSIONS[VIEWER]

# JupyterLab loads the extensions its page names.
status, lab_headers, body = fetch("lab")
lab_csp = lab_headers.get("Content-Security-Policy", "")
check("frame-ancestors 'none'" in lab_csp,
      "JupyterLab keeps Hub default frame-ancestors 'none'", lab_csp)
config = re.search(r'<script id="jupyter-config-data" type="application/json">(.*?)</script>', body.decode(), re.S)
offered = {entry["name"]: entry for entry in json.loads(config[1])["federated_extensions"]} if config else {}
if check(extension in offered, f"JupyterLab's page offers the {extension} extension", sorted(offered) or status):
    entry = "lab/extensions/" + extension + "/static/" + offered[extension]["load"].removeprefix("static/")
    status, headers, body = fetch(entry)
    check(status == 200 and "javascript" in headers.get("Content-Type", "") and body,
          "the extension's code is served", status)

if VIEWER == "jupyterlab-freebrowse":
    # FreeBrowse is an application of its own, in a frame, at <session URL>/freebrowse/.
    status, headers, body = fetch("freebrowse/")
    page = body.decode(errors="replace")
    scripts = re.findall(r'src="\./(assets/[^"]+\.js)"', page)
    check(status == 200 and "text/html" in headers.get("Content-Type", "") and scripts,
          "FreeBrowse's page is served at freebrowse/", status)
    fb_csp = headers.get("Content-Security-Policy", "")
    check(
        "frame-ancestors 'self'" in fb_csp
        and "frame-ancestors 'none'" not in fb_csp
        and "report-uri /hub/security/csp-report" in fb_csp
        and "default-src 'self'" in fb_csp,
        "FreeBrowse overrides Hub CSP to frame-ancestors 'self' while preserving other policies/directives",
        fb_csp,
    )
    for script in scripts[:1]:
        status, headers, body = fetch("freebrowse/" + script)
        check(status == 200 and "javascript" in headers.get("Content-Type", "") and body,
              "FreeBrowse's page loads its code from the session's path", status)
    status, _, _ = fetch("freebrowse/", authenticated=False)
    check(status in (302, 403), "FreeBrowse needs the notebook server's login", status)
    # Only the viewer's packaged files are served there, never the home.
    status, _, _ = fetch("freebrowse/..%2F..%2F..%2F..%2Fetc%2Fpasswd")
    check(status in (403, 404), "FreeBrowse serves nothing outside its own files", status)

if VIEWER == "jupyterlab-neuroglancer":
    # Neuroglancer is served at <session URL>/neuroglancer/ behind Jupyter's login.
    status, headers, _ = fetch("neuroglancer")
    check(status in (301, 302) and headers.get("Location", "").endswith("/neuroglancer/"),
          "Neuroglancer redirects /neuroglancer to /neuroglancer/", f"{status} {headers.get('Location')}")
    redir_csp = headers.get("Content-Security-Policy", "")
    check("frame-ancestors 'self'" in redir_csp and "frame-ancestors 'none'" not in redir_csp,
          "Neuroglancer redirect allows same-origin framing", redir_csp)
    status, headers, body = fetch("neuroglancer/")
    page = body.decode(errors="replace")
    scripts = re.findall(r'src="([^"]+\.js)"', page)
    check(status == 200 and "text/html" in headers.get("Content-Type", "") and scripts,
          "Neuroglancer's page is served at neuroglancer/", status)
    ng_csp = headers.get("Content-Security-Policy", "")
    check(
        "frame-ancestors 'self'" in ng_csp
        and "frame-ancestors 'none'" not in ng_csp
        and "report-uri /hub/security/csp-report" in ng_csp
        and "default-src 'self'" in ng_csp,
        "Neuroglancer overrides Hub CSP to frame-ancestors 'self' while preserving other policies/directives",
        ng_csp,
    )
    for script in scripts[:2]:
        status, headers, body = fetch("neuroglancer/" + script.lstrip("./"))
        check(status == 200 and "javascript" in headers.get("Content-Type", "") and body,
              f"Neuroglancer loads {script} from the session's path", status)
    status, _, _ = fetch("neuroglancer/", authenticated=False)
    check(status in (302, 403), "Neuroglancer needs the notebook server's login", status)
    status, _, _ = fetch("neuroglancer/..%2F..%2F..%2F..%2Fetc%2Fpasswd")
    check(status in (403, 404), "Neuroglancer serves nothing outside its own files", status)

    # A TIFF file is read as OME-Zarr at neuroglancer-tiff/<path>/-/.
    whole = tiff()
    for name, raw in (("smoke-rgb.tif", whole), ("smoke-cut.tif", whole[:-100])):
        fetch("api/contents/" + name, method="PUT", data=json.dumps(
            {"type": "file", "format": "base64", "content": base64.b64encode(raw).decode()}).encode())
    status, _, body = fetch("neuroglancer-tiff/smoke-rgb.tif/-/zarr.json")
    view = json.loads(body)["attributes"]["scidesktop"] if status == 200 else {}
    check(view.get("shape") == [20, 30, 3] and view.get("rgb") is True, "a TIFF file's size and colours are read",
          f"{status} {body[:200]}")
    status, _, body = fetch("neuroglancer-tiff/smoke-rgb.tif/-/0/c/0/0/0")
    check(status == 200 and body[:90] == whole[202:292] and body[1536:1626] == whole[292:382],
          "its pixels are served unchanged", status)
    status, _, body = fetch("neuroglancer-tiff/smoke-cut.tif/-/zarr.json")
    check(status == 422 and b"incomplete" in body, "a TIFF file that is cut short is refused with a reason",
          f"{status} {body[:200]}")
    status, _, _ = fetch("neuroglancer-tiff/smoke-rgb.tif/-/zarr.json", authenticated=False)
    check(status in (302, 403), "TIFF files need the notebook server's login", status)
    status, _, _ = fetch("neuroglancer-tiff/..%2F..%2F..%2F..%2Fetc%2Fpasswd/-/zarr.json")
    check(status in (403, 404), "no file outside the served folder is read as TIFF", status)
    for name in ("smoke-rgb.tif", "smoke-cut.tif"):
        fetch("api/contents/" + name, method="DELETE")

    # Verify a minimal OME-Zarr v0.4 store (including hidden .zgroup/.zattrs/.zarray
    # dotfiles and raw chunk bytes) is served cleanly via /files/ behind auth.
    zarr_dir = "jupyterlab-neuroglancer-smoke.ome.zarr"
    fetch("api/contents/" + quote(zarr_dir), method="PUT", data=json.dumps({"type": "directory"}).encode())
    fetch("api/contents/" + quote(f"{zarr_dir}/0"), method="PUT", data=json.dumps({"type": "directory"}).encode())
    zattrs = json.dumps({"multiscales": [{"version": "0.4", "datasets": [{"path": "0"}]}]}).encode()
    zarray = json.dumps({
        "zarr_format": 2, "shape": [4, 4, 4], "chunks": [4, 4, 4],
        "dtype": "|u1", "compressor": None, "fill_value": 0, "order": "C", "filters": None,
    }).encode()
    chunk = bytes(range(64))
    files_to_put = [
        (f"{zarr_dir}/.zgroup", b'{"zarr_format": 2}'),
        (f"{zarr_dir}/.zattrs", zattrs),
        (f"{zarr_dir}/0/.zarray", zarray),
        (f"{zarr_dir}/0/0.0.0", chunk),
    ]
    all_saved = True
    for rel, raw in files_to_put:
        st, _, _ = fetch("api/contents/" + quote(rel), method="PUT", data=json.dumps(
            {"type": "file", "format": "base64", "content": base64.b64encode(raw).decode()}).encode())
        if st not in (200, 201):
            all_saved = False
    if check(all_saved, "an OME-Zarr store is saved in the home"):
        st1, _, b1 = fetch("files/" + quote(f"{zarr_dir}/.zattrs"))
        st2, _, b2 = fetch("files/" + quote(f"{zarr_dir}/0/0.0.0"))
        check(st1 == 200 and b1 == zattrs and st2 == 200 and b2 == chunk,
              "OME-Zarr dotfiles and chunk bytes return unchanged from /files/", f"{st1}/{st2}")
        st_unauth, _, _ = fetch("files/" + quote(f"{zarr_dir}/.zattrs"), authenticated=False)
        check(st_unauth in (302, 403), "OME-Zarr files need the notebook server's login", st_unauth)
        for rel, _ in reversed(files_to_put):
            fetch("api/contents/" + quote(rel), method="DELETE")
        fetch("api/contents/" + quote(f"{zarr_dir}/0"), method="DELETE")
        fetch("api/contents/" + quote(zarr_dir), method="DELETE")

if VIEWER == "jupyterlab-tabular-viewer":
    # Its server extension reads the file and sends the rows on screen.
    name = "jupyterlab-tabular-viewer-smoke.sqlite"
    with tempfile.NamedTemporaryFile(suffix=".sqlite") as file:
        with sqlite3.connect(file.name) as database:
            database.execute("CREATE TABLE sites AS SELECT 9007199254740993 AS id, 'Karawatha' AS site")
        content = base64.b64encode(open(file.name, "rb").read()).decode()
    fetch("api/contents/" + name, method="PUT",
          data=json.dumps({"type": "file", "format": "base64", "content": content}).encode())
    status, _, body = fetch("jupyterlab-tabular-data-viewer-extension/data", data=json.dumps({"path": name}).encode())
    check(status == 200 and json.loads(body)["data"] == [{"id": "9007199254740993", "site": "Karawatha",
                                                          "__row_index__": 1}],
          "the tabular viewer reads a SQLite table", f"{status} {body[:300]}")
    fetch("api/contents/" + name, method="DELETE")

if VIEWER == "jupyterlab-seqeyes":
    # Its page is one file that asks for no other, and holds the place where
    # the opener puts the sequence.
    status, _, body = fetch("lab/extensions/jupyterlab-seqeyes/static/viewer.html")
    page = body.decode(errors="replace")
    check(status == 200 and page.count("<!-- scidesktop: sequence -->") == 1
          and not re.search(r"<script[^>]+src=|<link[^>]+href=", page, re.I),
          "SeqEyes' page is served in one piece", status)
    policy = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]*)">', page)
    check(policy and page.index(policy[0]) < page.index("<script") and "default-src 'none'" in policy[1]
          and "http" not in policy[1], "SeqEyes' page may fetch nothing", policy and policy[1])
    # JupyterLab hands the viewer the file's bytes, also of one that is not text.
    for name, sequence in (("jupyterlab-seqeyes-smoke.seq", b"# Pulseq sequence file\n"),
                           ("jupyterlab-seqeyes-binary.seq", bytes(range(256)))):
        path = "api/contents/" + quote(name)
        fetch(path, method="PUT", data=json.dumps(
            {"type": "file", "format": "base64", "content": base64.b64encode(sequence).decode()}).encode())
        status, _, body = fetch(path + "?type=file&format=base64")
        check(status == 200 and base64.b64decode(json.loads(body)["content"]) == sequence,
              f"{name} reaches the viewer unchanged", status)
        status, _, _ = fetch(path, authenticated=False)
        check(status in (302, 403), f"{name} needs the notebook server's login", status)
        fetch(path, method="DELETE")
    sys.exit(1 if FAILED else 0)

# The viewer opens a file by downloading it from the notebook server.
kind, suffix, sample = SAMPLES.get(VIEWER, ("NIfTI", ".nii.gz", nifti))
name = f"{VIEWER}-smoke{suffix}"
volume = sample()
status, _, body = fetch("api/contents/" + quote(name), method="PUT", data=json.dumps(
    {"type": "file", "format": "base64", "content": base64.b64encode(volume).decode()}).encode())
if check(status in (200, 201), f"a {kind} file is saved in the home", f"{status} {body[:200]}"):
    status, _, body = fetch("files/" + quote(name))
    check(status == 200 and body == volume, "the viewer's download of the file returns it unchanged", status)
    status, _, _ = fetch("files/" + quote(name), authenticated=False)
    check(status in (302, 403), "the file needs the notebook server's login", status)
    if VIEWER == "jupyterlab-h5web":
        # Its server extension reads the file and sends what is on screen.
        def h5web(endpoint, file, authenticated=True):
            status, _, body = fetch(f"h5web/{endpoint}&file={quote(file, safe='')}", authenticated)
            return status, body

        status, body = h5web("meta?path=/", name)
        check(status == 200 and [c["name"] for c in json.loads(body)["children"]] == ["table", "temperature"],
              "H5Web lists the file's variables", f"{status} {body[:200]}")
        status, body = h5web("data?path=/temperature&format=bin", name)
        values = struct.unpack("<4f", body) if status == 200 and len(body) == 16 else ()
        check(values[:1] == (20.5,) and values[1] != values[1] and values[3] == 3,
              "H5Web decompresses a variable", f"{status} {values}")
        status, body = h5web("data?path=/temperature", name)
        check(status == 200 and json.loads(body) == [[20.5, None], [0.1, 3]], "H5Web sends NaN as JSON null", body)
        status, body = h5web("data?path=/table&flatten=true", name)
        check(status == 200 and json.loads(body) == [[1, 2.5], [2, None]], "H5Web sends a table", body)
        status, body = h5web("attr?path=/temperature", name)
        check(status == 200 and json.loads(body) == {"units": "degC", "valid_max": 0.1, "_FillValue": None,
                                                      "start": "2026-12-25T06:30:00"},
              "H5Web sends attributes", f"{status} {body[:200]}")
        status, _ = h5web("meta?path=/", name, authenticated=False)
        check(status in (302, 403), "H5Web needs the notebook server's login", status)

    fetch("api/contents/" + quote(name), method="DELETE")

sys.exit(1 if FAILED else 0)
