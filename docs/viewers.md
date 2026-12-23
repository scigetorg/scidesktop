# Viewers: ASTRA, FreeBrowse, Neuroglancer and NiiVue in JupyterLab

File and provenance viewers are standalone components in `components/` built
in their own `/opt/<component>` folders outside `/opt/conda` (with
`astra-viewer` adding a `.pth` pointer so notebooks on `/opt/conda` can import
`neurodesk_astra_view`):

| Component | Included in | What it is | Opens |
| --- | --- | --- | --- |
| `astra-viewer` | `scidesktop` (all images) | Read-only, universe-aware ASTRA provenance viewer (`neurodesk_astra_view` anywidget + Jupyter server extension + `scidesktop-astra-viewer` JupyterLab extension) | `astra.yaml` and `*.astra.yaml` on double-click (with universe picker and run-evidence refresh), plus `from neurodesk_astra_view import AstraView` in notebooks |
| `jupyterlab-freebrowse` | `neurodesktop` | [FreeBrowse](https://github.com/neurodesk/freebrowse), built from Neurodesk's fork at a pinned commit | `.nvd` NiiVue documents, `.nii` and `.nii.gz` through **Open With** or **Open in FreeBrowse** |
| `jupyterlab-neuroglancer` | `microdesktop`, `dermdesktop` | [Google Neuroglancer](https://github.com/google/neuroglancer) standalone WebGL2 client at a pinned commit, with a TIFF reader of ours | TIFF images (`.tif`, `.tiff`, `.ome.tif`) and whole slides (`.svs`, `.ndpi`) on double-click; **OME-Zarr** (Zarr v2 & v3), **N5**, and **Precomputed** folders via right-click → **Open in Neuroglancer** (or right-clicking `.zattrs`/`.zgroup`/`.zarray`/`zarr.json`/`attributes.json` → **Open Dataset in Neuroglancer**); `.ngstate` on double-click; `.nii`, `.nii.gz`, `.vtk`, `.obj`, `.swc` via **Open With**; blank viewer via the **Neuroglancer** launcher tile |
| `jupyterlab-niivue` | `neurodesktop`, `dermdesktop`, `preclinicaldesktop`, `moleculardesktop`, `mrseqdesktop` | [jupyterlab-niivue](https://github.com/niivue/niivue-vscode/tree/main/apps/jupyter), the NiiVue viewer: the wheel from PyPI with a small patch | On double-click: images (`.nii`, `.nii.gz`, `.mgz`, `.dcm`, and others such as `.nrrd.dcm` and `.mif`); surfaces (`.gii`, `.pial`, `.inflated`); tractograms (`.trk`, `.tck`, `.trx`, `.tt.gz`); `.nvd` NiiVue documents. TIFF stacks through **Open With** |

## Using them

- On **`microdesktop`** and **`dermdesktop`**, right-click any `.ome.zarr`, `.zarr`, `.n5`, or Precomputed dataset folder in JupyterLab's file browser and choose **Open in Neuroglancer**, or click the **Neuroglancer** launcher tile to inspect remote or local datasets. Neuroglancer uses `type: "auto"` so multi-channel OME-Zarr microscopy and dermatopathology volumes (with OMERO metadata), segmentations, and meshes configure automatically.
- On **`microdesktop`** and **`dermdesktop`**, double-click a TIFF image or a whole slide. [TIFF images and slides](#tiff-images-and-slides) says what to expect.
- On **`neurodesktop`**, **`preclinicaldesktop`**, **`moleculardesktop`**, and **`mrseqdesktop`**, double-click a `.nii` or `.nii.gz` file in JupyterLab's file browser to open it in NiiVue (and on **`neurodesktop`**, right-click and choose **Open in FreeBrowse**).
- On **`dermdesktop`**, double-click a `.dcm` file to open it in NiiVue: a dermoscopy or clinical photograph in its own colours, or a multi-frame OCT scan as slices and a 3D rendering. NiiVue converts the file in the browser.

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

**A DICOM whole-slide image is not shown as a slide.** NiiVue reads the frames
of a file as the slices of a volume. The frames of a whole-slide image
(modality `SM`) are tiles, so it draws the tiles as a stack, without a
warning. Convert the slide to OME-Zarr and open it in Neuroglancer, or read it
with `openslide` or `pydicom` in the Dermatology kernel.

All viewers draw in the browser with WebGL2 and keep local data behind the
notebook server's login (`/files/`).

### TIFF images and slides

Neuroglancer cannot read TIFF. The component's server extension decodes only the tiles on
screen, so a slide of many gigabytes opens as fast as a small image.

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

**One default viewer.** JupyterLab's image viewer claims TIFF files, and the
last viewer to claim a type is its default. The Neuroglancer extension waits
for the image viewer to load, so it is always the last. FreeBrowse registers itself as the default for NIfTI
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
| FreeBrowse | `FREEBROWSE_COMMIT` in `docker-bake.hcl` | Renovate proposes the fork's new commits |
| tifffile and imagecodecs, for Neuroglancer | `components/jupyterlab-neuroglancer/requirements.in` | Renovate proposes the version; run `./lock` there |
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
| tifffile, imagecodecs | BSD-3-Clause; imagecodecs bundles codec libraries under their own licences | `/opt/jupyterlab-neuroglancer/lib/*.dist-info/licenses/` |
