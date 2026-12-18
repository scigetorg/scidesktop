# syntax=docker/dockerfile:1
# sciget, built from a local checkout passed as the named context
# `sciget-src`. Replaced by a COPY from the published sciget image once it
# exists.

# Versions come from docker-bake.hcl.
ARG SCIGET_GO_VERSION
ARG UBUNTU_IMAGE
FROM docker.io/library/golang:${SCIGET_GO_VERSION} AS build
ARG NB_UID
ARG NB_GID
COPY --from=sciget-src . /src
WORKDIR /src
# Add a read-only JSON view of sciget's resolved apps for the desktop.
COPY desktop_apps.go desktop_apps.patch ./
RUN git apply --unidiff-zero desktop_apps.patch
RUN --mount=type=cache,target=/root/go/pkg/mod \
    --mount=type=cache,target=/root/.cache/go-build \
    CGO_ENABLED=0 go build -trimpath -ldflags "-s -w" -o /out/sciget . \
    && /out/sciget --version \
    && install -d -m 0755 /out/manifest \
    && printf '{"sciget": "%s"}\n' "$(/out/sciget --version | awk '{print $NF}')" > /out/manifest/sciget.json \
    # User or operator desktop shortcuts alongside the live catalog.
    && install -d -m 0755 -o "${NB_UID:?}" -g "${NB_GID:?}" /out/opt/sciget /out/opt/sciget/applications

# Integration files from rootfs/ (hooks, symlinks, config) at their image paths,
# without group or other write permission whatever the checkout's umask.
FROM ${UBUNTU_IMAGE} AS rootfs
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs

# sciget, its system settings (/etc/sciget/config.json, read on every run
# under each user's own) and the hook that downloads the catalogs at start
# (30-sciget). It ships no catalog: which tools an image offers is the choice
# of the catalog component the image copies (sciget-neuroimaging,
# sciget-microscopy, sciget-datascience, sciget-dermatology, sciget-preclinical,
# sciget-molecular-imaging), or of the user (`sciget catalog add`).
FROM scratch AS component
COPY --from=rootfs /rootfs/ /
COPY --from=build /out/sciget /usr/local/bin/sciget
COPY --from=build /out/opt/ /opt/
COPY --from=build /out/manifest/ /opt/scidesktop/manifest.d/

FROM os AS test
COPY --from=component / /
RUN sciget --version \
    && test -x /usr/local/bin/before-notebook.d/30-sciget \
    # sciget reads the system file: a misnamed or malformed one is ignored.
    # No catalog comes with it.
    && [ -z "$(sciget catalog list)" ] && [ ! -e /etc/sciget/catalogs.json ] \
    && sciget config get display_start_command | grep -q /opt/scidesktop/start_desktop.sh \
    && test "$(stat -c %u /opt/sciget/applications)" = "${NB_UID}"
# The start hook's refresh log goes to sciget's cache folder, which
# XDG_CACHE_HOME moves out of the home.
RUN XDG_CACHE_HOME=/tmp/xdg-cache /usr/local/bin/before-notebook.d/30-sciget \
    && for _ in $(seq 100); do [ -e /tmp/xdg-cache/sciget/refresh.log ] && break; sleep 0.1; done \
    && test -e /tmp/xdg-cache/sciget/refresh.log \
    && test ! -e "$(getent passwd "${NB_USER}" | cut -d: -f6)/.cache/sciget"
# The desktop JSON must use sciget's actual visibility and architecture rules.
RUN bash -euo pipefail <<'EOF'
export HOME="$(mktemp -d)"
trap 'rm -rf "$HOME"' EXIT
printf '%s\n' '{"schemaVersion":1,"appJsonUrl":"apps.json"}' > "$HOME/catalog.json"
cat > "$HOME/apps.json" <<'JSON'
{
  "viewer": {"description":"Microscope image viewer","apps":{
    "viewerGUI-viewer 1":{"version":"20260101","image":"viewer_1","exec":"viewer --gui"},
    "hiddenGUI-viewer 1":{"version":"20260101","image":"viewer_1","exec":"private","show_in_applist":false},
    "otherGUI-viewer 1":{"version":"20260101","image":"viewer_1","exec":"wrong-cpu","architecture":"other-cpu"}
  }},
  "ignored": {"apps":{"ignored 2":{"version":"20260101","show_in_applist":false}}}
}
JSON
sciget catalog add fixture "$HOME/catalog.json"
sciget refresh
result=$(sciget app-list)
echo "$result"
[[ "$result" == *'"description":"Microscope image viewer"'* ]]
[[ "$result" == *'"launchers":[{"label":"viewer","args":["viewer","--gui"]}]'* ]]
[[ "$result" != *ignored* ]]
EOF
