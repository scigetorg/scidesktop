# microdesktop

scidesktop for microscopy: the same JupyterLab, desktop, Apptainer, Lmod and
sciget, narrowed to the microscopy catalog and paired with Neuroglancer, NiiVue and
a locked Python bioimaging kernel.

- **Tools.** `sciget find` lists the `microscopy` catalog; `sciget install
  <tool>/<version>` downloads a tool's container and writes its module; choose
  **Applications** in JupyterLab or **Apps (sciget)** on the desktop taskbar to
  start a tool. See
  [Tool catalogs](../../docs/images.md#tool-catalogs).
- **Viewers.** Double-click a TIFF image (`.tif`, `.tiff`, `.ome.tif`) or a whole
  slide (`.svs`, `.ndpi`) to stream tiles in Neuroglancer. To use NiiVue for a
  TIFF, right-click the file and choose **Open With** → **NiiVue Viewer**.
  NiiVue streams tiles when the TIFF is at least 64 MiB or its size is
  unknown. It loads smaller TIFFs into the browser as volumes. It also opens
  NIfTI, DICOM, Zeiss LSM and NumPy (`.npy`, `.npz`) files on double-click.
  For NIfTI or mesh files, use **Open With** → **Neuroglancer** to switch
  viewers. Open OME-Zarr, N5 and Precomputed folders from the file browser's menu or
  the Neuroglancer launcher tile. See
  [docs/viewers.md](../../docs/viewers.md). When `SCIDESKTOP_WEBKNOSSOS_URL` is
  configured by the operator, `microdesktop` also exposes a **WEBKNOSSOS**
  launcher tile (via `/etc/scidesktop/launcher-links.d/webknossos.json`).
- **Microscopy Python kernel.** The `Microscopy (Python 3.13)` kernel at
  `/opt/microscopy-env` provides `numpy`, `scipy`, `pandas`, `scikit-image`,
  `scikit-learn`, `matplotlib`, `seaborn`, `dask`, `xarray`, `imageio`,
  `tifffile`, `imagecodecs`, `zarr`, `ome-zarr`, `bioio` (`bioio-ome-tiff`,
  `bioio-ome-zarr`, `bioio-tifffile`, `bioio-nd2`, `bioio-lif`), `czifile`,
  `nd2`, `liffile`, `anybioimage` and `watermark`.
- **Zeiss, Nikon and Leica files.** `BioImage("cells.nd2")` and
  `BioImage("cells.lif")` read ND2 and LIF. For CZI use `czifile`, because
  bioio's CZI plugin is GPL and not included. `czifile.imread("cells.czi")`
  returns the first scene only; for the others:

  ```python
  import czifile
  with czifile.CziFile("cells.czi") as czi:
      images = [czi.scenes[key].asarray() for key in czi.scenes]
  ```
- **Image viewer in a notebook.** `anybioimage` shows channels, z and time,
  lays label masks over the image, and returns the regions you draw:

  ```python
  from anybioimage import BioImageViewer
  from bioio import BioImage
  viewer = BioImageViewer()
  viewer.set_image(BioImage("cells.nd2"))
  viewer            # draw rectangles, polygons or points
  viewer.rois_df    # in the next cell: the rectangles as a table
  ```
- **Clowder data transfer (v1 and v2).** The `clowder` CLI pulls and pushes
  datasets and nested folders against NCSA Clowder v1 (`/api/...`) and Clowder
  v2 (`/api/v2/...`) servers with profile management (`clowder profile add`),
  API version detection (`clowder check`), atomic per-file downloads with local
  transfer receipts (`.clowder-state.json`), optional metadata sidecar export
  (`--metadata`), and opt-in ZIP64 OME-Zarr archiving/extraction
  (`--archive-zarr` / `--extract-zarr`). On Clowder v1, read-only accounts
  without dataset-edit permission fall back to each file's immediate leaf folder
  name because v1's `/folders` endpoint requires edit permission. When
  `SCIDESKTOP_CLOWDER_URL` is configured by the operator, `microdesktop` also
  exposes a **Clowder** launcher tile (via
  `/etc/scidesktop/launcher-links.d/clowder.json`). The **Clowder Data Sync**
  JupyterLab extension (`jupyterlab-clowder`) adds a Launcher tile and panel
  under *Scidesktop* for browsing datasets, starting and cancelling background
  pull/push transfers, and opening pulled OME-Zarr stores directly in
  Neuroglancer.
- **Coding agents.** `codex`, `claude` and `opencode` in terminals, and the
  **scigent.ai** launcher tile. See
  [docs/coding-agents.md](../../docs/coding-agents.md).

## Building and running

From the repository root:

```sh
docker buildx bake microdesktop       # builds scidesktop and the components, then microdesktop:latest
docker run --rm -p 8888:8888 --shm-size=2g -e JUPYTER_TOKEN=microdesktop \
    --security-opt seccomp=unconfined --security-opt apparmor=unconfined microdesktop
./test/image-smoke.sh microdesktop    # the base's end-to-end checks and each component's
```

Open <http://localhost:8888/lab?token=microdesktop>. In a terminal:
`sciget find`, then `sciget install nextpyp/<version>`.

## What is here

Only the assembly: this image is `scidesktop` (which already includes Slurm +
`jupyterlab-slurm`, VS Code with `vscode-core`, DataLad, workflow engines,
VirtualGL, `scigethelpers`, coding agents, ACP adapters, T3 Code and T3
Connect) plus the microscopy components:

| Component | What it adds |
| --- | --- |
| `sciget-microscopy` | narrows sciget to the microscopy catalog |
| `jupyterlab-neuroglancer` | Neuroglancer WebGL2 viewer for TIFF, OME-Zarr, N5, Precomputed and microscopy volumes |
| `jupyterlab-niivue` | NiiVue for TIFF images and stacks under **Open With** and for NIfTI and DICOM files |
| `microscopy-env` | locked Python 3.13 microscopy kernel (`/opt/microscopy-env`) |
| `clowder` | Clowder v1/v2 data pull/push CLI (`/opt/clowder`) and optional `SCIDESKTOP_CLOWDER_URL` launcher tile |
| `jupyterlab-clowder` | JupyterLab Clowder Data Sync panel (`/opt/jupyterlab-clowder`) wrapping `clowder` |

The microscopy tools are whatever the catalog publishes; none is listed in
this repository. See [docs/images.md](../../docs/images.md) for what an image
may change and how base changes are contributed.
