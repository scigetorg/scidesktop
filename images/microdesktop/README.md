# microdesktop

scidesktop for microscopy: the same JupyterLab, desktop, Apptainer, Lmod and
sciget, narrowed to the microscopy catalog and paired with Neuroglancer, NiiVue,
H5Web, microscopy coding-agent instructions, an optional OpenMetadata launcher
tile, and a locked Python bioimaging kernel.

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
  the Neuroglancer launcher tile. Double-click HDF5 files (`.h5`, `.hdf5`,
  `.nc`, `.nc4`, `.h5ad`) to inspect datasets and plots in **H5Web** without
  starting a kernel. See
  [docs/viewers.md](../../docs/viewers.md). When configured by the operator,
  `microdesktop` also exposes optional **WEBKNOSSOS**
  (`SCIDESKTOP_WEBKNOSSOS_URL` via
  `/etc/scidesktop/launcher-links.d/webknossos.json`) and **OpenMetadata**
  (`SCIDESKTOP_OPENMETADATA_URL` via
  `/etc/scidesktop/launcher-links.d/openmetadata.json`) launcher tiles.
- **Microscopy Python kernel.** The `Microscopy (Python 3.13)` kernel at
  `/opt/microscopy-env` provides `numpy`, `scipy`, `pandas`, `scikit-image`,
  `scikit-learn`, `matplotlib`, `seaborn`, `dask`, `xarray`, `imageio`,
  `tifffile`, `imagecodecs`, `h5py` (HDF5 / Imaris / NeXus), `mrcfile`
  (MRC2014 cryo-EM and tomography volumes), `zarr`, `ome-zarr`, `bioio`
  (`bioio-ome-tiff`, `bioio-ome-zarr`, `bioio-tifffile`, `bioio-nd2`,
  `bioio-lif`), `czifile`, `nd2`, `liffile`, `anybioimage` and `watermark`.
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
- **Coding agents & microscopy guidance.** `codex`, `claude`, `agy` and
  `opencode` in terminals, and the **scigent.ai** launcher tile.
  `microscopy-agents` seeds microscopy-specific instructions (`AGENTS.md` /
  `CLAUDE.md`) covering the bioimaging kernel, viewers, data transfers,
  Linux-compatible tool alternatives, instrument-control scope, institutional
  AI data-handling guidance, local/sovereign LLM preference, and workflow
  provenance (`scigethelpers cite`, Nextflow `-profile apptainer,provenance`).
  See [docs/coding-agents.md](../../docs/coding-agents.md).

## Architecture, scope and deployment notes

- **Modular, portable container architecture vs. monolithic VMs (SR-01).**
  Unlike monolithic virtual machine desktops such as the Characterisation
  Virtual Laboratory (CVL) that bundle every desktop tool into a single mutable
  OS image, `microdesktop` is assembled from immutable, independently tested
  OCI components (`scidesktop` base + microscopy viewers, locked kernel, and
  catalog wiring) while heavy domain applications run on demand as rootless
  Apptainer containers via `sciget` or EESSI/CVMFS. The same pinned image runs
  consistently across multi-user Kubernetes/JupyterHub deployments, HPC
  environments, and local workstations, and component updates rebuild only the
  changed layers.
- **Running alongside Windows facility PCs (UC2).** Microscopy facilities
  typically operate Windows acquisition workstations. Researchers can access
  `microdesktop` directly from a standard web browser against a hosted
  JupyterHub/Kubernetes deployment with zero local Linux installation, or run
  the identical container image locally on a Windows PC using Docker Desktop
  with WSL2—preserving the exact same kernel versions, viewers, and tool
  catalogs across facility and cloud sessions.
- **Open, Linux-compatible alternatives to proprietary and Windows-only
  software (SW-05).** Commercial/proprietary packages such as **Avizo / Amira**
  (which offer Linux installers from Thermo Fisher but cannot be bundled in an
  open container image due to commercial licensing and redistribution
  restrictions) and Windows-only facility packages such as **TIMA** are not
  included in `microdesktop`. Recommended open, Linux-compatible alternatives:
  - *Avizo / Amira (3D volumetric visualization, segmentation, tomography):*
    **Tomviz**, **TomoPy + ASTRA Toolbox**, **ParaView**, **3D Slicer**, and
    **napari** (alongside Fiji/ImageJ2 via `sciget`).
  - *TIMA (Windows-only automated mineralogy, EDS/XRF spectral analysis,
    multimodal spatial correlation):* **HyperSpy** (TEM/SEM/EDS/EELS spectral
    analysis), **PyMca** (XRF/EDS spectroscopy), and **QGIS** (2D multimodal
    spatial registration and mineral phase mapping).
- **Instrument-control software is out of scope (SW-08).** Microscope
  acquisition and hardware-control software—such as **SerialEM** (Windows-only
  instrument acquisition), vendor acquisition suites, and real-time stage, beam,
  or camera drivers—cannot run inside `microdesktop` because containerized VRE
  sessions have no direct access to microscope hardware or vendor acquisition
  interfaces. Acquire raw data on the facility instrument workstation and
  transfer datasets into `microdesktop` (via Clowder, Globus, DataLad, `rclone`,
  `rsync`, or `sftp`) for reconstruction, visualization, and analysis.

## Building and running

From the repository root:

```sh
docker buildx bake microdesktop       # builds scidesktop and the components, then microdesktop:latest
docker run --rm -p 8888:8888 --shm-size=2g -e JUPYTER_TOKEN=microdesktop \
    -v microdesktop-home:/home/jovyan \
    --security-opt seccomp=unconfined --security-opt apparmor=unconfined microdesktop
./test/image-smoke.sh microdesktop    # the base's end-to-end checks and each component's
```

The `-v microdesktop-home:/home/jovyan` mount keeps your home directory
persistent across local restarts (omitting `-v` makes `$HOME` ephemeral on
`docker run --rm`). Open <http://localhost:8888/lab?token=microdesktop>. In a
terminal: `sciget find`, then `sciget install nextpyp/<version>`.

## What is here

Only the assembly: this image is `scidesktop` (which already includes Slurm +
`jupyterlab-slurm`, VS Code with `vscode-core`, DataLad, workflow engines with
opt-in Nextflow provenance, VirtualGL, `scigethelpers`, coding agents, ACP
adapters, T3 Code and T3 Connect) plus the microscopy components:

| Component | What it adds |
| --- | --- |
| `sciget-microscopy` | narrows sciget to the microscopy catalog |
| `jupyterlab-neuroglancer` | Neuroglancer WebGL2 viewer for TIFF, OME-Zarr, N5, Precomputed and microscopy volumes |
| `jupyterlab-niivue` | NiiVue for TIFF images and stacks under **Open With** and for NIfTI and DICOM files |
| `jupyterlab-h5web` | [H5Web](../../docs/viewers.md) JupyterLab viewer for HDF5 files (`.h5`, `.hdf5`, `.nc`, `.nc4`, `.h5ad`) |
| `openmetadata-link` | optional OpenMetadata launcher tile (`SCIDESKTOP_OPENMETADATA_URL`) |
| `microscopy-env` | locked Python 3.13 microscopy kernel (`/opt/microscopy-env`, including `h5py` and `mrcfile`) and optional `SCIDESKTOP_WEBKNOSSOS_URL` tile |
| `microscopy-agents` | coding-agent instructions (`AGENTS.md` / `CLAUDE.md`) for microscopy workflows, Linux alternatives, AI governance guidance, and provenance |
| `clowder` | Clowder v1/v2 data pull/push CLI (`/opt/clowder`) and optional `SCIDESKTOP_CLOWDER_URL` launcher tile |
| `jupyterlab-clowder` | JupyterLab Clowder Data Sync panel (`/opt/jupyterlab-clowder`) wrapping `clowder` |

The microscopy tools are whatever the catalog publishes; none is listed in
this repository. See [docs/images.md](../../docs/images.md) for what an image
may change and how base changes are contributed.
