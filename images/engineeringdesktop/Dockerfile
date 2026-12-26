# syntax=docker/dockerfile:1
# engineeringdesktop: scidesktop for engineering simulation and design.
#
# `docker buildx bake engineeringdesktop` builds scidesktop and the components
# below from this repository and passes them in under these names; nothing is
# pulled from a registry. A plain `docker build` of this folder fails, because
# no image of those names exists outside bake.
#
# This file only assembles. Each component brings its own files, hooks,
# launcher tiles and checks; changes to them belong in components/, where
# other images can copy them too (docs/images.md).
#
#   sciget-engineering  narrows sciget to the engineering and datascience catalogs
#   engineering-env     locked Python 3.13 engineering kernel (SymPy,
#                       python-control, Cantera, CoolProp, Gmsh, PyVista,
#                       scikit-fem, OpenMDAO) + EESSI Gmsh and VisIt launchers
#
# Everything else is inherited from scidesktop.

FROM scidesktop-base

COPY --link --from=sciget-engineering / /
COPY --link --from=engineering-env / /

ENV SCIDESKTOP_FLAVOUR=engineeringdesktop

LABEL org.opencontainers.image.title="engineeringdesktop" \
      org.opencontainers.image.description="scidesktop for engineering simulation and design: locked Python 3.13 kernel for controls, thermofluids, meshing, FEM and design optimization, and EESSI modules"
