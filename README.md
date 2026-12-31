# scidesktop

A browser-accessible Linux desktop and JupyterLab in one container.

The desktop is streamed by [Selkies](https://github.com/selkies-project/selkies): the web
interface, signalling, video, audio and input all share a single TCP port, which
jupyter-server-proxy already serves. There is no TURN server, no relay port range and no
second listener, so the container deploys behind a JupyterHub ingress with nothing exposed
but Jupyter itself.

> **Status: experimental.** Not yet published, and the interfaces below may change.

## Running it

The image is assembled from components under `components/` with `docker buildx bake`
(see [docs/components.md](docs/components.md)), for amd64 and arm64. A local build is for
the machine it runs on.

```sh
docker buildx bake                           # builds every image (scidesktop:latest, ...)
docker buildx bake test                      # every component's own test
docker run --rm -p 8888:8888 --shm-size=2g -e JUPYTER_TOKEN=scidesktop \
    --cap-drop ALL --security-opt no-new-privileges:true \
    --security-opt seccomp=unconfined --security-opt apparmor=unconfined scidesktop
python3 -m venv /tmp/scidesktop-test && . /tmp/scidesktop-test/bin/activate
pip install --require-hashes -r test/requirements.txt   # pytest and PyYAML
./test/image-smoke.sh scidesktop             # end-to-end checks
```

The two `--security-opt` flags let Apptainer run containers inside it; see
[Platform requirements](docs/operator-runbook.md#platform-requirements).
sciget is built from a pinned commit; to build your own working copy instead,
use `SCIGET_SRC=../sciget docker buildx bake --allow=fs.read=..`.

Open <http://localhost:8888/lab?token=scidesktop> and choose **Applications** to
start a tool or **Desktop** to open the desktop on its own.
The desktop session starts on first use, so a session that only ever uses notebooks never
pays for it.

**Tools** come from sciget's catalogs. `scidesktop` ships all sciget domains
(`neuroimaging`, `microscopy`, `datascience`, `dermatology`, `preclinical`, `molecular-imaging`, `genomics`, `omop`, `ecology` and `engineering`) out of the box; domain images narrow the
offered catalog to their own community (and users can add more with
`sciget catalog add <name> <url>`).

**Applications** in the JupyterLab launcher or Command Palette brings together
sciget tools, desktop shortcuts and, when mounted, curated EESSI apps. Search by
name or task, or filter for graphical tools or terminals. Press **Enter** to
launch the first result. Use the version menu to choose a specific build and
**•••** for other programs or a terminal. The first launch may ask to download
a container. If the catalog is still loading at sign-in, choose **Refresh**.

Apps share a desktop tab. Opening a running app again brings its window forward.
The desktop taskbar's **Apps (sciget)** button opens sciget's interactive TUI
launcher. The taskbar also opens Thunar and a terminal.

In a terminal, `ml av` groups applications by their first catalog category.
Use `ml -d av` for one default version per name or `ml av EESSI` to find
curated EESSI builds, including command-line tools and libraries. When EESSI
is mounted, `ml R-EESSI` loads the matching stack and R in the current shell.
Run `R` to start it and `ml -R-EESSI` to unload it. The full upstream catalog
is still available through `ml EESSI/2025.06`. Use `module --style system avail`
to see the underlying directories or `module -t avail` for scripts.

**Your own Python environments** live in your home and become notebook kernels the
standard Jupyter way:

```sh
mamba create -p ~/envs/analysis python ipykernel numpy
~/envs/analysis/bin/python -m ipykernel install --user --name analysis
```

`--shm-size` matters: the X server uses shared memory, and Docker's 64 MB default is not
enough for a large virtual screen.

## Images

| Image | Folder | What it adds |
|---|---|---|
| scidesktop | [images/scidesktop](images/scidesktop) | The base: everything below, including all sciget domains (`sciget-all`), Slurm + `jupyterlab-slurm`, VS Code (`code-server`, `vscode-core`), DataLad, workflow engines (Nextflow, nf-test, Viash, Snakemake + shared Apptainer/Slurm Nextflow profiles), Lightcone (`lc`, with a compute catalog sized to the Slurm queue), VirtualGL, `scigethelpers`, and the [coding agents, Jupyter AI ACP adapters, T3 Code and T3 Connect](docs/coding-agents.md) |
| microdesktop | [images/microdesktop](images/microdesktop) | Microscopy: narrows sciget to the microscopy tools (`sciget-microscopy`) and adds [Neuroglancer](docs/viewers.md) (`jupyterlab-neuroglancer`) and [NiiVue](docs/viewers.md) (`jupyterlab-niivue`) plus the locked `microscopy` Python kernel (`microscopy-env`: `scikit-image`, `tifffile`, `zarr`, `ome-zarr`, `bioio`, `dask`, `xarray`); inherits every generic feature from `scidesktop` |
| datadesktop | [images/datadesktop](images/datadesktop) | Data Science: narrows sciget to the datascience catalog (`sciget-datascience`) and adds the locked `datascience` Python kernel (`datascience-env`: `polars`, `pyarrow`, `duckdb`, `jupysql`, `scikit-learn`, `statsmodels`, `xgboost`, `optuna`, `shap`, `plotly`, `altair`, `sqlalchemy`), a viewer for Parquet, Excel and SQLite files (`jupyterlab-tabular-viewer`) and the [AI Ready workshop](docs/ai-ready.md) (`ai-ready`: its notebooks and kernel, Airflow, MLflow and PostgreSQL) |
| dermdesktop | [images/dermdesktop](images/dermdesktop) | Dermatology: narrows sciget to the dermatology catalog (`sciget-dermatology`) and adds [Neuroglancer](docs/viewers.md) (`jupyterlab-neuroglancer`) and [NiiVue](docs/viewers.md) for DICOM (`jupyterlab-niivue`) plus the locked `dermatology` Python kernel (`dermatology-env`: `scikit-image`, `tifffile`, `zarr`, `ome-zarr`, `bioio`, `openslide`, `pydicom`, `colour-science`, `trimesh`, `statsmodels`, `dask`, `xarray`) |
| ecodesktop | [images/ecodesktop](images/ecodesktop) | Ecology: narrows sciget to the ecology catalog (`sciget-ecology`), adds [GeoJSON and HDF5/NetCDF-4 viewers](docs/viewers.md) (`jupyterlab-geojson`, `jupyterlab-h5web`) and the locked `ecology` Python kernel with TERN's data clients (`ecology-env`: `terndata.ecoplots`, `terndata.flux`, `geopandas`, `rasterio`, `rioxarray`, `xarray`, `netcdf4`, `cartopy`, `folium`, `ipyleaflet`, `scikit-learn`, `statsmodels`) and launcher tiles for TERN's EcoPlots portal and tutorials |
| preclinicaldesktop | [images/preclinicaldesktop](images/preclinicaldesktop) | Preclinical imaging: narrows sciget to the preclinical catalog (`sciget-preclinical`) and adds [NiiVue](docs/viewers.md) (`jupyterlab-niivue`, `vscode-niivue`) plus the locked `preclinical` Python kernel (`preclinical-env`: `nibabel`, `nilearn`, `SimpleITK`, `pydicom`, `brkraw`, `ipyniivue`, `ipympl`, `scikit-image`, `tifffile`, `zarr`, `dask`, `xarray`) |
| molecularimagingdesktop | [images/molecularimagingdesktop](images/molecularimagingdesktop) | Molecular imaging: narrows sciget to the molecular-imaging catalog (`sciget-molecular-imaging`) and adds [NiiVue](docs/viewers.md) (`jupyterlab-niivue`, `vscode-niivue`) plus the locked `molecular-imaging` Python kernel (`molecular-imaging-env`: `nibabel`, `nilearn`, `SimpleITK`, `pydicom`, `highdicom`, `ipyniivue`, `scikit-image`, `scikit-learn`, `statsmodels`) |
| genomicsdesktop | [images/genomicsdesktop](images/genomicsdesktop) | Genomics & single-cell: narrows sciget to the genomics catalog (`sciget-genomics`), adds an [HDF5 viewer](docs/viewers.md) (`jupyterlab-h5web`), the curated Viash Hub & OpenPipelines catalog (`viash-hub` / `viash-catalog`), coding-agent instructions (`genomics-agents`), EESSI genomics metadata/launchers, and the locked `genomics` Python kernel (`genomics-env`: `anndata`, `scanpy`, `mudata`, `biopython`, `polars`, `pyarrow`, `h5py`, `zarr`, `dask`, `xarray`, `igraph`, `leidenalg`, `umap-learn`, `pyyaml`, `jsonschema`, `nf-core`) |
| omopdesktop | [images/omopdesktop](images/omopdesktop) | OMOP VRE: pre-registers the `omop` catalog alongside the active `datascience` companion (`sciget-omop`), adds the locked `omop` Python 3.13 SQL/OMOP kernel (`omop-env`: `duckdb`, `duckdb-engine`, `sqlalchemy`, `jupysql`, `psycopg`, `pyomop`, `sqlglot`, `pandas`, `polars`, `pyarrow`, `statsmodels`, `scikit-learn`, `plotly`, `altair`, `httpx`), a viewer for Parquet, Excel and SQLite files (`jupyterlab-tabular-viewer`), shared read-only mount & PostgreSQL/WebAPI runtime wiring + external OHDSI launcher tiles (`omop-runtime`), and OMOP VRE agent defaults + opt-in MCP scaffolding (`omop-agents`) |
| neurodesktop | [images/neurodesktop](images/neurodesktop) | [Neuroimaging](docs/neurodesktop.md): narrows sciget to neuroimaging, and adds the Neurodesk CVMFS config, [NiiVue](docs/viewers.md) (`jupyterlab-niivue`, `vscode-niivue`), [FreeBrowse](docs/viewers.md) (`jupyterlab-freebrowse`), the neuroimaging Python kernel (`neuroimaging-env`), the Neurodesk compatibility layer (`neurodesk-compat`), Claude Code/Codex VS Code extensions (`vscode-coding-agents`) and Neurodesk's coding-agent defaults |
| mrseqdesktop | [images/mrseqdesktop](images/mrseqdesktop) | MR sequence development: adds [NiiVue](docs/viewers.md) (`jupyterlab-niivue`, `vscode-niivue`), [SeqEyes](docs/viewers.md) (`jupyterlab-seqeyes`) for Pulseq `.seq` files, an HDF5 viewer (`jupyterlab-h5web`), BART (`bart`), Julia 1.14 + precompiled KomaMRI/IJulia kernel & KomaUI proxy (`julia`), and the locked Python 3.12 `mrseq` kernel (`mrseq-env`: `pypulseq`, `MRzeroCore`, CPU `torch`, `sigpy`, `finufft`, `mri-nufft`, `ismrmrd`, `dipy`, `SimpleITK`, `nibabel`, `pydicom`, `voxelmorph`, `neurite`, `medutils-mri`, `merlinpy-mri`, `merlinth-mri`, `ED_MRI`, `TADRED`, `jax`, `ipyniivue`, `ipympl`, `git-lfs`) for end-to-end MRI pipelines |
| molecularmodelingdesktop | [images/molecularmodelingdesktop](images/molecularmodelingdesktop) | Molecular modeling and simulation (molecular *imaging* is `molecularimagingdesktop`): narrows sciget to the `molecular-modeling` and `datascience` catalogs (`sciget-molecular-modeling`), and adds the locked `molecular-modeling` Python kernel (`molecular-modeling-env`: `rdkit`, `openmm`, `mdanalysis`, `parmed`, `ase`, `biopython`, `openbabel`, `vina`, `meeko`, `prolif`, `tblite`, `ipymolstar`) |
| engineeringdesktop | [images/engineeringdesktop](images/engineeringdesktop) | Engineering simulation and design: narrows sciget to the `engineering` and `datascience` catalogs (`sciget-engineering`), and adds the locked `engineering` Python kernel (`engineering-env`: `sympy`, `pint`, `control`, `cantera`, `CoolProp`, `fluids`, `gmsh`, `meshio`, `pyvista`, `trimesh`, `scikit-fem`, `openmdao`, `simpy`) and EESSI Gmsh and VisIt launchers |
| astronomydesktop | [images/astronomydesktop](images/astronomydesktop) | Astronomy and astrophysics: narrows sciget to the `astronomy` and `datascience` catalogs (`sciget-astronomy`), and adds the locked `astronomy` Python kernel (`astronomy-env`: `astropy`, `photutils`, `specutils`, `ccdproc`, `reproject`, `regions`, `astroquery`, `pyvo`, `astroplan`, `sunpy`, `healpy`, `python-casacore`, `emcee`, `ipyaladin`) |

Domain images build `FROM scidesktop` and add only their own files, like the
[docker-stacks](https://github.com/jupyter/docker-stacks) images. Bake builds the
base alongside them, so nothing needs publishing first. To start a new one, or
to build one for your own community in a fork, see [docs/images.md](docs/images.md).

CI builds and tests every image on amd64 and arm64. In `scigetorg/scidesktop`,
the native ARM64 build, component tests, layer checks and security scans share
the Fusion ARC slots of `ibm-arm-scidesktop`. Smoke tests use the smaller slots
of `ibm-arm-sci-smoke`. Bake assembles the images
together on one runner per architecture. After the builds finish, the ARM64
candidate scan and fifteen smoke jobs queue for their slots. The daily
ARM64 scan of published images also uses Fusion. AMD64 jobs, forks and pull
requests from forks use GitHub-hosted runners.

On `main` it publishes
scidesktop, microdesktop, datadesktop, dermdesktop, ecodesktop, preclinicaldesktop, molecularimagingdesktop, genomicsdesktop, omopdesktop, neurodesktop, mrseqdesktop, molecularmodelingdesktop, engineeringdesktop and astronomydesktop as multi-arch images tagged with the commit's short SHA, the UTC date and `latest`:

- **GHCR** (primary, with build provenance attestations): `ghcr.io/scigetorg/<image>:<tag>`
- **Quay.io** (optional mirror, populated for builds published after mirroring is configured): `quay.io/scigetorg/<image>:<tag>`

Any short-SHA tag (`<short sha>`) that has successfully mirrored can be pulled interchangeably from Quay.io (older GHCR tags are not backfilled, and rolling tags such as `latest` or `<YYYY-MM-DD>` can lag behind GHCR if a Quay mirror fails or is skipped). See [docs/images.md](docs/images.md#mirroring-to-quayio) for publishing and mirror details.

## What is in it

| | |
|---|---|
| Base | Ubuntu 26.04 LTS, digest-pinned, packages from a dated `snapshot.ubuntu.com` snapshot |
| Startup | docker-stacks `start.sh` and hooks (hardened to drop privileges via `setpriv --no-new-privs` without `sudo`; JupyterHub contract) |
| Jupyter | JupyterLab and `jupyterhub-singleuser` in `/opt/conda` (micromamba, locked), with `bash_kernel`, `jupyter-resource-usage`, `jupyterlab_rise`, `jupyterlab-myst` (rebuilt with YDoc 4 and heading/navigation patches), `jupyter-scheduler`, `nbgitpuller`, `papermill`, `pytest`, `anywidget`, `ipycanvas` and `uv` |
| Desktop | IceWM on Xvfb with Thunar and xfce4-terminal, PipeWire for audio, VirtualGL (`vglrun`) and `mesa-utils` |
| Streaming | Selkies from PyPI, in its own locked environment at `/opt/selkies` |
| Containers | Apptainer built from source; sciget with all domain catalogs (`sciget-all`) by default |
| Modules & CVMFS | Lmod built from the upstream release; Neurodesk (`neurodesk-cvmfs`, `neurodesk.ardc.edu.au`, filtered per domain catalog via `cvmfs-domain-modules`) and [EESSI](https://www.eessi.io/) (`eessi-cvmfs`, `software.eessi.io`) CVMFS repositories wired into Lmod (`module load EESSI/2025.06`), `eessi-catalog` (syncing live curated `<domain>/eessi.json` catalogs from `apps-catalog` with built-in offline fallback), `eessi-launch`, and entries in **Applications** (base `ParaView`, `Octave`, `Julia`, `R` plus domain launchers such as `napari` on `microdesktop` and `dermdesktop`, `R + CRAN` on `datadesktop` and `ecodesktop`, `R + Bioconductor` on `neurodesktop`) when mounted |
| Viewers | [ASTRA Viewer](docs/viewers.md) (`astra-viewer`, for `astra.yaml` specs and `AstraView` notebook widgets) in all images; [Neuroglancer](docs/viewers.md) on `microdesktop` and `dermdesktop`; [NiiVue](docs/viewers.md) on `microdesktop`, `neurodesktop`, `dermdesktop`, `preclinicaldesktop`, `molecularimagingdesktop` and `mrseqdesktop`; [FreeBrowse](docs/viewers.md) on `neurodesktop`; [SeqEyes](docs/viewers.md) for Pulseq `.seq` files on `mrseqdesktop` |
| Coding agents | Codex, Claude Code and OpenCode for terminals: upstream release binaries, checksummed, at `/opt/coding-agents` |
| AI chat | [Jupyter AI](docs/jupyter-ai.md) in JupyterLab with OpenCode, Codex and Claude personas (`acp-adapters`). No model, key or endpoint comes with it |
| T3 Code | The T3 Code server behind the notebook server's login, opened from the **scigent.ai** launcher tile; at `/opt/t3-code`, with the native Google Antigravity CLI (`agy`) for Gemini models and [per-user provider updates](docs/coding-agents.md#updating-your-agents) |
| T3 Connect | [Remote access](docs/t3-connect.md) to T3 Code from the T3 apps, through T3's relay. Off until the user sets it up; at `/opt/t3-connect` |
| Batch jobs | A [Slurm queue](docs/slurm.md) for the session (`sbatch`, `srun`) plus the `jupyterlab-slurm` Queue Manager extension in JupyterLab; [Lightcone](docs/slurm.md#lightcone)'s `lc` (lightcone-cli, `astra-tools`, `astra-spec`) at `/opt/lightcone`, launching on that queue with a catalog sized to it; [remote Slurm jobs](docs/slurm.md#remote-slurm-jobs-sciget-jobs) via `sciget-jobs` (`scigethelpers jobs`) |
| VS Code | [code-server](docs/neurodesktop.md#vs-code) behind the notebook server's login, opened from the **VS Code** launcher tile, with `vscode-core` preinstalled (plus `vscode-niivue` and `vscode-coding-agents` on `neurodesktop`) |
| Data & workflows | DataLad (`datalad-container`, `datalad-osf`, `osf`) and git-annex at `/opt/datalad`; Nextflow, nf-test, Viash and Snakemake (+ Slurm executor plugin and `/etc/scidesktop/nextflow/scidesktop.config` Apptainer/Slurm profiles) at `/opt/workflow-engines`; `rclone`, `sshfs`, `davfs2`, `s3fs`, `rsync`, `aria2`, `gh` |
| Helper CLI & Panel | The `scigethelpers` command (`cite`, `kernel`, `uv`, `jobs`, `check`, `info`, `agent preflight`, with Bash completion) at `/opt/scigethelpers-cli` and its **Sciget Helpers** JupyterLab panel (`jupyterlab-scigethelpers`) |

The domain images add domain-specific components the base leaves out (and narrow
the sciget catalog to their domain; [which image has which](docs/images.md)):

| | |
|---|---|
| Domain catalogs | Narrow sciget to one domain: `sciget-neuroimaging`, `sciget-microscopy`, `sciget-datascience`, `sciget-dermatology`, `sciget-ecology`, `sciget-preclinical`, `sciget-molecular-imaging`, `sciget-genomics`, `sciget-omop`, `sciget-molecular-modeling`, `sciget-engineering` or `sciget-astronomy` ([docs/images.md](docs/images.md#tool-catalogs)) |
| Microscopy Python | The `microscopy` Jupyter kernel (`scikit-image`, `tifffile`, `imagecodecs`, `zarr`, `ome-zarr`, `bioio`, `dask`, `xarray`, readers for CZI, ND2 and LIF, and the `anybioimage` viewer) at `/opt/microscopy-env` |
| Data Science Python | The `datascience` Jupyter kernel (`polars`, `pyarrow`, `duckdb`, `jupysql`, `scikit-learn`, `statsmodels`, `xgboost`, `optuna`, `shap`, `plotly`, `altair`, `sqlalchemy`) at `/opt/datascience-env` |
| Dermatology Python | The `dermatology` Jupyter kernel (`scikit-image`, `tifffile`, `imagecodecs`, `zarr`, `ome-zarr`, `bioio`, `openslide`, `pydicom`, `colour-science`, `trimesh`, `statsmodels`, `dask`, `xarray`) at `/opt/dermatology-env`, with a [slide viewer widget](docs/viewers.md#slides-in-a-notebook) (`jupyter-islide`) |
| Ecology Python | The `ecology` Jupyter kernel (`terndata.ecoplots`, `terndata.flux`, `geopandas`, `rasterio`, `rioxarray`, `xarray`, `netcdf4`, `cartopy`, `folium`, `ipyleaflet`, `scikit-learn`, `statsmodels`) at `/opt/ecology-env`, and launcher tiles for TERN's [EcoPlots](https://ecoplots.tern.org.au) portal and [tutorials](https://github.com/ternaustralia/TERN-Data-Skills) |
| Preclinical Python | The `preclinical` Jupyter kernel (`nibabel`, `nilearn`, `SimpleITK`, `pydicom`, `brkraw`, `ipyniivue`, `ipympl`, `scikit-image`, `tifffile`, `zarr`, `dask`, `xarray`) at `/opt/preclinical-env` |
| Molecular Imaging Python | The `molecular-imaging` Jupyter kernel (`nibabel`, `nilearn`, `SimpleITK`, `pydicom`, `highdicom`, `ipyniivue`, `scikit-image`, `scikit-learn`, `statsmodels`) at `/opt/molecular-imaging-env` |
| Genomics & Viash Hub | The `genomics` Jupyter kernel (`anndata`, `scanpy`, `mudata`, `biopython`, `polars`, `pyarrow`, `h5py`, `zarr`, `dask`, `xarray`, `igraph`, `leidenalg`, `umap-learn`, `jupyter-scatter`, `pyyaml`, `jsonschema`, `nf-core`) at `/opt/genomics-env`, the curated Viash Hub & OpenPipelines catalog (`viash-hub` / `viash-catalog`), and genomics coding-agent instructions (`genomics-agents`) |
| OMOP VRE | The `omop` Jupyter kernel (`duckdb`, `duckdb-engine`, `sqlalchemy`, `jupysql`, `psycopg`, `pyomop`, `sqlglot`, `pandas`, `polars`, `pyarrow`, `statsmodels`, `scikit-learn`, `plotly`, `altair`, `httpx`) at `/opt/omop-env`, shared read-only mount/PostgreSQL/WebAPI runtime wiring and OHDSI external launcher tiles (`omop-runtime`), and OMOP VRE coding-agent instructions + opt-in MCP scaffolding (`omop-agents`) |
| Neuroimaging Python | The `neuroimaging` Jupyter kernel (`nibabel`, `nipype`, `niwrap`, `pydra`, `nipoppy`, `ipyniivue`, `datalad`, `xnat`, `nf-core`) at `/opt/neuroimaging-env` |
| Neurodesk | Neurodesk's coding-agent defaults (`neurodesk-agents`) and FreeSurfer/nf-neuro compatibility (`neurodesk-compat`) |
| AI Ready | A Python 3.12 kernel with the workshop's libraries and MLflow, Airflow in its own environment, PostgreSQL from conda-forge; all locked, at `/opt/ai-ready` |
| MR Sequence Development | BART CLI + Python helpers at `/opt/bart`, Julia 1.14 + precompiled KomaMRI/IJulia kernel & KomaUI proxy at `/opt/julia`, and the locked Python 3.12 `mrseq` kernel (`pypulseq`, `MRzeroCore`, CPU `torch`, `sigpy`, `finufft`, `mri-nufft`, `ismrmrd`, `dipy`, `SimpleITK`, `nibabel`, `pydicom`, `voxelmorph`, `neurite`, `medutils-mri`, `merlinpy-mri`, `merlinth-mri`, `ED_MRI`, `TADRED`, `jax`, `ipyniivue`, `ipympl`, `git-lfs`) at `/opt/mrseq-env` |
| Molecular Modeling Python | The `molecular-modeling` Jupyter kernel (`rdkit`, `openmm`, `mdanalysis`, `parmed`, `ase`, `biopython`, `openbabel`, `vina`, `meeko`, `prolif`, `tblite`, `ipymolstar`) at `/opt/molecular-modeling-env` |
| Engineering Python | The `engineering` Jupyter kernel (`sympy`, `pint`, `control`, `cantera`, `CoolProp`, `fluids`, `gmsh`, `meshio`, `pyvista`, `trimesh`, `scikit-fem`, `openmdao`, `simpy`) at `/opt/engineering-env` |
| Astronomy Python | The `astronomy` Jupyter kernel (`astropy`, `photutils`, `specutils`, `ccdproc`, `reproject`, `regions`, `astroquery`, `pyvo`, `astroplan`, `sunpy`, `healpy`, `python-casacore`, `emcee`, `ipyaladin`) at `/opt/astronomy-env` |

`/opt/scidesktop/manifest.d/` holds one JSON file per component with its versions. Design and rationale:
[docs/base-image.md](docs/base-image.md). **Contributing:** read [docs/design.md](docs/design.md) for what belongs here, then [docs/components.md](docs/components.md)
first; CI enforces its rules.

Every external dependency is pinned by version or digest and checksummed where the
publisher provides one. Renovate proposes updates rather than builds drifting silently.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `DISPLAY` | `:20` | X display for the desktop session. Where users share `/tmp` (Apptainer on a shared node) and it is taken, the session takes the next free one up to `:59`. New terminals follow it; in a notebook or an open terminal, set `DISPLAY` to the first word of `$XDG_RUNTIME_DIR/display` (default folder `/tmp/runtime-<uid>`). Clients need the display's cookie, which the session adds to `$XAUTHORITY` (default `~/.Xauthority`) |
| `SCIDESKTOP_XVFB_SCREEN` | `8192x4096x24` | Virtual screen; oversized to allow client-driven resize |
| `SCIDESKTOP_APP_DIRS` | `/opt/sciget/applications` | Colon-separated folders of desktop shortcuts included in **Applications** on refresh |
| `SELKIES_BASIC_AUTH_PASSWORD` | generated | Desktop credential; generated per container if unset |
| `SCIDESKTOP_CVMFS_MODE` | `external` | `external`, `internal` or `disabled` (legacy `CVMFS_DISABLE=false` maps to `internal` when unset); see the runbook |
| `SCIDESKTOP_APPTAINER_SETUID` | unused | Removed: Apptainer is built `--without-suid` and `starter-suid` is not shipped |
| `SCIDESKTOP_SCIGET_REFRESH` | `yes` | Download the sciget catalogs in the background at start |
| `SCIDESKTOP_EESSI_CATALOG_REFRESH` | `yes` | Sync curated `<domain>/eessi.json` launchers when EESSI CVMFS is mounted (fail-soft to built-in fallbacks) |
| `SCIDESKTOP_AGENT_UPDATES` | `yes` | Images with coding agents: install their newer releases in the user's home after the start; see [docs/coding-agents.md](docs/coding-agents.md#updating-your-agents) |
| `SCIDESKTOP_SLURM` | `yes` | Start the session's Slurm queue; see [docs/slurm.md](docs/slurm.md) |
| `AI_READY_PUBLIC_ORIGIN` | `http://127.0.0.1:8888` | AI images only: the origin users reach the session at; see [docs/ai-ready.md](docs/ai-ready.md) |
| `T3_CODE_WORKDIR` | the home folder | Images with T3 Code: the folder it starts in; see [docs/coding-agents.md](docs/coding-agents.md) |
| `CODE_SERVER_WORKDIR` | the home folder | Images with code-server: the folder VS Code opens |
| `NEURODESK_API_KEY` | unset | neurodesktop: the key for the Neurodesk model provider; see [docs/neurodesktop.md](docs/neurodesktop.md#coding-agents) |

## Operations

See the [operator runbook](docs/operator-runbook.md) for JupyterHub deployment,
the CVMFS and Apptainer environment contract, resource sizing and triage.
If a security scan fails, see [docs/security-scans.md](docs/security-scans.md).

## Licence

See [LICENSE](LICENSE).
