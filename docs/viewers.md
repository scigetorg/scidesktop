# Viewers: ASTRA, FreeBrowse, Neuroglancer and NiiVue in JupyterLab

File and provenance viewers are standalone components in `components/` built
in their own `/opt/<component>` folders outside `/opt/conda` (with
`astra-viewer` adding a `.pth` pointer so notebooks on `/opt/conda` can import
`neurodesk_astra_view`):

| Component | Included in | What it is | Opens |
| --- | --- | --- | --- |
| `astra-viewer` | `scidesktop` (all images) | Read-only, universe-aware ASTRA provenance viewer (`neurodesk_astra_view` anywidget + Jupyter server extension + `scidesktop-astra-viewer` JupyterLab extension) | `astra.yaml` and `*.astra.yaml` on double-click (with universe picker and run-evidence refresh), plus `from neurodesk_astra_view import AstraView` in notebooks |
| `jupyterlab-freebrowse` | `neurodesktop` | [FreeBrowse](https://github.com/neurodesk/freebrowse), built from Neurodesk's fork at a pinned commit | `.nvd` NiiVue documents on double-click; `.nii` and `.nii.gz` through **Open With** or **Open in FreeBrowse** |
| `jupyterlab-neuroglancer` | `microdesktop`, `dermdesktop` | [Google Neuroglancer](https://github.com/google/neuroglancer) standalone WebGL2 client at a pinned commit | **OME-Zarr** (Zarr v2 & v3), **N5**, and **Precomputed** folders via right-click → **Open in Neuroglancer** (or right-clicking `.zattrs`/`.zgroup`/`.zarray`/`zarr.json`/`attributes.json` → **Open Dataset in Neuroglancer**); `.ngstate` on double-click; `.nii`, `.nii.gz`, `.vtk`, `.obj`, `.swc` via **Open With**; blank viewer via the **Neuroglancer** launcher tile |
| `jupyterlab-niivue` | `neurodesktop`, `preclinicaldesktop`, `moleculardesktop`, `mrseqdesktop` | [jupyterlab-niivue](https://github.com/niivue/niivue-vscode/tree/main/apps/jupyter), the NiiVue viewer: the wheel from PyPI, unmodified | `.nii` and `.nii.gz` on double-click |

## Using them

- On **`microdesktop`** and **`dermdesktop`**, right-click any `.ome.zarr`, `.zarr`, `.n5`, or Precomputed dataset folder in JupyterLab's file browser and choose **Open in Neuroglancer**, or click the **Neuroglancer** launcher tile to inspect remote or local datasets. Neuroglancer uses `type: "auto"` so multi-channel OME-Zarr microscopy and dermatopathology volumes (with OMERO metadata), segmentations, and meshes configure automatically.
- On **`neurodesktop`**, **`preclinicaldesktop`**, **`moleculardesktop`**, and **`mrseqdesktop`**, double-click a `.nii` or `.nii.gz` file in JupyterLab's file browser to open it in NiiVue (and on **`neurodesktop`**, right-click and choose **Open in FreeBrowse**).

All viewers draw in the browser with WebGL2 and keep local data behind the
notebook server's login (`/files/`).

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
  pixels it does not open. Convert it, or use OME-Zarr in Neuroglancer.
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

**One default viewer.** FreeBrowse registers itself as the default for NIfTI
files and so does NiiVue. The FreeBrowse build changes its registration to
`.nvd` only, as neurodesktop does, so the two never compete. The build stops
if upstream moves that line.

## Updating

| What | Where | How |
| --- | --- | --- |
| jupyterlab-niivue | `JUPYTERLAB_NIIVUE_VERSION` in `docker-bake.hcl` | Renovate proposes the version. Update `JUPYTERLAB_NIIVUE_SHA256` from the wheel's SHA-256 on PyPI |
| FreeBrowse | `FREEBROWSE_COMMIT` in `docker-bake.hcl` | Renovate proposes the fork's new commits |
| Neuroglancer | `NEUROGLANCER_COMMIT` in `docker-bake.hcl` | Renovate tracks `google/neuroglancer` `master` |
| Node.js for the viewer builds | `NODE_VERSION` (shared with `acp-adapters`) | Renovate |

FreeBrowse and Neuroglancer are built against the JupyterLab in
`components/jupyter-env`, so a JupyterLab update rebuilds them. `npm ci`
installs exact lock files for Neuroglancer and its JupyterLab extension.

## Checks

```sh
docker buildx bake astra-viewer-test jupyterlab-niivue-test jupyterlab-freebrowse-test jupyterlab-neuroglancer-test
python3 -m pytest components --ref scidesktop --component astra-viewer
python3 -m pytest components --ref neurodesktop --component jupyterlab-niivue --component jupyterlab-freebrowse
python3 -m pytest components --ref microdesktop --component jupyterlab-neuroglancer
```

The build tests and the image tests run the same checks, `test/viewer-check.py`;
the image tests run them in a session under a nested URL with JupyterHub's
Content-Security-Policy. The checks cover what JupyterLab needs to open a file or OME-Zarr store: the
extension is offered to the page, its code and application assets are served,
and a NIfTI file (plus an OME-Zarr v0.4 store with `.zattrs`/`.zgroup`/`.zarray`
dotfiles for Neuroglancer) comes back unchanged behind the login. End-to-end
WebGL2 rendering is verified in headless Chrome by `./test/browser-smoke.sh`.

## Licences

| What | Licence | In the image |
| --- | --- | --- |
| ASTRA Viewer (`astra-viewer`) | MIT, ported from `neurodesk/neurodesktop` | `/opt/astra-viewer/LICENSE` |
| jupyterlab-niivue | BSD-2-Clause | `/opt/jupyterlab-niivue/lib/jupyterlab_niivue-*.dist-info/licenses/LICENSE` |
| FreeBrowse | BSD-2-Clause (Martinos Center, MGH); its Jupyter extension declares MIT | `/opt/jupyterlab-freebrowse/LICENSE` |
| Neuroglancer | Apache-2.0 (Google LLC) | `/opt/jupyterlab-neuroglancer/LICENSE` |
| jupyter-islide | MIT | `/opt/dermatology-env/lib/python3.*/site-packages/jupyter_islide-*.dist-info/licenses/LICENSE` |
