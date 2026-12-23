# Viewers: ASTRA, FreeBrowse, Neuroglancer, NiiVue and tables in JupyterLab

File and provenance viewers are standalone components in `components/` built
in their own `/opt/<component>` folders outside `/opt/conda` (with
`astra-viewer` adding a `.pth` pointer so notebooks on `/opt/conda` can import
`neurodesk_astra_view`):

| Component | Included in | What it is | Opens |
| --- | --- | --- | --- |
| `astra-viewer` | `scidesktop` (all images) | Read-only, universe-aware ASTRA provenance viewer (`neurodesk_astra_view` anywidget + Jupyter server extension + `scidesktop-astra-viewer` JupyterLab extension) | `astra.yaml` and `*.astra.yaml` on double-click (with universe picker and run-evidence refresh), plus `from neurodesk_astra_view import AstraView` in notebooks |
| `jupyterlab-freebrowse` | `neurodesktop` | [FreeBrowse](https://github.com/neurodesk/freebrowse), built from Neurodesk's fork at a pinned commit | `.nvd` NiiVue documents, `.nii` and `.nii.gz` through **Open With** or **Open in FreeBrowse** |
| `jupyterlab-neuroglancer` | `microdesktop`, `dermdesktop` | [Google Neuroglancer](https://github.com/google/neuroglancer) standalone WebGL2 client at a pinned commit | **OME-Zarr** (Zarr v2 & v3), **N5**, and **Precomputed** folders via right-click → **Open in Neuroglancer** (or right-clicking `.zattrs`/`.zgroup`/`.zarray`/`zarr.json`/`attributes.json` → **Open Dataset in Neuroglancer**); `.ngstate` on double-click; `.nii`, `.nii.gz`, `.vtk`, `.obj`, `.swc` via **Open With**; blank viewer via the **Neuroglancer** launcher tile |
| `jupyterlab-niivue` | `neurodesktop`, `preclinicaldesktop`, `moleculardesktop`, `mrseqdesktop` | [jupyterlab-niivue](https://github.com/niivue/niivue-vscode/tree/main/apps/jupyter), the NiiVue viewer: the wheel from PyPI with a small patch | On double-click: images (`.nii`, `.nii.gz`, `.mgz`, `.dcm`, and others such as `.nrrd` and `.mif`); surfaces (`.gii`, `.pial`, `.inflated`); tractograms (`.trk`, `.tck`, `.trx`, `.tt.gz`); `.nvd` NiiVue documents. TIFF stacks through **Open With** |
| `jupyterlab-tabular-viewer` | `datadesktop`, `omopdesktop` | [jupyterlab-tabular-data-viewer-extension](https://github.com/stellarshenson/jupyterlab_tabular_data_viewer_extension): the wheel from PyPI with `patch_tabular_viewer.py` | Parquet, `.xlsx` and SQLite files as tables on double-click; `.csv` files stay with JupyterLab's own viewer |

## Using them

- On **`microdesktop`** and **`dermdesktop`**, right-click any `.ome.zarr`, `.zarr`, `.n5`, or Precomputed dataset folder in JupyterLab's file browser and choose **Open in Neuroglancer**, or click the **Neuroglancer** launcher tile to inspect remote or local datasets. Neuroglancer uses `type: "auto"` so multi-channel OME-Zarr microscopy and dermatopathology volumes (with OMERO metadata), segmentations, and meshes configure automatically.
- On **`neurodesktop`**, **`preclinicaldesktop`**, **`moleculardesktop`**, and **`mrseqdesktop`**, double-click a `.nii` or `.nii.gz` file in JupyterLab's file browser to open it in NiiVue (and on **`neurodesktop`**, right-click and choose **Open in FreeBrowse**).
- On **`datadesktop`** and **`omopdesktop`**, double-click a `.parquet`, `.xlsx` or SQLite (`.db`, `.sqlite`) file to see it as a table: sort, filter, column statistics, and export to CSV, Excel, Parquet or JSON Lines. A workbook's sheets and a database's tables are tabs.

In NiiVue:

- **More than one file:** open the first, then use **Overlay** for a map on an image, a tractogram on an image, or a
  `.annot` or `.curv` file on a surface. Those last two do not open on their own.
- **A DICOM series:** a double-click shows that one slice. Use **Add Image > DICOM Folder** for the whole series. It reads the
  files directly in the folder, not in its subfolders. For dynamic PET, **View > Multiplanar + Timeseries** adds the curve of one voxel.
- **PET over CT:** convert both to NIfTI first. A DICOM file chosen under **Overlay** fails without a message.
- **PET shows solid white:** the display range comes from the first frame, which is empty before the tracer arrives. Choose
  **ColorScale > Volume > Auto** on a later frame.
- **PET values are not SUV.** DICOM PET shows the units stored in the file. ECAT (`.v`) leaves out the calibration
  factor, so its values are too small by that factor; `nibabel.ecat.load` applies it.
- **CIFTI** (`.dscalar.nii`, `.dtseries.nii`, `.dlabel.nii`) is refused on a surface, because this viewer ignores which vertex each
  value belongs to and would draw a scrambled map. In a notebook, `ipyniivue` draws it (`NiiVue().load_meshes` with `layers`).
  Dropping such a file on a surface can open it as a separate, meaningless 1 x 1 x 1 volume.
- **Large tractograms** need about 16 times their file size in graphics memory. One of 36 MB loaded in our test and one of
  72 MB was refused with a message. Open one bundle, or fewer streamlines.
- **TIFF** is under **Open With** because calibrated ImageJ stacks are drawn with the wrong voxel size: a 0.1 x 0.1 x 0.2 mm
  stack is stretched along z.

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

The image viewers draw in the browser with WebGL2; the table viewer does not need
it. All viewers keep local data behind the notebook server's login.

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
- **NiiVue** serves its own JavaScript at
  `<session URL>/lab/extensions/@niivue/jupyter/static/`. Upstream serves
  those packaged files without a login. They are the code anyone can
  download from PyPI, never a user's file.
- **FreeBrowse** is an application in a frame at `<session URL>/freebrowse/`,
  behind the notebook server's login. It serves only its packaged files.
- **Neuroglancer** is an application in a frame at `<session URL>/neuroglancer/`,
  behind the notebook server's login. It serves only its packaged files and
  loads local OME-Zarr / N5 / Precomputed / NIfTI / mesh datasets from
  same-origin `<session URL>/files/`.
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

**One default viewer.** FreeBrowse registers itself as the default for NIfTI
files and so does NiiVue. The FreeBrowse build changes its registration to
`.nvd` only. The build stops if upstream moves that line. NiiVue claims `.nvd`
as well, and in the image a double-click opens NiiVue; FreeBrowse is under
**Open With**.

**The NiiVue patch.** `components/jupyterlab-niivue/patch_niivue.py` changes the
wheel's built JavaScript. It registers the tractography types, which upstream
draws but does not tell JupyterLab about, and it replaces failures that showed wrong or
no data with a message. Each edit says why. The build stops if upstream
moves the text, so check on an update whether upstream has fixed the cause and
drop the edits it no longer needs.

## Updating

| What | Where | How |
| --- | --- | --- |
| jupyterlab-niivue | `JUPYTERLAB_NIIVUE_VERSION` in `docker-bake.hcl` | Renovate proposes the version. Update `JUPYTERLAB_NIIVUE_SHA256` from the wheel's SHA-256 on PyPI, and review `patch_niivue.py` |
| The table viewer, openpyxl, xlsxwriter | `components/jupyterlab-tabular-viewer/requirements.in` | Renovate proposes the versions. Run `./lock`. The build stops if the patch no longer fits |
| FreeBrowse | `FREEBROWSE_COMMIT` in `docker-bake.hcl` | Renovate proposes the fork's new commits |
| Neuroglancer | `NEUROGLANCER_COMMIT` in `docker-bake.hcl` | Renovate tracks `google/neuroglancer` `master` |
| Node.js for the viewer builds | `NODE_VERSION` (shared with `acp-adapters`) | Renovate |

FreeBrowse and Neuroglancer are built against the JupyterLab in
`components/jupyter-env`, so a JupyterLab update rebuilds them. `npm ci`
installs exact lock files for Neuroglancer and its JupyterLab extension.

## Checks

```sh
docker buildx bake astra-viewer-test jupyterlab-niivue-test jupyterlab-freebrowse-test jupyterlab-neuroglancer-test jupyterlab-tabular-viewer-test
python3 -m pytest components --ref scidesktop --component astra-viewer
python3 -m pytest components --ref neurodesktop --component jupyterlab-niivue --component jupyterlab-freebrowse
python3 -m pytest components --ref microdesktop --component jupyterlab-neuroglancer
python3 -m pytest components --ref datadesktop --component jupyterlab-tabular-viewer
python3 -m pytest components --ref omopdesktop --component jupyterlab-tabular-viewer
```

The build tests and the image tests run the same checks, `test/viewer-check.py`;
the image tests run them in a session under a nested URL with JupyterHub's
Content-Security-Policy. The checks cover what JupyterLab needs to open a file or OME-Zarr store: the
extension is offered to the page, its code and application assets are served,
and a NIfTI file (plus an OME-Zarr v0.4 store with `.zattrs`/`.zgroup`/`.zarray`
dotfiles for Neuroglancer) comes back unchanged behind the login. The table viewer's
image tests also check values, each size limit, and that JupyterLab starts when
the viewer cannot be imported. End-to-end
WebGL2 rendering is verified in headless Chrome by `./test/browser-smoke.sh`.

## Licences

| What | Licence | In the image |
| --- | --- | --- |
| ASTRA Viewer (`astra-viewer`) | MIT, ported from `neurodesk/neurodesktop` | `/opt/astra-viewer/LICENSE` |
| jupyterlab-niivue | BSD-2-Clause | `/opt/jupyterlab-niivue/lib/jupyterlab_niivue-*.dist-info/licenses/LICENSE` |
| FreeBrowse | BSD-2-Clause (Martinos Center, MGH); its Jupyter extension declares MIT | `/opt/jupyterlab-freebrowse/LICENSE` |
| Neuroglancer | Apache-2.0 (Google LLC) | `/opt/jupyterlab-neuroglancer/LICENSE` |
| jupyterlab-tabular-data-viewer-extension (modified) | BSD-3-Clause | `/opt/jupyterlab-tabular-viewer/lib/jupyterlab_tabular_data_viewer_extension-*.dist-info/licenses/LICENSE` |
| openpyxl, et_xmlfile | MIT; et_xmlfile holds code under the Python licence | `/opt/jupyterlab-tabular-viewer/lib/{openpyxl,et_xmlfile}-*.dist-info/LICENCE.*` |
| xlsxwriter | BSD-2-Clause | `/opt/jupyterlab-tabular-viewer/lib/xlsxwriter-*.dist-info/licenses/` |
