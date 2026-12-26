# syntax=docker/dockerfile:1
# Astronomy Python analysis kernel at /opt/astronomy-env: numpy, scipy, pandas,
# matplotlib, seaborn, scikit-learn, h5py, astropy, photutils, specutils,
# ccdproc, reproject, regions, astroquery, pyvo, astroplan, healpy,
# python-casacore, emcee, corner, ipyaladin, sunpy, watermark. Installed in its
# own prefix and registered as a Jupyter kernel under
# /usr/local/share/jupyter/kernels so jupyter-env stays lean for other
# desktops.

ARG UBUNTU_IMAGE
FROM ${UBUNTU_IMAGE} AS build
ARG TARGETARCH
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN apt-get update && apt-get install --no-install-recommends -y ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN --mount=type=bind,from=components,source=check-lock,target=/usr/local/bin/check-lock \
    --mount=type=bind,source=.,target=/src \
    check-lock /src/environment.yml /src/linux-*.lock \
    && check-lock /src/requirements.in /src/requirements.lock
COPY --from=micromamba /usr/local/bin/micromamba /usr/local/bin/micromamba
COPY linux-*.lock requirements.lock /tmp/
RUN --mount=type=bind,from=components,source=target-arch,target=/usr/local/bin/target-arch \
    --mount=type=bind,from=components,source=trim-python-env,target=/usr/local/bin/trim-python-env \
    micromamba create --yes --root-prefix /tmp/mamba-root --prefix /opt/astronomy-env \
        --file "/tmp/$(target-arch conda).lock" \
    && /opt/astronomy-env/bin/python -m pip install --no-cache-dir --no-deps --require-hashes \
        --only-binary :all: --no-compile -r /tmp/requirements.lock \
    && /opt/astronomy-env/bin/python -m ipykernel install --prefix /opt/astronomy-env \
        --name astronomy \
        --display-name "Astronomy (Python $(/opt/astronomy-env/bin/python -c 'import sys; print("%d.%d" % sys.version_info[:2])'))" \
        --env PATH '/opt/astronomy-env/bin:${PATH}' \
        --env PYTHONNOUSERSITE 1 \
    && install -d -m 0755 /out/usr/local/share/jupyter/kernels /out/opt/scidesktop/manifest.d \
    && mv /opt/astronomy-env/share/jupyter/kernels/astronomy /out/usr/local/share/jupyter/kernels/astronomy \
    && rm -rf /opt/astronomy-env/share/jupyter/kernels/python3 \
    && /opt/astronomy-env/bin/python -c 'import importlib.metadata as m, json; pkgs = ("numpy", "scipy", "astropy", "photutils", "specutils", "ccdproc", "reproject", "regions", "astroquery", "pyvo", "astroplan", "sunpy", "healpy", "python-casacore", "emcee", "corner", "ipyaladin"); json.dump({p: m.version(p) for p in pkgs}, open("/out/opt/scidesktop/manifest.d/astronomy-env.json", "w"))' \
    && cat /out/opt/scidesktop/manifest.d/astronomy-env.json \
    && trim-python-env /opt/astronomy-env \
    && rm -rf /tmp/mamba-root /opt/astronomy-env/conda-meta/history \
    && chmod -R a+rX,go-w /opt/astronomy-env /out

FROM ${UBUNTU_IMAGE} AS rootfs
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs

FROM scratch AS component
COPY --from=rootfs /rootfs/ /
COPY --from=build /opt/astronomy-env /opt/astronomy-env
COPY --from=build /out/ /

FROM os AS test
COPY --from=component / /
USER ${NB_UID}
RUN /opt/astronomy-env/bin/python -c 'import json, os, numpy, scipy, pandas, matplotlib, seaborn, sklearn, h5py, astropy, photutils, specutils, ccdproc, reproject, regions, astroquery, pyvo, astroplan, sunpy, healpy, casacore.tables, emcee, corner, ipyaladin, watermark; spec = json.load(open("/usr/local/share/jupyter/kernels/astronomy/kernel.json")); assert os.access(spec["argv"][0], os.X_OK), spec["argv"]; assert spec["env"].get("PYTHONNOUSERSITE") == "1", spec["env"]; print("astronomy-env ok:", spec["display_name"])' \
    && /opt/astronomy-env/bin/python -m pip check \
    && test -r /opt/scidesktop/manifest.d/astronomy-env.json
