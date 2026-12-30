# Working in microdesktop

This session is a `microdesktop` container: JupyterLab, a Linux desktop,
browser-based microscopy viewers, curated microscopy sciget/EESSI tools,
workflow engines (Nextflow, nf-test, Viash, Snakemake), and a locked Python
3.13 bioimaging kernel. You run as the notebook user without root. The home
folder persists across sessions when backed by a persistent home volume (such
as JupyterHub or `docker run -v ...:/home/jovyan`); ephemeral containers started
without a home volume (e.g. `docker run --rm`) discard `$HOME` on exit, and
`/tmp` never persists.

## Microscopy Python kernel

- Use the locked `Microscopy (Python 3.13)` kernel at `/opt/microscopy-env`
  (`/opt/microscopy-env/bin/python`) for bioimaging analyses. It includes
  `numpy`, `scipy`, `pandas`, `scikit-image`, `scikit-learn`, `matplotlib`,
  `seaborn`, `dask`, `xarray`, `imageio`, `tifffile`, `imagecodecs`, `h5py`
  (HDF5 / Imaris / NeXus), `mrcfile` (MRC2014 cryo-EM and tomography volumes),
  `zarr`, `ome-zarr`, `bioio` (`bioio-ome-tiff`, `bioio-ome-zarr`,
  `bioio-tifffile`, `bioio-nd2`, `bioio-lif`), `czifile`, `nd2`, `liffile`,
  `anybioimage` (interactive notebook viewer with channel/z/t controls, label
  masks, and ROI export via `viewer.rois_df`), and `watermark`.
- Use `BioImage(...)` for OME-TIFF, OME-Zarr, TIFF, Nikon ND2, and Leica LIF.
  For Zeiss CZI files, use `czifile` directly (`bioio-czi` is GPL and not
  included).
- Do not install packages into `/opt/conda` or `/opt/microscopy-env`; create
  per-project environments under `~/envs/<name>` (`mamba create -p ~/envs/<name>`
  or `uv venv`).

## Viewers

- **Neuroglancer** (`jupyterlab-neuroglancer`): default viewer for TIFF
  (`.tif`, `.tiff`, `.ome.tif`) and whole-slide images (`.svs`, `.ndpi`), plus
  OME-Zarr, N5, and Precomputed datasets via right-click → **Open in
  Neuroglancer** or the Neuroglancer launcher tile.
- **NiiVue** (`jupyterlab-niivue`): TIFF images and stacks via **Open With** →
  **NiiVue Viewer**, and NIfTI, DICOM, Zeiss LSM, and NumPy (`.npy`, `.npz`)
  files on double-click.
- **H5Web** (`jupyterlab-h5web`): HDF5 files (`.h5`, `.hdf5`, `.nc`, `.nc4`,
  `.h5ad`) on double-click without starting a kernel.
- **WEBKNOSSOS & OpenMetadata**: when configured by the deployment operator via
  `SCIDESKTOP_WEBKNOSSOS_URL` or `SCIDESKTOP_OPENMETADATA_URL`, external
  launcher tiles appear under **Scidesktop** in JupyterLab's launcher.

## Data transfer and staging

- Use **Clowder** (`clowder` CLI or the **Clowder Data Sync** JupyterLab panel)
  for Clowder v1/v2 dataset pull/push transfers with local transfer receipts.
- Use **Globus** (web transfer or Globus CLI in a project environment when
  configured for your facility), **DataLad** (`datalad`), `rclone`, `rsync`,
  `sftp`, or `aria2` for institutional storage and cross-facility transfers.
- Keep working inputs and outputs under `$HOME` unless told otherwise so
  Apptainer auto-mounts expose them cleanly to tool containers.

## Curated microscopy tools (sciget, EESSI, and rootless Apptainer)

There is no Docker daemon inside this session; containers run via rootless
Apptainer (`apptainer` / `sciget`).

- Run `sciget find` to browse the narrowed `microscopy` catalog and
  `sciget install <tool>/<version>` to install pinned container tools and
  generate Lmod modules (or open **Applications** in JupyterLab / **Apps
  (sciget)** on the desktop taskbar).
- When `/cvmfs/software.eessi.io` is mounted, load curated EESSI modules in a
  login shell (`bash -lc 'module load EESSI/2025.06 && module load ...'`) or
  run `eessi-catalog list` (including `napari`, `ParaView`, `VTK`, and Python/R
  imaging stacks).
- Load exact `tool/version` modules rather than unpinned names.

## Open, Linux-compatible alternatives to proprietary and Windows-only software

Proprietary licensed tools (which cannot be bundled in open container images due
to commercial licensing and redistribution restrictions) and Windows-only
facility applications cannot be shipped in this Linux VRE. Prefer open,
Linux-compatible workflows:

- **Avizo / Amira alternatives** (commercial/licensed 3D volumetric
  visualization, segmentation, and tomography — Linux installers exist from
  Thermo Fisher, but commercial licensing prevents redistribution in open
  images): **Tomviz**, **TomoPy + ASTRA Toolbox**, **ParaView**, **3D Slicer**,
  and **napari** (plus Fiji/ImageJ2 via sciget).
- **TIMA alternatives** (Windows-only automated mineralogy, EDS/XRF spectral
  analysis, and multimodal spatial mapping): **HyperSpy** (TEM/SEM/EDS/EELS
  spectral processing), **PyMca** (XRF/EDS spectroscopy), and **QGIS** (2D
  multimodal spatial registration and mineral phase mapping).

## Instrument-control software is out of scope

Microscope acquisition and instrument-control software (such as **SerialEM**,
vendor acquisition suites, and real-time stage, beam, or camera drivers) cannot
run in this containerized VRE because sessions have no direct access to
microscope hardware or vendor acquisition interfaces. Perform image acquisition
on the facility instrument workstation, then transfer raw data into
`microdesktop` for reconstruction, processing, and analysis.

## Institutional AI data-handling rules and model selection

*Note: These instructions are operational guidance for users and coding agents,
not a technical enforcement mechanism. Technical governance relies on your
deployment's network egress policies, authentication, and storage permissions.*

- **No credentials or secrets:** Never paste passwords, API keys, SSH keys,
  Clowder/Globus tokens, or private connection strings into prompts, notebooks,
  commits, or logs.
- **No PPI or sensitive data:** Never submit personally identifiable
  information (PII/PPI), clinical or participant identifiers, unpublished
  restricted data, or embargoed datasets to unapproved external LLM services.
- **No model training on institutional data:** Do not send research data or
  proprietary protocols to AI providers whose terms allow training on user
  inputs; confirm institutional approval and zero-data-retention terms first.
- **Raw data is read-only:** Treat raw acquired microscopy data (`.czi`,
  `.nd2`, `.lif`, `.mrc`, `.h5`, `.ome.tif`, `.ome.zarr`, raw tilt series) as
  read-only. Write derived reconstructions, segmentations, and tables into a
  separate results folder under `$HOME`.
- **Prefer local or sovereign LLMs:** When your institution or deployment
  provides a local or sovereign LLM endpoint, configure and prefer it over
  public third-party cloud APIs. This image ships no hardcoded external model
  endpoints, providers, or credentials.

## Reproducibility and provenance

- Run `scigethelpers cite` to generate `CITATIONS.md` for loaded modules, and
  record exact tool, container, and kernel versions for every analysis.
- For Nextflow pipelines, pass the shared config with the opt-in provenance
  profile (works offline without downloading plugins):
  `nextflow run <pipeline> -c /etc/scidesktop/nextflow/scidesktop.config -profile apptainer,provenance`
  (or pass explicit `-with-report`, `-with-trace`, `-with-timeline`, and
  `-with-dag` flags). When online and RO-Crate provenance is required, opt in
  explicitly with `-plugins nf-prov` per your pipeline's `nf-prov` config.
- Use the session Slurm queue (`-profile apptainer,slurm` or `sbatch`/`srun`)
  for batch jobs, and write analysis steps as reproducible scripts or workflows
  rather than ad-hoc shell history.
