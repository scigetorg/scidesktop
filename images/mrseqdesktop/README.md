# mrseqdesktop

`scidesktop` for MR sequence development: enables end-to-end open-source MRI
pipelines — from sequence programming and protocol optimisation to Bloch
simulation, k-space reconstruction, motion correction, diffusion modelling and
image inspection (including the
[MRI TogetherThon pipeline](https://github.com/MatrixWoo/mritogetherthon-pipeline)).

| Component | What it adds |
| --- | --- |
| `vscode-niivue` | NiiVue VS Code extension for NIfTI and medical images |
| `jupyterlab-niivue` | NiiVue JupyterLab viewer (default for NIfTI, MGH, DICOM, surface and tractography files) |
| `jupyterlab-seqeyes` | [SeqEyes](../../docs/viewers.md) JupyterLab viewer (default for Pulseq `.seq` files): RF, gradient and ADC waveforms, k-space and sequence timing |
| `jupyterlab-h5web` | [H5Web](../../docs/viewers.md) JupyterLab viewer for HDF5 files, such as ISMRMRD `.h5` |
| `bart` | Berkeley Advanced Reconstruction Toolbox (BART) CLI at `/opt/bart` (linked into `/usr/local/bin/bart`) and its Python helpers (`bart.py`, `cfl.py`, `wslsupport.py`) |
| `julia` | Julia 1.14 + precompiled KomaMRI & IJulia environment (`/opt/julia/env`, `/opt/julia/depot`), the **Julia 1.14** notebook kernel, and an on-demand **KomaUI** JupyterLab launcher tile |
| `mrseq-env` | Locked Python 3.12 **MR Sequence Development** kernel (`/opt/mrseq-env`) with `pypulseq`, `MRzeroCore`, CPU-only `torch`/`torchvision`/`torchaudio`, `sigpy`, `finufft`, `mri-nufft`, `ismrmrd`, `nibabel`, `pydicom`, `dipy`, `SimpleITK`, `voxelmorph`, `neurite`, `medutils-mri`, `merlinpy-mri`, `merlinth-mri`, `pytorch-lightning`, `torchmetrics`, `optuna`, `jax`, `hydra-core`, `omegaconf`, `ED_MRI` (`edmri-optimise`, `edmri-apply`), `TADRED`, `espirit`, `ipyniivue`, `ipympl`, `jupytext`, `nbstripout`, and `git-lfs`, plus the MRI TogetherThon example notebooks seeded into `~/mritogetherthon-pipeline/` |

The **KomaUI** tile opens a standalone window. For a window connected to the
simulation notebook's live data, use **Open KomaUI** in the notebook. Both
links go through Jupyter. The notebook window stays available while its Julia
kernel runs.

In notebooks on the `mrseq` kernel, `%matplotlib widget` draws interactive
figures and `%tensorboard` opens inside the notebook, through the session's
login, with no setup.

All `sciget` tool catalogs (including `neuroimaging` tools such as FSL, ANTs,
MRtrix3, QSIPrep, QSIRecon, MRIQC, dcm2niix and ITK-SNAP, as well as
`preclinical` tools such as BrkRaw) are inherited from `scidesktop`.

```sh
docker buildx bake mrseqdesktop
./test/image-smoke.sh mrseqdesktop
```
