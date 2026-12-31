# syntax=docker/dockerfile:1
# Optional OpenMetadata JupyterLab launcher tile drop-in for launcher-links.
# Hidden unless the operator sets SCIDESKTOP_OPENMETADATA_URL.
# Shared by datadesktop and microdesktop.

ARG UBUNTU_IMAGE

FROM ${UBUNTU_IMAGE} AS rootfs
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs \
    && install -d -m 0755 /rootfs/opt/scidesktop/manifest.d \
    && printf '{"dropin_sha256": "%s"}\n' \
        "$(sha256sum /rootfs/etc/scidesktop/launcher-links.d/openmetadata.json | cut -d ' ' -f 1)" \
        > /rootfs/opt/scidesktop/manifest.d/openmetadata-link.json

FROM scratch AS component
COPY --from=rootfs /rootfs/ /

FROM os AS test
COPY --from=component / /
USER ${NB_UID}
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    --mount=type=bind,from=launcher-links,source=/opt/launcher-links,target=/opt/launcher-links \
    /opt/conda/bin/python -c 'import json, sys; sys.path.append("/opt/launcher-links/lib"); from scidesktop_launcher_links.links import collect_links; om = json.load(open("/etc/scidesktop/launcher-links.d/openmetadata.json")); assert om["env"] == "SCIDESKTOP_OPENMETADATA_URL" and om["id"] == "openmetadata" and om["icon"] == "openmetadata", om; assert [l for l in collect_links(environ={}) if l["id"] == "openmetadata"] == []; assert [l for l in collect_links(environ={"SCIDESKTOP_OPENMETADATA_URL": "javascript:alert(1)"}) if l["id"] == "openmetadata"] == []; links = [l for l in collect_links(environ={"SCIDESKTOP_OPENMETADATA_URL": "https://openmetadata.example.org"}) if l["id"] == "openmetadata"]; assert len(links) == 1 and links[0]["title"] == "OpenMetadata" and links[0]["url"] == "https://openmetadata.example.org" and links[0]["icon"] == "openmetadata", links; print("openmetadata-link ok")' \
    && test -r /opt/scidesktop/manifest.d/openmetadata-link.json
