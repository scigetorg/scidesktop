# syntax=docker/dockerfile:1
# astronomydesktop: scidesktop for astronomy and astrophysics.
#
# `docker buildx bake astronomydesktop` builds scidesktop and the components
# below from this repository and passes them in under these names; nothing is
# pulled from a registry. A plain `docker build` of this folder fails, because
# no image of those names exists outside bake.
#
# This file only assembles. Each component brings its own files, hooks,
# launcher tiles and checks; changes to them belong in components/, where
# other images can copy them too (docs/images.md).
#
#   sciget-astronomy  narrows sciget to the astronomy and datascience catalogs
#   astronomy-env     locked Python 3.13 astronomy kernel (Astropy, Photutils,
#                     Specutils, ccdproc, Astroquery, PyVO, SunPy, healpy,
#                     python-casacore, emcee, ipyaladin) + EESSI catalog notes
#
# Everything else is inherited from scidesktop.

FROM scidesktop-base

COPY --link --from=sciget-astronomy / /
COPY --link --from=astronomy-env / /

ENV SCIDESKTOP_FLAVOUR=astronomydesktop

LABEL org.opencontainers.image.title="astronomydesktop" \
      org.opencontainers.image.description="scidesktop for astronomy and astrophysics: locked Python 3.13 kernel for imaging, spectroscopy, archives, solar and radio data, and EESSI modules"
