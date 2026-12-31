# syntax=docker/dockerfile:1
# sciget, built from a local checkout passed as the named context
# `sciget-src`. Replaced by a COPY from the published sciget image once it
# exists.

# Versions come from docker-bake.hcl.
ARG SCIGET_GO_VERSION
ARG UBUNTU_IMAGE
FROM mirror.gcr.io/library/golang:${SCIGET_GO_VERSION} AS build
ARG TARGETARCH
ARG NB_UID
ARG NB_GID
COPY --from=sciget-src . /src
COPY x86_64-probe/ /probe/
WORKDIR /src
RUN --mount=type=cache,target=/root/go/pkg/mod \
    --mount=type=cache,target=/root/.cache/go-build \
    CGO_ENABLED=0 go build -trimpath -ldflags "-s -w" -o /out/sciget . \
    && /out/sciget --version \
    && install -d -m 0755 /out/manifest \
    && printf '{"sciget": "%s"}\n' "$(/out/sciget --version | awk '{print $NF}')" > /out/manifest/sciget.json \
    && install -d /out/probe \
    && if [ "${TARGETARCH:?}" = arm64 ]; then \
        CGO_ENABLED=0 GOARCH=amd64 go build -trimpath -ldflags "-s -w" -o /out/probe/x86_64-probe /probe/main.go; \
    fi \
    # User or operator desktop shortcuts alongside the live catalog.
    && install -d -m 0755 -o "${NB_UID:?}" -g "${NB_GID:?}" /out/opt/sciget /out/opt/sciget/applications

# Integration files from rootfs/ (hooks, symlinks, config) at their image paths,
# without group or other write permission whatever the checkout's umask.
# On arm64, /etc/sciget/config.json is a link by way of a folder of the notebook
# user, so that the start hook 29-sciget-emulation can choose between two files
# also when the session does not start as root. Other images have the file itself
# and no probe.
FROM ${UBUNTU_IMAGE} AS rootfs
ARG TARGETARCH
ARG NB_UID
ARG NB_GID
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs \
    && o=/arm64/opt/scidesktop \
    && install -d "${o}" /arm64/etc/sciget \
    && install -m 0644 /rootfs/etc/sciget/config.json "${o}/sciget-config.json" \
    # sciget's default arch_arm64 and arch_amd64 together.
    && sed '1s/{/{\n  "arch_arm64": ["aarch64", "arm64", "x86_64", "amd64", "x64", "x86-64"],/' "${o}/sciget-config.json" > "${o}/sciget-config-emulated.json" \
    && install -d -m 0755 -o "${NB_UID:?}" -g "${NB_GID:?}" "${o}/sciget" \
    && ln -s /opt/scidesktop/sciget-config.json "${o}/sciget/config.json" \
    && chown -h "${NB_UID}:${NB_GID}" "${o}/sciget/config.json" \
    && ln -s /opt/scidesktop/sciget/config.json /arm64/etc/sciget/config.json \
    && if [ "${TARGETARCH:?}" = arm64 ]; then \
        rm /rootfs/etc/sciget/config.json && cp -a /arm64/. /rootfs/; \
    fi

# sciget, its system settings (/etc/sciget/config.json, read on every run
# under each user's own) and the hook that downloads the catalogs at start
# (30-sciget). It ships no catalog: which tools an image offers is the choice
# of the catalog component the image copies (sciget-neuroimaging,
# sciget-microscopy, sciget-datascience, sciget-dermatology, sciget-ecology,
# sciget-preclinical, sciget-molecular-imaging), or of the user (`sciget catalog add`).
FROM scratch AS component
COPY --from=rootfs /rootfs/ /
COPY --from=build /out/sciget /usr/local/bin/sciget
COPY --from=build /out/opt/ /opt/
COPY --from=build /out/probe/ /opt/scidesktop/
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
  "whiterabbit": {"description":"OMOP ETL scanner","apps":{
    "WhiteRabbitGUI-whiterabbit 0.10.0":{"version":"20260101","image":"whiterabbit_0.10.0","exec":"whiteRabbit"},
    "Rabbit-in-a-Hat-whiterabbit 0.10.0":{"version":"20260101","image":"whiterabbit_0.10.0","exec":"rabbitInAHat"}
  }},
  "ignored": {"apps":{"ignored 2":{"version":"20260101","show_in_applist":false}}}
}
JSON
sciget catalog add fixture "$HOME/catalog.json"
sciget refresh
result=$(sciget find --json)
echo "$result"
[[ "$result" == *'"name":"viewer/1","tool":"viewer","version":"1"'* ]]
[[ "$result" == *'"description":"Microscope image viewer"'* ]]
[[ "$result" == *'"launchers":[{"label":"viewer","args":["viewer","--gui"]}]'* ]]
[[ "$result" == *'"name":"whiterabbit/0.10.0","tool":"whiterabbit","version":"0.10.0"'* ]]
[[ "$result" == *'{"label":"Rabbit-in-a-Hat","args":["rabbitInAHat"]}'* ]]
[[ "$result" == *'{"label":"WhiteRabbit","args":["whiteRabbit"]}'* ]]
[[ "$result" != *ignored* ]]
EOF
# Catalog pass_env forwards comma-containing values via APPTAINERENV_* and
# skips credential-like variable names and embedded URI credentials.
RUN bash -euo pipefail <<'EOF'
export HOME="$(mktemp -d)"
trap 'rm -rf "$HOME"' EXIT
unset XDG_CONFIG_HOME XDG_CACHE_HOME XDG_DATA_HOME SCIGET_CONFIG
mkdir -p "$HOME/bin" "$HOME/containers/dbtool_1.0_20260101"
printf '#!/bin/sh\nexit 0\n' > "$HOME/bin/apptainer"
chmod 755 "$HOME/bin/apptainer"
: > "$HOME/containers/dbtool_1.0_20260101/dbtool_1.0_20260101.simg"
printf '%s\n' '{"schemaVersion":1,"appJsonUrl":"apps.json"}' > "$HOME/catalog.json"
cat > "$HOME/apps.json" <<'JSON'
{
  "dbtool": {"description":"Database client","apps":{
    "dbtool 1.0":{
      "version":"20260101",
      "image":"dbtool_1.0",
      "pass_env":[
        "PGHOST",
        "PGOPTIONS",
        "PGPORT",
        "OMOP_DB_URL",
        "SQLALCHEMY_URL",
        "JDBC_URL",
        "REDIS_URL",
        "API_KEY_PROD",
        "CUSTOM_ENDPOINT"
      ]
    }
  }}
}
JSON
sciget config set apptainer_path "$HOME/bin/apptainer"
sciget config set container_dir "$HOME/containers"
sciget catalog add fixture "$HOME/catalog.json"
sciget refresh

stderr_file="$HOME/dry-run.stderr"
if ! out=$(
    env -u APPTAINERENV_PGHOST -u SINGULARITYENV_PGHOST \
        -u APPTAINERENV_PGOPTIONS -u SINGULARITYENV_PGOPTIONS \
        -u APPTAINERENV_PGPORT -u SINGULARITYENV_PGPORT \
        -u APPTAINERENV_CUSTOM_ENDPOINT -u SINGULARITYENV_CUSTOM_ENDPOINT \
        PGHOST="db1.internal,db2.internal" \
        PGOPTIONS="-c search_path=cdm,public" \
        PGPORT="5432" \
        OMOP_DB_URL="sentinel-omop-db-url" \
        SQLALCHEMY_URL="sentinel-sqlalchemy-url" \
        JDBC_URL="sentinel-jdbc-url" \
        REDIS_URL="sentinel-redis-url" \
        API_KEY_PROD="sentinel-api-key-prod" \
        CUSTOM_ENDPOINT="postgres://u:secretpass@h/db" \
        sciget exec --dry-run dbtool/1.0 true 2>"$stderr_file"
); then
    cat "$stderr_file" >&2
    exit 1
fi
echo "$out"
if [ -s "$stderr_file" ]; then
    cat "$stderr_file" >&2
    exit 1
fi
[[ " $out " == *" APPTAINERENV_PGHOST=db1.internal,db2.internal "* ]]
[[ " $out " == *" APPTAINERENV_PGOPTIONS='-c search_path=cdm,public' "* ]]
[[ " $out " == *" --env PGPORT=5432 "* ]]
[[ "$out" != *"--env PGHOST="* ]]
[[ "$out" != *"--env PGOPTIONS="* ]]
for leaked in \
    sentinel-omop-db-url OMOP_DB_URL \
    sentinel-sqlalchemy-url SQLALCHEMY_URL \
    sentinel-jdbc-url JDBC_URL \
    sentinel-redis-url REDIS_URL \
    sentinel-api-key-prod API_KEY_PROD \
    secretpass CUSTOM_ENDPOINT; do
    [[ "$out" != *"$leaked"* ]]
done

if ! safe_out=$(
    env -u APPTAINERENV_CUSTOM_ENDPOINT -u SINGULARITYENV_CUSTOM_ENDPOINT \
        CUSTOM_ENDPOINT="https://example.invalid/api" \
        sciget exec --dry-run dbtool/1.0 true 2>"$stderr_file"
); then
    cat "$stderr_file" >&2
    exit 1
fi
if [ -s "$stderr_file" ]; then
    cat "$stderr_file" >&2
    exit 1
fi
[[ " $safe_out " == *" --env CUSTOM_ENDPOINT=https://example.invalid/api "* ]]
EOF
# On arm64, x86_64 tools are listed only with emulation and unpacked containers,
# and a user's or operator's own settings stay. A script stands in for the
# probe, which must be an x86_64 program (ELF machine 3e) and only on arm64.
ARG TARGETARCH
RUN probe=/opt/scidesktop/x86_64-probe; \
    if [ "${TARGETARCH}" = arm64 ]; then [ "$(od -An -tx1 -j18 -N2 "${probe}" | tr -d ' ')" = 3e00 ]; \
    else [ ! -e "${probe}" ] && [ ! -e /opt/scidesktop/sciget ] \
        && [ "$(stat -c '%F %u %a' /etc/sciget/config.json)" = 'regular file 0 644' ]; fi
USER root
RUN rm /etc/sciget/config.json
COPY --from=rootfs /arm64/ /
RUN bash -euo pipefail <<'EOF'
hook=/usr/local/bin/before-notebook.d/29-sciget-emulation
config=/etc/sciget/config.json
choice=/opt/scidesktop/sciget/config.json
image=/opt/scidesktop/sciget-config.json
probe=/opt/scidesktop/x86_64-probe
work="$(mktemp -d)"; chmod 755 "${work}"
machine() { printf '%s\n' "$1" >"${probe}"; chmod 755 "${probe}"; }
# As the notebook user, who does not own /etc/sciget.
start() {
    setpriv --reuid "${NB_UID}" --regid "${NB_GID}" --clear-groups env HOME="${work}/home" "${hook}"
}
value() { HOME="${work}/home" SCIGET_CONFIG="${1:-}" sciget config get arch_arm64; }
hidden() { [ "$(value)" = "${default}" ] && cmp "${config}" "${image}"; }
listed() { [[ "$(value)" == *x86_64* ]] && sciget config get display_start_command | grep -q start_desktop.sh; }
catalogs() { printf '%s\n' "$1" >/etc/sciget/catalogs.json; }
default="$(value)"
dir="${work}/containers"
unpacked="${dir}/tool_1.0_20260101/tool_1.0_20260101.simg"
one="{\"use\":true,\"name\":\"a\",\"url\":\"https://example.invalid/a.json\",\"dir\":\"${dir}\"}"
runs=$'#!/bin/sh\necho x86_64'
fails=$'\x7fELF not for this machine'

catalogs "[${one}]"; mkdir -p "${unpacked}"
rm -f "${probe}"; start; hidden
machine "${fails}"; start; hidden
machine "${runs}"; start; listed
before="$(stat -c %i "${choice}")"; start; [ "$(stat -c %i "${choice}")" = "${before}" ]
echo '{"arch_arm64":["aarch64"]}' >"${work}/user.json"
[[ "$(value "${work}/user.json")" != *x86_64* ]]
# No unpacked containers: a .simg file, other folders, an empty folder, none.
rmdir "${unpacked}"; touch "${unpacked}"; start; hidden
rm "${unpacked}"; mkdir -p "${dir}/modules/tool" "${dir}/tool/tool_1.0_20260101.simg" "${dir}/tool_1.0/tool_1.0.simg"; start; hidden
rm -r "${dir}"; mkdir "${dir}"; start; hidden
rmdir "${dir}"; start; hidden
# Every catalog in use needs them.
mkdir -p "${unpacked}"
b='{"use":true,"name":"b","url":"https://example.invalid/b.json"}'
catalogs "[${one},${b/true/false}]"; start; listed
catalogs "[${one},${b}]"; start; hidden
catalogs "[${one/true/false}]"; start; hidden
catalogs "[${one}]"; start; listed
# The user's catalogs count: one without a folder, by the system's name or its
# own, and a system catalog without a folder that the user has switched off.
mkdir -p "${work}/home/.config/sciget"
mine() { printf '%s\n' "$1" >"${work}/home/.config/sciget/catalogs.json"; }
mine '[{"use":true,"name":"a","url":"https://example.invalid/mine.json"}]'; start; hidden
mine '[{"use":true,"name":"c","url":"https://example.invalid/c.json"}]'; start; hidden
catalogs "[${one},${b}]"
mine '[{"name":"b","use":false}]'; start; listed
# A layout of its own: sciget looks for the containers elsewhere.
own="${one%\}},\"layout\":\"{tool}/{version}/{date}.simg\"}"
catalogs "[${one/\"a\"/\"c\"}]"; mine "[${one}]"; start; listed
mine "[${own}]"; start; hidden
rm "${work}/home/.config/sciget/catalogs.json"; catalogs "[${own}]"; start; hidden
catalogs "[${one}]"
# A catalog list that stops halfway: what it printed first does not count.
mkdir "${work}/bin"
printf '#!/bin/sh\n/usr/local/bin/sciget "$@"; exit 1\n' >"${work}/bin/sciget"; chmod 755 "${work}/bin/sciget"
PATH="${work}/bin:${PATH}" start; hidden; start; listed
# A program that ignores the first signal does not hold up the start.
machine $'#!/bin/bash\ntrap "" TERM\nwhile :; do sleep 1; done'
SECONDS=0; start; hidden; [ "${SECONDS}" -le 7 ]
# Nor do catalogs that cannot be read.
machine "${runs}"
printf '#!/bin/bash\ntrap "" TERM\nwhile :; do sleep 1; done\n' >"${work}/bin/sciget"
SECONDS=0; PATH="${work}/bin:${PATH}" start; hidden; [ "${SECONDS}" -le 14 ]
# Nor does anything else that hangs.
printf '#!/bin/bash\ntrap "" TERM\nwhile :; do sleep 1; done\n' >"${work}/bin/jq"; chmod 755 "${work}/bin/jq"
rm "${choice}"; mkfifo "${choice}"
SECONDS=0; PATH="${work}/bin:${PATH}" start | grep -q 'did not finish'; [ "${SECONDS}" -le 22 ]; hidden
rm "${work}/bin/"*
# What is no link of the image's in the user's folder goes, also if a new link
# cannot be made: nothing that reads the settings can hang on a pipe.
for thing in 'mkfifo' 'mkdir' 'ln -s /dev/zero'; do
    rm -r "${choice}"; ${thing} "${choice}"; chmod 555 "${choice%/*}"
    SECONDS=0; start; listed; [ "${SECONDS}" -le 5 ]
done
printf '#!/bin/sh\nexit 1\n' >"${work}/bin/ln"; chmod 755 "${work}/bin/ln"
rm "${choice}"; mkfifo "${choice}"
PATH="${work}/bin:${PATH}" start | grep -q 'cannot change'
timeout 5 env HOME="${work}/home" sciget config get arch_arm64
machine "${fails}"; start; hidden
machine "${runs}"; chown 0:0 "${choice%/*}"; start | grep -q 'cannot change'; hidden
chown "${NB_UID}:${NB_GID}" "${choice%/*}"; start; listed
# The user's own file in that folder stays.
rm "${choice}"; echo '{"arch_arm64":["mine"]}' >"${choice}"; start; [[ "$(value)" == *mine* ]]
# A session that starts as root, without any capability: what the user can change
# is no longer read.
as_root() { setpriv --bounding-set -all --inh-caps -all env HOME="${work}/home" "${hook}"; }
as_root; listed; [ "$(readlink "${config}")" = "${image%.json}-emulated.json" ]
machine "${fails}"; as_root; hidden; [ "$(readlink "${config}")" = "${image}" ]
[ "$(stat -c %u "${config}" "${image}" "${image%.json}-emulated.json" "${image%/*}" "${config%/*}" | sort -u)" = 0 ]
# The operator's file, even with the hook's own list, and an image built on this
# one with other settings.
sciget config set --system arch_arm64 '["aarch64","arm64","x86_64","amd64","x64","x86-64"]'
[ ! -L "${config}" ]; start; [[ "$(value)" == *x86_64* ]]; as_root; [[ "$(value)" == *x86_64* ]]
rm "${choice}"; ln -sfn "${choice}" "${config}"; machine "${runs}"; start; listed
echo '{"display_start_command":["/bin/true"]}' >"${image}"
start; hidden; [ "$(readlink "${config}")" = "${choice}" ]
as_root; hidden; [ "$(readlink "${config}")" = "${image}" ]
rm -rf "${work}" /etc/sciget/catalogs.json
EOF
