# syntax=docker/dockerfile:1
# molecularmodelingdesktop: scidesktop for molecular modeling and simulation.
#
# `docker buildx bake molecularmodelingdesktop` builds scidesktop and the components
# below from this repository and passes them in under these names; nothing is
# pulled from a registry. A plain `docker build` of this folder fails, because
# no image of those names exists outside bake.
#
# This file only assembles. Each component brings its own files, hooks,
# launcher tiles and checks; changes to them belong in components/, where
# other images can copy them too (docs/images.md).
#
#   sciget-molecular-modeling  narrows sciget to the molecular-modeling and datascience catalogs
#   molecular-modeling-env     locked Python 3.13 molecular modeling kernel
#                              (RDKit, OpenMM, MDAnalysis, ParmEd, ASE,
#                              AutoDock Vina, ProLIF, tblite, ipymolstar) +
#                              EESSI catalog notes
#
# Everything else is inherited from scidesktop.

FROM scidesktop-base

COPY --link --from=sciget-molecular-modeling / /
COPY --link --from=molecular-modeling-env / /

ENV SCIDESKTOP_FLAVOUR=molecularmodelingdesktop

LABEL org.opencontainers.image.title="molecularmodelingdesktop" \
      org.opencontainers.image.description="scidesktop for molecular modeling and simulation: locked Python 3.13 kernel for RDKit, OpenMM, MDAnalysis, docking and tight-binding, and EESSI modules"
