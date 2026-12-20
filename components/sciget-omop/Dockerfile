# syntax=docker/dockerfile:1
# The OMOP tools for sciget: narrows /etc/sciget/catalogs.json (overriding the
# base's sciget-all) to the OMOP domain catalog plus the active datascience
# companion catalog.
#
# While the `omop` domain is being published to apps-catalog/domains.json, the
# `omop` entry is pre-registered with `"use": false` so `sciget refresh`,
# `sciget find`, `eessi-catalog`, and `cvmfs-domain-modules` operate cleanly
# against `datascience` (which provides `postgresanalytics`, `rstudio`, and
# `datascience/eessi.json`). Once `omop` is published to domains.json, flip
# `"use": true` here so both `sciget` and `eessi-catalog` activate it
# system-wide. Configuration only; sciget itself and the CVMFS modulepath hook
# are in the base.

ARG UBUNTU_IMAGE

# Integration files from rootfs/ at their image paths, readable and without
# group or other write permission whatever the checkout's umask.
FROM ${UBUNTU_IMAGE} AS rootfs
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
COPY rootfs/ /rootfs/
# The manifest identifies the catalog list by content, so a change to it
# shows in an image's manifest.
RUN chmod -R a+rX,go-w /rootfs \
    && install -d -m 0755 /rootfs/opt/scidesktop/manifest.d \
    && printf '{"catalog": "omop", "catalogs_sha256": "%s"}\n' \
        "$(sha256sum /rootfs/etc/sciget/catalogs.json | cut -d ' ' -f 1)" \
        > /rootfs/opt/scidesktop/manifest.d/sciget-omop.json

FROM scratch AS component
COPY --from=rootfs /rootfs/ /

# On the OS layer with sciget, which must read the file: it ignores nothing
# silently, and a malformed list fails every sciget command.
FROM os AS test
COPY --from=sciget / /
COPY --from=component / /
USER ${NB_UID}
RUN [ "$(sciget catalog list | cut -f 1-3)" = "$(printf 'omop\t-\tsystem\ndatascience\t1\tsystem')" ] \
    && [ "$(stat -c '%a %u' /etc/sciget /etc/sciget/catalogs.json)" = "$(printf '755 0\n644 0')" ]
