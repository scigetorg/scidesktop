# Viewers: ASTRA, FreeBrowse, GeoJSON, H5Web, Neuroglancer, NiiVue, SeqEyes and tables in JupyterLab

File and provenance viewers are standalone components in `components/` built
in their own `/opt/<component>` folders outside `/opt/conda` (with
`astra-viewer` adding a `.pth` pointer so notebooks on `/opt/conda` can import
`neurodesk_astra_view`):

| Component | Included in | What it is | Opens |
| --- | --- | --- | --- |
| `astra-viewer` | `scidesktop` (all images) | Read-only, universe-aware ASTRA provenance viewer (`neurodesk_astra_view` anywidget + Jupyter server extension + `scidesktop-astra-viewer` JupyterLab extension) | `astra.yaml` and `*.astra.yaml` on double-click (with universe picker and run-evidence refresh), plus `from neurodesk_astra_view import AstraView` in notebooks |
| `jupyterlab-freebrowse` | `neurodesktop` | [FreeBrowse](https://github.com/neurodesk/freebrowse), built from Neurodesk's fork at a pinned commit | `.nvd` NiiVue documents, `.nii` and `.nii.gz` through **Open With** or **Open in FreeBrowse** |
| `jupyterlab-geojson` | `ecodesktop` | [jupyterlab-geojson](https://github.com/jupyterlab/jupyter-renderers), a Leaflet map: the wheel from PyPI, unmodified | `.geojson` and `.geo.json` on double-click; `.json` through **Open With** |
| `jupyterlab-h5web` | `microdesktop`, `ecodesktop`, `genomicsdesktop`, `mrseqdesktop` | [jupyterlab-h5web](https://github.com/silx-kit/jupyterlab-h5web), the H5Web viewer: the wheels from PyPI with `patch_h5web.py` | HDF5 files on double-click: `.h5`, `.hdf5`, `.nc` and `.nc4` (NetCDF-4), `.h5ad`, `.loom` and others |
| `jupyterlab-neuroglancer` | `microdesktop`, `dermdesktop` | [Google Neuroglancer](https://github.com/google/neuroglancer) standalone WebGL2 client at a pinned commit, with a TIFF reader of ours | TIFF images (`.tif`, `.tiff`, `.ome.tif`) and whole slides (`.svs`, `.ndpi`) on double-click; **OME-Zarr** (Zarr v2 & v3), **N5**, and **Precomputed** folders via right-click → **Open in Neuroglancer** (or right-clicking `.zattrs`/`.zgroup`/`.zarray`/`zarr.json`/`attributes.json` → **Open Dataset in Neuroglancer**); `.ngstate` on double-click; `.nii`, `.nii.gz`, `.vtk`, `.obj`, `.swc` via **Open With**; blank viewer via the **Neuroglancer** launcher tile |
| `jupyterlab-niivue` | `microdesktop`, `neurodesktop`, `dermdesktop`, `preclinicaldesktop`, `molecularimagingdesktop`, `mrseqdesktop` | [jupyterlab-niivue](https://github.com/niivue/niivue-vscode/tree/main/apps/jupyter), the NiiVue viewer: the wheel from PyPI with a small patch | On double-click: images (`.nii`, `.nii.gz`, `.mgz`, `.dcm`, and others such as `.nrrd` and `.mif`); surfaces (`.gii`, `.pial`, `.inflated`); tractograms (`.trk`, `.tck`, `.trx`, `.tt.gz`); `.nvd` NiiVue documents. TIFF images and stacks through **Open With** |
| `jupyterlab-tabular-viewer` | `datadesktop`, `omopdesktop` | [jupyterlab-tabular-data-viewer-extension](https://github.com/stellarshenson/jupyterlab_tabular_data_viewer_extension): the wheel from PyPI with `patch_tabular_viewer.py` | Parquet, `.xlsx` and SQLite files as tables on double-click; `.csv` files stay with JupyterLab's own viewer |
| `jupyterlab-seqeyes` | `mrseqdesktop` | [SeqEyes](https://github.com/bughht/seqeyes_plugin), a viewer for Pulseq MRI sequences: its web files from the PyPI wheel, unmodified, with a small opener written here | `.seq` on double-click |

## Using them

- On **`microdesktop`** and **`dermdesktop`**, right-click any `.ome.zarr`, `.zarr`, `.n5`, or Precomputed dataset folder in JupyterLab's file browser and choose **Open in Neuroglancer**, or click the **Neuroglancer** launcher tile to inspect remote or local datasets. Neuroglancer uses `type: "auto"` so multi-channel OME-Zarr microscopy and dermatopathology volumes (with OMERO metadata), segmentations, and meshes configure automatically.
- On **`microdesktop`** and **`dermdesktop`**, double-click a TIFF image or a whole slide. [TIFF images and slides](#tiff-images-and-slides) says what to expect.
- On **`microdesktop`**, **`dermdesktop`**, **`neurodesktop`**, **`preclinicaldesktop`**, **`molecularimagingdesktop`** and **`mrseqdesktop`**, double-click a `.nii` or `.nii.gz` file to open it in NiiVue. On **`neurodesktop`**, right-click and choose **Open in FreeBrowse** to switch viewers.
- On **`microdesktop`**, double-clicking a `.dcm`, `.lsm`, `.npy` or `.npz` file also opens it in NiiVue. These files load in full in the browser.
- On **`dermdesktop`**, double-click a `.dcm` file to open it in NiiVue: a dermoscopy or clinical photograph in its own colours, or a multi-frame OCT scan as slices and a 3D rendering. NiiVue converts the file in the browser.
- On **`datadesktop`** and **`omopdesktop`**, double-click a `.parquet`, `.xlsx` or SQLite (`.db`, `.sqlite`) file to see it as a table: sort, filter, column statistics, and export to CSV, Excel, Parquet or JSON Lines. A workbook's sheets and a database's tables are tabs.
- On **`mrseqdesktop`**, double-click a Pulseq `.seq` file to open it in SeqEyes: RF, gradient and ADC waveforms with zoom and values under the pointer, timing, and 3D k-space. **Open With** → **Editor** still shows the text. SeqEyes asks before it draws a very large sequence (more than 250,000 blocks or 50 MB). After writing the file again, **File** → **Reload Pulseq sequence from Disk** shows the new one. Binary `.bseq` files are not opened.
- On **`ecodesktop`**, double-click a `.geojson` file for a map, or a `.nc` or `.h5` file to list its variables and plot the one you pick.
- On **`microdesktop`**, **`genomicsdesktop`** and **`mrseqdesktop`**, double-click an HDF5 file (`.h5`, `.hdf5`, `.h5ad`) to see what is in it, without a kernel. H5Web shows the arrays as they are stored and does not know what they mean. In an `.h5ad` file, categories show as codes beside their labels, and a sparse `X` is three flat arrays; for a UMAP, use the Genomics kernel. In an ISMRMRD file, raw acquisitions are one list of numbers per readout.

In NiiVue:

- **More than one file:** open the first, then use **Overlay** for a map on an image, a tractogram on an image, or a
  `.annot`, `.curv` or `.label` file on a surface. Those last three do not open on their own.
- **A DICOM series:** a double-click shows that one slice. Use **Add Image > DICOM Folder** for the whole series. It reads the
  files directly in the folder, not in its subfolders. For dynamic PET, **View > Multiplanar + Timeseries** adds the curve of one voxel.
- **PET over CT:** convert both to NIfTI first. A DICOM file chosen under **Overlay** is not added; a message says so.
- **PET shows solid white:** the display range comes from the first frame, which is empty before the tracer arrives. Choose
  **ColorScale > Volume > Auto** on a later frame.
- **PET values are not SUV.** DICOM PET shows the units stored in the file. ECAT (`.v`) leaves out the calibration
  factor, so its values are too small by that factor; `nibabel.ecat.load` applies it.
- **CIFTI** (`.dscalar.nii`, `.dtseries.nii`, `.dlabel.nii`) is refused on a surface, because this viewer ignores which vertex each
  value belongs to and would draw a scrambled map. In a notebook, `ipyniivue` draws it (`NiiVue().load_meshes` with `layers`).
  Dropping such a file on a surface can open it as a separate, meaningless 1 x 1 x 1 volume.
- **Large tractograms** need about 16 times their file size in graphics memory. One of 36 MB loaded in our test and one of
  72 MB was refused with a message. Open one bundle, or fewer streamlines.
- **TIFF images and stacks** open through **Open With** → **NiiVue Viewer**.
  The volume viewer reads ImageJ calibration in millimetres and micrometres
  and shows sizes and positions with their unit. [Large TIFFs](#tiff-images-and-slides)
  open as slides.

**A DICOM whole-slide image is refused, with a message.** NiiVue would draw its
tiles as a stack of slices, which looks like a volume. Files with a single
image, such as a slide's label or overview, still open. In a folder that also
has other DICOM files, those still open. On `dermdesktop`, try
[jupyter-islide](#slides-in-a-notebook), or convert the slide to OME-Zarr and
open it in Neuroglancer.

All viewers draw in the browser (NiiVue, FreeBrowse and Neuroglancer with
WebGL2) and keep local data behind the notebook server's login.

What H5Web does not open or show correctly:

- **NetCDF-3 (classic) files**, which are not HDF5. Use `xarray` in a notebook.
- **NaN in a table (compound type).** H5Web shows it as 0. Check such values in a
  notebook. In other arrays, NaN shows as NaN.
- **Variables compressed with a filter outside HDF5 itself**, such as zstd or
  Blosc. H5Web lists them but cannot plot them. zlib (deflate), the usual
  NetCDF-4 compression, and LZF work.

On `ecodesktop`, open GeoTIFFs, shapefiles and QGIS projects (`.qgz`) in QGIS,
from the ecology catalog, or use `rasterio` and `geopandas` in the Ecology kernel.

**JupyterGIS is not included.** Version 0.19.0 opens `.jGIS` and QGIS
projects, not GeoTIFF or GeoJSON files, and a project fails with "Provider
rtc is not registered" unless `jupyter-collaboration` turns on real-time
collaboration for the whole server. It also needs an older `comm` than
`/opt/conda` has, and JupyterLab loads fonts from Google on every start.

**Tables that are too large.** The table viewer reads the whole table into the
notebook server's memory, so it refuses a table that could end the session, and
says so in the tab. Use DuckDB or Polars in a notebook for those.

| File | Limit |
| --- | --- |
| Parquet | 512 MB in memory; the file is often much smaller |
| SQLite | 5 million cells, and 256 MB of data; a BLOB shows as its size and does not count |
| `.xlsx` | 1 million cells, counted while the sheet is read, and 256 MB of text |
| `.csv`, `.tsv` (**Open With**) | a file of 512 MB |

Reading one takes more memory than the table itself, and .xlsx files are slow:
about 20 seconds for 1 million cells.

### TIFF images and slides

On `microdesktop` and `dermdesktop`, double-click a TIFF in JupyterLab or choose
**Open With** → **Neuroglancer**. To use NiiVue, right-click the file and
choose **Open With** → **NiiVue Viewer**. Neuroglancer stays the default.
If Neuroglancer is missing from the menu, check the image running your session.
Older images can have the Neuroglancer launcher without the TIFF reader.

NiiVue opens a TIFF of 64 MiB or more, or one of unknown size, as a 2D slide.
Drag to pan and scroll to zoom. Use the plane and channel controls when
available. Smaller files open in the volume viewer, which loads the whole
file into the browser. The cutoff uses the size on disk, so compressed
images can take more memory. On images without the TIFF tile service,
NiiVue can stream tiled TIFF pyramids using HTTP byte ranges.

The notebook server presents the TIFF to Neuroglancer and the NiiVue slide
viewer as OME-Zarr tiles. Neither viewer creates a JupyterLab checkpoint copy.
The browser requests the visible area at the current zoom, slice and time point.
For a large image without a pyramid, the server samples pixels to make smaller
tiles on demand. Zoom in for the original pixels. A compressed image without a
pyramid can take longer to open because the server may need to decode every
block of the visible plane to draw the overview.

In Neuroglancer, the following controls and limits apply.

- **Fluorescence and other grey images** get one layer per channel, each with its own colour and contrast. The contrast starts from the middle plane. Change z and time in the bar at the top.
- **Colour images and slides** open as one layer in their own colours, on white, with the whole image in view.
- **Several images in one file**: the largest is shown. Slide labels, macro images and further positions are not.
- **A file that cannot be shown** gives a message with the reason.
- **Tiles that stay black**: Neuroglancer asks for each tile once. If the network drops or changes while an image loads, close the tab and open the file again. This holds for OME-Zarr too.
- To use JupyterLab's image viewer instead, right-click and choose **Open With** > **Image**, or change `defaultViewers` in **Settings** > **Document Manager**.

Not supported:

- An OME-TIFF set spread over several files. Open it in a notebook with `bioio` or `tifffile`.
- DICOM whole-slide images, MRXS and other slide formats that are not TIFF.
- Compression other than none, LZW, Deflate, PackBits, Zstandard, JPEG and JPEG 2000. JPEG 2000 was tested in a `.tiff`, not in an `.svs`.
- A compressed image stored as one block of more than 256 MB. Save it in tiles.

## Slides in a notebook

On **`dermdesktop`**, the Dermatology kernel has
[jupyter-islide](https://github.com/rvalieris/jupyter-islide), a viewer for
whole-slide images that OpenSlide reads, such as SVS and NDPI:

```python
from islide import SlideViewer

v = SlideViewer("slide.svs")
v                      # drag to pan, scroll to zoom, "annotate" to outline a region
```

```python
outline = v.annotations["features"][0]["geometry"]["coordinates"][0]   # full-size slide pixels
xs, ys = zip(*outline)
box = (min(xs), min(ys), max(xs), max(ys))
region = v.read_crop(box)                       # PIL image, equal to OpenSlide's
coarse = v.read_crop(box, level=1)              # the same region, lower resolution
v.set_overlay(heatmap, alpha=0.4)               # an image with the slide's proportions

import json
json.dump(v.annotations, open("slide.geojson", "w"))   # keep the outlines
v.set_annotations("slide.geojson")                     # and load them again
```

- **Outlines are not saved with the notebook.** They live in the kernel. Save
  them to a file as above.
- **Large reads are refused.** One read returns at most 100 million pixels,
  400 MB. Zoom in, or pass a higher `level`. Raise `islide.backend.MAX_READ_PIXELS` if the
  session has the memory.
- **A heatmap is stretched over the whole slide.** It is placed to within one of its own pixels.
- **OME-TIFF** is read at full size, without its pyramid. Above 100 million
  pixels it does not open. Convert it, or double-click it to see it in Neuroglancer.
- **Some DICOM slides fail:** OpenSlide does not read every colour encoding.

`components/dermatology-env/patch_islide.py` adds the limit and corrects the size of
lower-level reads. The build stops if upstream moves the code it changes. The project is young and has
one author, so read a new version before raising the pin.

## How they are installed

A JupyterLab extension normally lives in the Jupyter environment
(`/opt/conda`), which every image shares. These are optional, so each
component installs outside it:

| Part | Where | How JupyterLab finds it |
| --- | --- | --- |
| the JupyterLab extension | `/opt/<component>/lib/share/jupyter/labextensions/...` | a link in `/usr/local/share/jupyter/labextensions/`, where JupyterLab looks without being told |
| the server extension (a Python package) | `/opt/<component>/lib/` | the component's `/etc/scidesktop/jupyter_server_config.d/<component>.py` adds the folder to the server's import path and switches the extension on |

Kernels and terminals do not get that import path. Nothing listens on a
port: the server extensions are handlers of the notebook server.

- **ASTRA Viewer** (`astra-viewer`) validates ASTRA 0.1.0 (`spec_version: "0.1.0"`)
  projects in git repositories with in-file `universes:` and reads native
  `.astra/records/` execution evidence (falling back to legacy run manifests
  when supplied). It serves `/neurodesk-astra-view/graph` and
  `/neurodesk-astra-view/asset/(esm|css)` behind the notebook server's login,
  confining all `spec`, `universe`, and `run` paths to the Jupyter server root
  and validating `universe_id` parameters.
  Its `.pth` file also exposes `neurodesk_astra_view` to the base `/opt/conda`
  Python kernel so `from neurodesk_astra_view import AstraView` works in notebooks.
- **GeoJSON** has no server extension and no configuration. When a file opens,
  the browser downloads the background map from `tile.openstreetmap.org`
  (`a.`, `b.` and `c.`), without asking: OpenStreetMap sees the user's address
  and which area is shown, never the file. Another background, from another
  server, is loaded only when the user picks it (the layers button). A popup
  shows the feature's properties as HTML without scripts; an image named there
  is loaded from its server. Without internet access the features are drawn on grey.
- **H5Web** reads the file on the notebook server (`<session URL>/h5web/`,
  behind its login) and sends the browser the part on screen, or a whole table
  (compound type). A table of a million rows takes some seconds, in which the
  notebook server answers nothing else. It contacts no other server. Open files
  from the file browser: H5Web tabs do not come back when the page is reloaded,
  and a `/lab/tree/<file>` address does not open that file. `patch_h5web.py`
  replaces `orjson`, which has security advisories without a fixed release.
- **NiiVue** serves its own JavaScript at
  `<session URL>/lab/extensions/@niivue/jupyter/static/`. Upstream serves
  those packaged files without a login. They are the code anyone can
  download from PyPI, never a user's file.
- **FreeBrowse** is an application in a frame at `<session URL>/freebrowse/`,
  behind the notebook server's login. It serves only its packaged files.
- **Neuroglancer** is an application in a frame at `<session URL>/neuroglancer/`,
  behind the notebook server's login. It serves only its packaged files and
  loads local OME-Zarr / N5 / Precomputed / NIfTI / mesh datasets from
  same-origin `<session URL>/files/`. TIFF files are served as OME-Zarr at
  `<session URL>/neuroglancer-tiff/<path>/-/` (`jupyterlab_neuroglancer/tiff.py`),
  behind the same login. At most four tiles are decoded at once and 256 MB of
  decoded data is kept.
- **SeqEyes** has no server part. Its page is static code from PyPI, served
  like NiiVue's. JupyterLab reads the sequence through the notebook server's
  login and puts it into the page as escaped JSON. The page runs in a sandboxed
  frame without `allow-same-origin`: a hostile `.seq` file that got code into
  it would have no login, no cookies and no access to JupyterLab or other
  files, and the page's Content-Security-Policy lets it fetch nothing. SeqEyes'
  simulation is not available: SeqEyes turns it off in its Python version, which this is.
- **The table viewer** reads files on the notebook server, below
  `<session URL>/jupyterlab-tabular-data-viewer-extension/` and behind its
  login, and opens what the notebook server's file browser opens. It borrows
  `polars`, `pyarrow` and `pandas` from the image's data kernel
  (`/opt/datascience-env` or `/opt/omop-env`) instead of adding 383 MB of
  copies, and imports them when the first table opens, so sessions start as
  fast as without it. `scidesktop_tabular_viewer.py` looks in the kernel's
  folder for the notebook server's Python version: after a kernel moves to
  another version the viewer says it is not available, and the component's
  build test and image tests fail. `patch_tabular_viewer.py` adds the limits
  above, exports times with a time zone to Excel as text, and shows long
  decimals unrounded.

**One default viewer.** JupyterLab's image viewer claims TIFF files, and the
last viewer to claim a type is its default. The Neuroglancer extension waits
for the image viewer to load, so it is always the last. FreeBrowse registers itself as the default for NIfTI
files and so does NiiVue. The FreeBrowse build changes its registration to
`.nvd` only. The build stops if upstream moves that line. NiiVue claims `.nvd`
as well, and in the image a double-click opens NiiVue; FreeBrowse is under
**Open With**.

**The Neuroglancer patch.** JupyterHub routes email-style usernames with a
literal `@`. The [upstream URL encoder](https://github.com/google/neuroglancer/pull/696)
changes it to `%40`, so tile requests get a 404. The component build preserves
`@` in same-origin paths. Drop the patch when the large TIFF browser check
passes without it at a JupyterHub user URL.

**The NiiVue patch.** `components/jupyterlab-niivue/patch_niivue.py` changes the
wheel's built JavaScript. It replaces failures that showed wrong or
no data with a message. Each edit says why. The build stops if upstream
moves the text, so check on an update whether upstream has fixed the cause and
drop the edits it no longer needs.

## Updating

| What | Where | How |
| --- | --- | --- |
| jupyterlab-geojson | `JUPYTERLAB_GEOJSON_VERSION` in `docker-bake.hcl` | Renovate proposes the version. Update `JUPYTERLAB_GEOJSON_SHA256` from the wheel's SHA-256 on PyPI |
| jupyterlab-h5web, h5grove, h5py, tifffile | `components/jupyterlab-h5web/requirements.in` | Renovate proposes the versions. Run `./lock`. The build stops if the patch no longer fits |
| jupyterlab-niivue | `JUPYTERLAB_NIIVUE_VERSION` in `docker-bake.hcl` | Renovate proposes the version. Update `JUPYTERLAB_NIIVUE_SHA256` from the wheel's SHA-256 on PyPI, and review `patch_niivue.py` |
| The table viewer, openpyxl, xlsxwriter | `components/jupyterlab-tabular-viewer/requirements.in` | Renovate proposes the versions. Run `./lock`. The build stops if the patch no longer fits |
| SeqEyes | `SEQEYES_VERSION` in `docker-bake.hcl` | Renovate proposes the version. Update `SEQEYES_SHA256` from the wheel's SHA-256 on PyPI and `SEQEYES_COMMIT` to that release's tag. `build-page.py` stops the build if the page changed in a way the opener relies on |
| FreeBrowse | `FREEBROWSE_COMMIT` in `docker-bake.hcl` | Renovate proposes the fork's new commits |
| tifffile and imagecodecs, for Neuroglancer | `components/jupyterlab-neuroglancer/requirements.in` | Renovate proposes the version; run `./lock` there |
| Neuroglancer | `NEUROGLANCER_COMMIT` in `docker-bake.hcl` | Renovate tracks `google/neuroglancer` `master` |
| Node.js for the viewer builds | `NODE_VERSION` (shared with `acp-adapters`) | Renovate |

FreeBrowse and Neuroglancer are built against the JupyterLab in
`components/jupyter-env`, so a JupyterLab update rebuilds them. `npm ci`
installs exact lock files for Neuroglancer and its JupyterLab extension.

## Checks

```sh
docker buildx bake astra-viewer-test jupyterlab-geojson-test jupyterlab-h5web-test jupyterlab-niivue-test jupyterlab-seqeyes-test jupyterlab-freebrowse-test jupyterlab-neuroglancer-test jupyterlab-tabular-viewer-test
python3 -m pytest components --ref scidesktop --component astra-viewer
python3 -m pytest components --ref neurodesktop --component jupyterlab-niivue --component jupyterlab-freebrowse
python3 -m pytest components --ref ecodesktop --component jupyterlab-geojson --component jupyterlab-h5web
python3 -m pytest components --ref genomicsdesktop --component jupyterlab-h5web
python3 -m pytest components --ref microdesktop --component jupyterlab-neuroglancer
python3 -m pytest components --ref datadesktop --component jupyterlab-tabular-viewer
python3 -m pytest components --ref omopdesktop --component jupyterlab-tabular-viewer
python3 -m pytest components --ref mrseqdesktop --component jupyterlab-seqeyes
```

The build tests and the image tests run the same checks, `test/viewer-check.py`;
the image tests run them in a session under a nested URL with JupyterHub's
Content-Security-Policy. The checks cover what JupyterLab needs to open a file or OME-Zarr store: the
extension is offered to the page, its code and application assets are served,
and a sample file (plus an OME-Zarr v0.4 store with `.zattrs`/`.zgroup`/`.zarray`
dotfiles for Neuroglancer) comes back unchanged behind the login. The table viewer's
image tests also check values, each size limit, and that JupyterLab starts when
the viewer cannot be imported. End-to-end
rendering, and SeqEyes with hostile and broken files, is verified in headless Chrome by `./test/browser-smoke.sh`.

## Licences

| What | Licence | In the image |
| --- | --- | --- |
| ASTRA Viewer (`astra-viewer`) | MIT, ported from `neurodesk/neurodesktop` | `/opt/astra-viewer/LICENSE` |
| jupyterlab-geojson | BSD-3-Clause; bundles Leaflet (BSD-2-Clause) | `/opt/jupyterlab-geojson/lib/jupyterlab_geojson-*.dist-info/licenses/LICENSE` |
| jupyterlab-h5web, h5grove (modified) | MIT | `/opt/jupyterlab-h5web/lib/{jupyterlab_h5web,h5grove}-*.dist-info/licenses/` |
| h5py with HDF5 and libaec, tifffile | BSD-3-Clause; libaec BSD-2-Clause | `/opt/jupyterlab-h5web/lib/{h5py,tifffile}-*.dist-info/licenses/` |
| jupyterlab-niivue | BSD-2-Clause | `/opt/jupyterlab-niivue/lib/jupyterlab_niivue-*.dist-info/licenses/LICENSE` |
| SeqEyes | MIT; its PNS prediction is BSD-3-Clause | `/opt/jupyterlab-seqeyes/licenses/` |
| FreeBrowse | BSD-2-Clause (Martinos Center, MGH); its Jupyter extension declares MIT | `/opt/jupyterlab-freebrowse/LICENSE` |
| Neuroglancer | Apache-2.0 (Google LLC) | `/opt/jupyterlab-neuroglancer/LICENSE` |
| jupyter-islide | MIT | `/opt/dermatology-env/lib/python3.*/site-packages/jupyter_islide-*.dist-info/licenses/LICENSE` |
| tifffile, imagecodecs | BSD-3-Clause; imagecodecs bundles codec libraries under their own licences | `/opt/jupyterlab-neuroglancer/lib/*.dist-info/licenses/` |
| jupyterlab-tabular-data-viewer-extension (modified) | BSD-3-Clause | `/opt/jupyterlab-tabular-viewer/lib/jupyterlab_tabular_data_viewer_extension-*.dist-info/licenses/LICENSE` |
| openpyxl, et_xmlfile | MIT; et_xmlfile holds code under the Python licence | `/opt/jupyterlab-tabular-viewer/lib/{openpyxl,et_xmlfile}-*.dist-info/LICENCE.*` |
| xlsxwriter | BSD-2-Clause | `/opt/jupyterlab-tabular-viewer/lib/xlsxwriter-*.dist-info/licenses/` |
