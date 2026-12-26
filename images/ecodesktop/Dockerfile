# syntax=docker/dockerfile:1
# ecodesktop: scidesktop for ecology research.
#
# `docker buildx bake ecodesktop` builds scidesktop and the components below
# from this repository and passes them in under these names; nothing is
# pulled from a registry. A plain `docker build` of this folder fails, because
# no image of those names exists outside bake.
#
# This file only assembles. Each component brings its own files, hooks,
# launcher tiles and checks; changes to them belong in components/, where
# other images can copy them too (docs/images.md).
#
#   sciget-ecology      narrows sciget to the ecology catalog only
#   jupyterlab-geojson  GeoJSON JupyterLab viewer (map on double-click)
#   jupyterlab-h5web    HDF5 and NetCDF-4 JupyterLab viewer
#   ecology-env         locked Python 3.13 ecology kernel (terndata.ecoplots, terndata.flux, geopandas, rasterio, xarray, cartopy, ipyleaflet) and launcher tiles for TERN's EcoPlots portal and tutorials
#
# Slurm (+ jupyterlab-slurm), VS Code (+ core extensions), DataLad,
# workflow engines (Nextflow, nf-test, Snakemake), VirtualGL, scigethelpers,
# coding agents, ACP adapters, T3 Code and T3 Connect are
# inherited from scidesktop.

FROM scidesktop-base

COPY --link --from=sciget-ecology / /
COPY --link --from=jupyterlab-geojson / /
COPY --link --from=jupyterlab-h5web / /
COPY --link --from=ecology-env / /

ENV SCIDESKTOP_FLAVOUR=ecodesktop

LABEL org.opencontainers.image.title="ecodesktop" \
      org.opencontainers.image.description="scidesktop for ecology: ecology sciget catalog, and a locked Python 3.13 kernel with TERN's EcoPlots and flux data clients and geospatial libraries"
