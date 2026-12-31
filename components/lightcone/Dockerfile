# syntax=docker/dockerfile:1
# Lightcone (`lc`, lightcone-cli) in an isolated venv at /opt/lightcone, backed
# by jupyter-env's Python so no second runtime is shipped, and kept apart from
# the Jupyter environment because of its Dask dependency graph. /usr/local/bin/lc
# gives it a compute catalog sized to the session's Slurm queue. Included in
# scidesktop (docs/images.md).

ARG UBUNTU_IMAGE
FROM ${UBUNTU_IMAGE} AS build
ARG TARGETARCH
ARG APT_CACHE_ID
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN --mount=type=cache,id=apt-cache-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/cache/apt,sharing=private \
    --mount=type=cache,id=apt-lists-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/lib/apt/lists,sharing=private \
    apt-get update && apt-get install --no-install-recommends -y binutils
# A pin changed without ./lock fails here rather than installing the old lock.
RUN --mount=type=bind,from=components,source=check-lock,target=/usr/local/bin/check-lock \
    --mount=type=bind,source=requirements.in,target=/src/requirements.in \
    --mount=type=bind,source=requirements.lock,target=/src/requirements.lock \
    check-lock /src/requirements.in /src/requirements.lock
COPY requirements.lock /tmp/
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    --mount=type=bind,from=components,source=trim-python-env,target=/usr/local/bin/trim-python-env \
    --mount=type=bind,from=components,source=strip-debug,target=/usr/local/bin/strip-debug \
    /opt/conda/bin/python -m venv --without-pip /opt/lightcone \
    && /opt/conda/bin/python -m pip --python /opt/lightcone/bin/python install \
        --no-cache-dir --no-deps --require-hashes --no-compile -r /tmp/requirements.lock \
    && trim-python-env /opt/lightcone \
    && strip-debug --exclude '*/git_annex/*' --exclude '*/git_annex.libs/*' /opt/lightcone/lib \
    # lightcone already requires datalad (components/lightcone/needs), which
    # ships git-annex on PATH (/usr/local/bin/git-annex*) with its AGPL notice.
    # Drop the duplicate ~107 MB git-annex payload here and delegate through
    # /usr/local/bin so dist-info metadata and Python entry points keep working.
    && sp="$(echo /opt/lightcone/lib/python3.*/site-packages)" \
    && test -f "${sp}/git_annex/git-annex" \
    && test -d "${sp}/git_annex.libs" \
    && rm -rf "${sp}/git_annex/git-annex" "${sp}/git_annex/magic.mgc" "${sp}/git_annex.libs" \
    && ln -s /usr/local/bin/git-annex "${sp}/git_annex/git-annex" \
    && ln -sf /usr/local/bin/git-annex /opt/lightcone/bin/git-annex \
    && ln -sf /usr/local/bin/git-annex-shell /opt/lightcone/bin/git-annex-shell \
    && ln -sf /usr/local/bin/git-remote-annex /opt/lightcone/bin/git-remote-annex \
    && ln -sf /usr/local/bin/git-annex /opt/lightcone/bin/git-remote-tor-annex \
    && chmod -R a+rX,go-w /opt/lightcone \
    && install -d -m 0755 /out/manifest \
    && /opt/lightcone/bin/python -c 'import json, importlib.metadata as m; json.dump({p: m.version(p) for p in ("lightcone-cli", "astra-tools", "astra-spec", "dask", "distributed")}, open("/out/manifest/lightcone.json", "w"))' \
    && cat /out/manifest/lightcone.json

# Integration files from rootfs/ (the lc command) at their image paths,
# without group or other write permission whatever the checkout's umask.
FROM ${UBUNTU_IMAGE} AS rootfs
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs

FROM scratch AS component
COPY --from=rootfs /rootfs/ /
COPY --from=build /opt/lightcone /opt/lightcone
COPY --from=build /out/manifest/ /opt/scidesktop/manifest.d/

FROM os AS test
COPY --from=datalad / /
COPY --from=component / /
# /etc/slurm and /run/slurm/conf as the test user's, so test.sh can put the
# slurm component's link and the session queue's configuration there, or a
# site file in their place.
RUN install -d -m 0755 -o "${NB_UID}" /etc/slurm /run/slurm/conf
USER ${NB_UID}
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    --mount=type=bind,source=test.sh,target=/tmp/test.sh bash /tmp/test.sh
