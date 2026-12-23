# syntax=docker/dockerfile:1
# The molecular-modeling tools for sciget: replaces the base's sciget-all list with
# the molecular-modeling catalog and its datascience companion.
#
# apps-catalog publishes EESSI tools for this domain and no containers yet, so
# sciget's own tools come from `datascience`.
# Its domain ID in apps-catalog has the British spelling, `molecular-modelling`.
# Configuration only; sciget itself and the CVMFS modulepath hook are in the base.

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
    && printf '{"catalog": "molecular-modeling", "catalogs_sha256": "%s"}\n' \
        "$(sha256sum /rootfs/etc/sciget/catalogs.json | cut -d ' ' -f 1)" \
        > /rootfs/opt/scidesktop/manifest.d/sciget-molecular-modeling.json

FROM scratch AS component
COPY --from=rootfs /rootfs/ /

# On the OS layer with sciget, which must read the file: it ignores nothing
# silently, and a malformed list fails every sciget command.
FROM os AS test
COPY --from=sciget / /
COPY --from=component / /
USER ${NB_UID}
RUN [ "$(sciget catalog list | cut -f 1-3)" = "$(printf 'molecular-modeling\t1\tsystem\ndatascience\t2\tsystem')" ] \
    && [ "$(stat -c '%a %u' /etc/sciget /etc/sciget/catalogs.json)" = "$(printf '755 0\n644 0')" ]
