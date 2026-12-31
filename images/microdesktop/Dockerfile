# syntax=docker/dockerfile:1
# microdesktop: scidesktop for microscopy.
#
# `docker buildx bake microdesktop` builds scidesktop and the components below
# from this repository and passes them in under these names; nothing is
# pulled from a registry. A plain `docker build` of this folder fails, because
# no image of those names exists outside bake.
#
# This file only assembles. Each component brings its own files, hooks,
# launcher tiles and checks; changes to them belong in components/, where
# other images can copy them too (docs/images.md).
#
#   sciget-microscopy        narrows sciget to the microscopy catalog only
#   jupyterlab-neuroglancer  Neuroglancer WebGL2 viewer for OME-Zarr, N5, Precomputed and microscopy volumes
#   jupyterlab-niivue        NiiVue for TIFF images and stacks under Open With
#   jupyterlab-h5web         H5Web viewer for HDF5 microscopy files (.h5, .hdf5, .ims, .nxs)
#   openmetadata-link        optional SCIDESKTOP_OPENMETADATA_URL launcher tile
#   microscopy-env           locked Python 3.13 microscopy kernel (scikit-image, tifffile, h5py, mrcfile, zarr, ome-zarr, bioio, dask, xarray)
#   microscopy-agents        coding-agent instructions for microdesktop (kernel, viewers, sciget/EESSI, AI governance guidance, provenance)
#   clowder                  Clowder v1/v2 data pull/push CLI and optional SCIDESKTOP_CLOWDER_URL launcher tile
#   jupyterlab-clowder       JupyterLab Clowder Data Sync panel (browse, pull, push, job cancel) wrapping clowder
#
# Slurm (+ jupyterlab-slurm), VS Code (+ core extensions), DataLad,
# workflow engines (Nextflow, nf-test, Snakemake), VirtualGL, scigethelpers,
# coding agents, ACP adapters, T3 Code and T3 Connect are
# inherited from scidesktop.

FROM scidesktop-base

COPY --link --from=sciget-microscopy / /
COPY --link --from=jupyterlab-neuroglancer / /
COPY --link --from=jupyterlab-niivue / /
COPY --link --from=jupyterlab-h5web / /
COPY --link --from=openmetadata-link / /
COPY --link --from=microscopy-env / /
COPY --link --from=microscopy-agents / /
COPY --link --from=clowder / /
COPY --link --from=jupyterlab-clowder / /

ENV SCIDESKTOP_FLAVOUR=microdesktop

LABEL org.opencontainers.image.title="microdesktop" \
      org.opencontainers.image.description="scidesktop for microscopy: microscopy sciget catalog, Neuroglancer, NiiVue and H5Web viewers, and locked Python 3.13 bioimaging kernel"
