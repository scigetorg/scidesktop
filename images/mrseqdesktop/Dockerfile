# syntax=docker/dockerfile:1
# mrseqdesktop: scidesktop for MR sequence development.
#
# `docker buildx bake mrseqdesktop` builds scidesktop and the components below
# from this repository and passes them in under these names; nothing is
# pulled from a registry. A plain `docker build` of this folder fails, because
# no image of those names exists outside bake.
#
# This file only assembles. Each component brings its own files, hooks,
# launcher tiles and checks; changes to them belong in components/, where
# other images can copy them too (docs/images.md).
#
#   vscode-niivue      NiiVue VS Code extension for NIfTI and medical images
#   jupyterlab-niivue  NiiVue JupyterLab viewer (default for NIfTI files)
#   jupyterlab-seqeyes SeqEyes JupyterLab viewer (default for Pulseq .seq files)
#   jupyterlab-h5web   HDF5 JupyterLab viewer, for example for ISMRMRD .h5 files
#   bart               Berkeley Advanced Reconstruction Toolbox (BART) CLI + Python bindings
#   julia              Julia 1.14 + precompiled KomaMRI/IJulia kernel and KomaUI proxy
#   mrseq-env          locked Python 3.12 MR sequence development kernel (PyPulseq,
#                      MRzeroCore, PyTorch CPU, SigPy, FINUFFT, MRI-NUFFT, DIPY,
#                      SimpleITK, NiBabel, pydicom, ISMRMRD, VoxelMorph, Neurite,
#                      MERLIN, ED_MRI, TADRED, JAX, ipyniivue, ipympl, git-lfs)
#
# All sciget catalogs (including neuroimaging tools such as FSL, ANTs, MRtrix3,
# QSIPrep, QSIRecon and MRIQC), Slurm (+ jupyterlab-slurm), VS Code (+ core and
# coding-agent extensions), DataLad, workflow engines (Nextflow, nf-test, Viash,
# Snakemake), VirtualGL, scigethelpers, coding agents, ACP adapters, Notebook
# Intelligence, T3 Code and T3 Connect are inherited from scidesktop.

FROM scidesktop-base

COPY --link --from=vscode-niivue / /
COPY --link --from=jupyterlab-niivue / /
COPY --link --from=jupyterlab-seqeyes / /
COPY --link --from=jupyterlab-h5web / /
COPY --link --from=bart / /
COPY --link --from=julia / /
COPY --link --from=mrseq-env / /

ENV SCIDESKTOP_FLAVOUR=mrseqdesktop

LABEL org.opencontainers.image.title="mrseqdesktop" \
      org.opencontainers.image.description="scidesktop for MR sequence development: PyPulseq, MRzero, KomaMRI (Julia), BART, SigPy, FINUFFT, DIPY, ED_MRI/TADRED and the NiiVue and SeqEyes viewers for end-to-end MRI sequence-to-analysis pipelines"
