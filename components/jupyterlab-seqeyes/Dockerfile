# syntax=docker/dockerfile:1
# The SeqEyes viewer (MIT) for JupyterLab at /opt/jupyterlab-seqeyes:
# double-clicking a Pulseq .seq file in the file browser opens it. SeqEyes'
# web files come from its published wheel, unmodified; build-page.py joins them
# into one page and labextension/ is the opener, both written here because
# SeqEyes has no JupyterLab extension of its own.
# Not part of the base image; domain images copy it (docs/images.md).

# Versions and checksums come from docker-bake.hcl.
ARG UBUNTU_IMAGE

FROM ${UBUNTU_IMAGE} AS build
ARG SEQEYES_VERSION
ARG SEQEYES_SHA256
ARG TARGETARCH
ARG APT_CACHE_ID
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN --mount=type=cache,id=apt-cache-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/cache/apt,sharing=private \
    --mount=type=cache,id=apt-lists-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/lib/apt/lists,sharing=private \
    apt-get update && apt-get install --no-install-recommends -y curl ca-certificates
# Only the wheel's web files are used: none of its Python is installed or run.
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    --mount=type=bind,from=components,source=fetch,target=/usr/local/bin/fetch \
    --mount=type=bind,from=seqeyes-src,target=/seqeyes-src \
    --mount=type=bind,source=.,target=/src \
    : "${SEQEYES_VERSION:?}" "${SEQEYES_SHA256:?}" \
    && wheel="seqeyes_python-${SEQEYES_VERSION}-py3-none-any.whl" \
    && fetch "https://files.pythonhosted.org/packages/py3/s/seqeyes-python/${wheel}" \
        "${SEQEYES_SHA256}" "/tmp/${wheel}" \
    && /opt/conda/bin/python -m zipfile -e "/tmp/${wheel}" /tmp/wheel \
    && labextension=/out/opt/jupyterlab-seqeyes/lib/share/jupyter/labextensions/jupyterlab-seqeyes \
    && install -d -m 0755 "${labextension}/static" \
    && /opt/conda/bin/python -I /src/build-page.py /tmp/wheel/seqeyes/resources "${labextension}/static/viewer.html" \
    # The name changes with the code, so a browser never runs a cached old one.
    && entry="remoteEntry.$(sha256sum /src/labextension/remoteEntry.js | cut -c 1-20).js" \
    && cp /src/labextension/remoteEntry.js "${labextension}/static/${entry}" \
    && sed "s/remoteEntry\.js/${entry}/" /src/labextension/package.json > "${labextension}/package.json" \
    && grep -q "static/${entry}" "${labextension}/package.json" \
    # The wheel leaves its licence and notices out; the same release's source has them.
    && grep -qx "  \"version\": \"${SEQEYES_VERSION}\"," /seqeyes-src/package.json \
    && install -d -m 0755 /out/opt/jupyterlab-seqeyes/licenses \
    && cp /seqeyes-src/LICENSE.txt /seqeyes-src/THIRD_PARTY_NOTICES.md /seqeyes-src/licenses/license_safe_pns \
        /out/opt/jupyterlab-seqeyes/licenses/ \
    # JupyterLab looks for extensions here without being told.
    && install -d -m 0755 /out/usr/local/share/jupyter/labextensions /out/opt/scidesktop/manifest.d \
    && ln -s /opt/jupyterlab-seqeyes/lib/share/jupyter/labextensions/jupyterlab-seqeyes \
        /out/usr/local/share/jupyter/labextensions/jupyterlab-seqeyes \
    && printf '{"jupyterlab-seqeyes": "%s"}\n' "${SEQEYES_VERSION}" \
        > /out/opt/scidesktop/manifest.d/jupyterlab-seqeyes.json \
    && chmod -R a+rX,go-w /out

FROM scratch AS component
COPY --from=build /out/ /

# The extension is served by the notebook server, so the test borrows the
# Jupyter environment.
FROM os AS test
COPY --from=component / /
USER ${NB_UID}
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    --mount=type=bind,from=jupyter-env,source=/usr/local/etc/jupyter,target=/usr/local/etc/jupyter \
    --mount=type=bind,from=tests,source=viewer-check.py,target=/tmp/viewer-check.py \
    --mount=type=bind,from=components,source=viewer-test,target=/tmp/viewer-test \
    bash /tmp/viewer-test jupyterlab-seqeyes
