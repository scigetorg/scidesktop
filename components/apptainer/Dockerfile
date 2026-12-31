# syntax=docker/dockerfile:1
# Apptainer built from source on plain Ubuntu of the OS layer's release: the
# same release gives the same library ABI, and building off the OS layer means
# an OS package update (a snapshot bump) does not rebuild Apptainer or change
# its layer. The test runs it on the real OS layer and fails on any missing
# library. Built --without-suid: scidesktop runs Apptainer strictly through
# unprivileged user namespaces and never ships the SUID-root starter binary.

# Versions come from docker-bake.hcl.
ARG APPTAINER_GO_VERSION
ARG UBUNTU_IMAGE
FROM mirror.gcr.io/library/golang:${APPTAINER_GO_VERSION} AS go

FROM ${UBUNTU_IMAGE} AS build
ARG APPTAINER_VERSION
ARG APPTAINER_SHA256
ARG APPTAINER_GRPC_VERSION
# Go modules raised past the release's own pins for their security fixes, in
# Apptainer and in the gocryptfs source it bundles.
ARG APPTAINER_CRYPTO_VERSION
ARG APPTAINER_JOSE_VERSION
ARG APPTAINER_COMPRESS_VERSION
ARG APPTAINER_GO_ARCHIVE_VERSION
ARG APPTAINER_NET_VERSION
ARG TARGETARCH
ARG APT_CACHE_ID
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN --mount=type=cache,id=apt-cache-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/cache/apt,sharing=private \
    --mount=type=cache,id=apt-lists-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/lib/apt/lists,sharing=private \
    apt-get update && apt-get install --no-install-recommends -y \
        autoconf automake build-essential ca-certificates cryptsetup curl git libattr1-dev \
        libfuse3-dev liblzo2-dev liblz4-dev liblzma-dev libprotobuf-c-dev \
        libseccomp-dev libsubid-dev libtalloc-dev libtool libzstd-dev \
        pkg-config zlib1g-dev
COPY --from=go /usr/local/go /usr/local/go
ENV PATH=/usr/local/go/bin:${PATH} GOTOOLCHAIN=local
RUN --mount=type=bind,from=components,source=fetch,target=/usr/local/bin/fetch \
    --mount=type=cache,target=/root/go/pkg/mod \
    --mount=type=cache,target=/root/.cache/go-build \
    : "${APPTAINER_VERSION:?}" "${APPTAINER_SHA256:?}" "${APPTAINER_GRPC_VERSION:?}" \
      "${APPTAINER_CRYPTO_VERSION:?}" "${APPTAINER_JOSE_VERSION:?}" \
      "${APPTAINER_COMPRESS_VERSION:?}" "${APPTAINER_GO_ARCHIVE_VERSION:?}" \
      "${APPTAINER_NET_VERSION:?}" \
    && fetch \
        "https://github.com/apptainer/apptainer/releases/download/v${APPTAINER_VERSION}/apptainer-${APPTAINER_VERSION}.tar.gz" \
        "${APPTAINER_SHA256}" /tmp/apptainer.tar.gz \
    && mkdir -p /tmp/apptainer \
    && tar -xzf /tmp/apptainer.tar.gz --strip-components=1 -C /tmp/apptainer \
    && rm -f /tmp/apptainer.tar.gz \
    && cd /tmp/apptainer \
    && go get "google.golang.org/grpc@v${APPTAINER_GRPC_VERSION}" \
        "golang.org/x/crypto@v${APPTAINER_CRYPTO_VERSION}" \
        "github.com/go-jose/go-jose/v4@v${APPTAINER_JOSE_VERSION}" \
        "github.com/klauspost/compress@v${APPTAINER_COMPRESS_VERSION}" \
        "github.com/moby/go-archive@v${APPTAINER_GO_ARCHIVE_VERSION}" \
        "golang.org/x/net@v${APPTAINER_NET_VERSION}" \
    && go mod tidy && go mod vendor \
    && test "$(go list -m -f '{{.Version}}' google.golang.org/grpc)" = "v${APPTAINER_GRPC_VERSION}" \
    && test "$(go list -m -f '{{.Version}}' golang.org/x/crypto)" = "v${APPTAINER_CRYPTO_VERSION}" \
    && test "$(go list -m -f '{{.Version}}' github.com/go-jose/go-jose/v4)" = "v${APPTAINER_JOSE_VERSION}" \
    && test "$(go list -m -f '{{.Version}}' github.com/klauspost/compress)" = "v${APPTAINER_COMPRESS_VERSION}" \
    && test "$(go list -m -f '{{.Version}}' github.com/moby/go-archive)" = "v${APPTAINER_GO_ARCHIVE_VERSION}" \
    && test "$(go list -m -f '{{.Version}}' golang.org/x/net)" = "v${APPTAINER_NET_VERSION}" \
    && ./scripts/download-dependencies \
    && archive="$(echo gocryptfs_v*_src-deps.tar.gz)" && test -f "${archive}" \
    && tar -xf "${archive}" \
    && (cd "${archive%.tar.gz}" \
        && go get "golang.org/x/crypto@v${APPTAINER_CRYPTO_VERSION}" \
        && go mod tidy && go mod vendor \
        && test "$(go list -m -f '{{.Version}}' golang.org/x/crypto)" = "v${APPTAINER_CRYPTO_VERSION}") \
    && tar -czf "${archive}" "${archive%.tar.gz}" && rm -rf "${archive%.tar.gz}" \
    && ./scripts/compile-dependencies \
    && printf '%s\n' "${APPTAINER_VERSION}" > VERSION \
    && ./mconfig --prefix=/opt/apptainer --without-suid \
    && make -C builddir \
    && make -C builddir install \
    && ./scripts/install-dependencies \
    # Strip DWARF debug sections from built Go and helper binaries while
    # preserving .go.buildinfo and .gopclntab (verified via `go version -m` below).
    && strip --strip-debug \
        /opt/apptainer/bin/apptainer \
        /opt/apptainer/libexec/apptainer/bin/starter \
        /opt/apptainer/libexec/apptainer/bin/gocryptfs \
        /opt/apptainer/libexec/apptainer/bin/fuse2fs \
    && go version -m /opt/apptainer/bin/apptainer | grep -q "golang.org/x/crypto" \
    && go version -m /opt/apptainer/libexec/apptainer/bin/gocryptfs | grep -q "golang.org/x/crypto" \
    && rm -rf /opt/apptainer/libexec/apptainer/cni \
    && sed -i 's/^allow setuid = yes/allow setuid = no/' /opt/apptainer/etc/apptainer/apptainer.conf \
    && install -d -m 0755 /out/manifest \
    && printf '{"apptainer": "%s"}\n' "$(/opt/apptainer/bin/apptainer --version | awk '{print $NF}')" \
        > /out/manifest/apptainer.json

# Integration files from rootfs/ (hooks, symlinks, config) at their image paths,
# without group or other write permission whatever the checkout's umask.
FROM ${UBUNTU_IMAGE} AS rootfs
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs

# Apptainer, its command links and its startup hook (10-apptainer).
FROM scratch AS component
COPY --from=rootfs /rootfs/ /
COPY --from=build /opt/apptainer /opt/apptainer
COPY --from=build /out/manifest/ /opt/scidesktop/manifest.d/

FROM os AS test
COPY --from=startup / /
COPY --from=component / /
RUN set -e \
    && apptainer --version && singularity --version \
    # .github/scan-exceptions.txt: Docker's client is linked, its daemon and registry
    # packages are not.
    && grep -q 'github.com/docker/docker/client' /opt/apptainer/bin/apptainer \
    && ! grep -qE 'github.com/docker/docker/(daemon|registry)' /opt/apptainer/bin/apptainer \
    && test -x /usr/local/bin/before-notebook.d/10-apptainer \
    && test ! -e /opt/apptainer/libexec/apptainer/bin/starter-suid \
    && grep -qx 'allow setuid = no' /opt/apptainer/etc/apptainer/apptainer.conf \
    && test -x /opt/apptainer/libexec/apptainer/bin/proot \
    && test -x /opt/apptainer/libexec/apptainer/bin/mksquashfs \
    && fuse2fs_out="$(/opt/apptainer/libexec/apptainer/bin/fuse2fs --version 2>&1)" \
    && grep -qi fuse2fs <<<"${fuse2fs_out}" \
    && missing=$(find /opt/apptainer -type f -perm -u+x -exec sh -c '[ "$(head -c 4 "$1" | tail -c 3)" = ELF ] && ldd "$1" 2>/dev/null | grep "not found" | sed "s|^|$1: |"' _ {} \; ) \
    && { [ -z "${missing}" ] || { echo "${missing}"; exit 1; }; }
# APPTAINER_NV=1 only when the driver is loaded and the notebook user can
# read nvidiactl, also when the hook is sourced as root; an explicit value is
# kept. APPTAINER_UNDERLAY=1 on LinuxKit kernels only (and kept when explicitly
# set, e.g. APPTAINER_UNDERLAY=0), in both 12-apptainer-env.sh and
# /etc/profile.d/apptainer.sh + /etc/bash.bashrc.d/apptainer.sh.
RUN mock="$(mktemp -d)" && chmod 755 "${mock}" && mkdir -p "${mock}/dev" "${mock}/proc/driver/nvidia" "${mock}/proc/sys/kernel" \
    && nv() { env -u APPTAINER_NV SCIDESKTOP_DEV_ROOT="${mock}/dev" SCIDESKTOP_PROC_ROOT="${mock}/proc" "$@" \
        bash -ec '. /usr/local/bin/before-notebook.d/12-apptainer-env.sh; echo "${APPTAINER_NV:-unset}"'; } \
    && touch "${mock}/proc/driver/nvidia/version" && [ "$(nv)" = unset ] \
    && install -m 0600 /dev/null "${mock}/dev/nvidiactl" && [ "$(nv)" = unset ] \
    && chmod 0666 "${mock}/dev/nvidiactl" && [ "$(nv)" = 1 ] \
    && [ "$(nv runuser -u "${NB_USER}" --)" = 1 ] \
    && [ "$(nv APPTAINER_NV=0)" = 0 ] \
    && ul() { env -u APPTAINER_UNDERLAY SCIDESKTOP_DEV_ROOT="${mock}/dev" SCIDESKTOP_PROC_ROOT="${mock}/proc" "$@" \
        bash -ec '. /usr/local/bin/before-notebook.d/12-apptainer-env.sh; echo "${APPTAINER_UNDERLAY:-unset}"'; } \
    && ul_prof() { env -u APPTAINER_UNDERLAY SCIDESKTOP_PROC_ROOT="${mock}/proc" "$@" \
        sh -ec '. /etc/profile.d/apptainer.sh; echo "${APPTAINER_UNDERLAY:-unset}"'; } \
    && ul_bash() { env -u APPTAINER_UNDERLAY SCIDESKTOP_PROC_ROOT="${mock}/proc" "$@" \
        bash -ec '. /etc/bash.bashrc.d/apptainer.sh; echo "${APPTAINER_UNDERLAY:-unset}"'; } \
    && printf '6.8.0-49-generic\n' > "${mock}/proc/sys/kernel/osrelease" \
    && [ "$(ul)" = unset ] && [ "$(ul_prof)" = unset ] && [ "$(ul_bash)" = unset ] \
    && [ "$(ul APPTAINER_UNDERLAY=1)" = 1 ] \
    && printf '7.0.0-44-generic' > "${mock}/proc/sys/kernel/osrelease" \
    && [ "$(ul)" = unset ] && [ "$(ul_prof)" = unset ] && [ "$(ul_bash)" = unset ] \
    && printf '6.12.5-linuxkit\n' > "${mock}/proc/sys/kernel/osrelease" \
    && [ "$(ul)" = 1 ] && [ "$(ul_prof)" = 1 ] && [ "$(ul_bash)" = 1 ] \
    && printf '7.0.14-linuxkit' > "${mock}/proc/sys/kernel/osrelease" \
    && [ "$(ul)" = 1 ] && [ "$(ul_prof)" = 1 ] && [ "$(ul APPTAINER_UNDERLAY=0)" = 0 ] \
    && [ "$(ul SINGULARITY_UNDERLAY=0)" = unset ] && [ "$(ul_prof SINGULARITY_UNDERLAY=0)" = unset ] \
    && [ "$(ul SCIDESKTOP_KERNEL_RELEASE=6.8.0-49-generic)" = unset ] \
    && [ "$(ul SCIDESKTOP_KERNEL_RELEASE=7.0.14-linuxkit)" = 1 ] \
    && rm -rf "${mock}"
# apptainer.sh prints a static warning only for regular root/self-owned markers
# (never cat'ing arbitrary contents or following symlinks in shared /tmp).
RUN set -e \
    && printf 'INJECTED_ESCAPE_MARKER\n' > /tmp/.scidesktop-containers-unavailable \
    && out=$(runuser -u "${NB_USER}" -- bash -ec '. /etc/bash.bashrc.d/apptainer.sh' 2>&1) \
    && echo "${out}" | grep -q 'Containers are unavailable here:' \
    && ! echo "${out}" | grep -q 'INJECTED_ESCAPE_MARKER' \
    && rm -f /tmp/.scidesktop-containers-unavailable \
    && ln -s /etc/hostname /tmp/.scidesktop-containers-unavailable \
    && out=$(runuser -u "${NB_USER}" -- bash -ec '. /etc/bash.bashrc.d/apptainer.sh' 2>&1) \
    && [ -z "${out}" ] \
    && rm -f /tmp/.scidesktop-containers-unavailable
# 21-apptainer-bindpath.sh preserves caller glob options (noglob, failglob,
# dotglob) and GLOBIGNORE, and never binds empty /mnt.
RUN set -e \
    && [ -d /mnt ] && [ -z "$(ls -A /mnt)" ] \
    && out=$(env -u APPTAINER_BIND -u APPTAINER_BINDPATH -u SINGULARITY_BIND -u SINGULARITY_BINDPATH \
        bash -ec 'set -f; . /usr/local/bin/before-notebook.d/21-apptainer-bindpath.sh; case $- in *f*) ;; *) exit 1 ;; esac; printf "%s" "${APPTAINER_BINDPATH:-}"') \
    && case ",${out}," in *",/mnt,"*) exit 1 ;; esac \
    && out=$(env -u APPTAINER_BIND -u APPTAINER_BINDPATH -u SINGULARITY_BIND -u SINGULARITY_BINDPATH \
        bash -ec 'shopt -s failglob; . /usr/local/bin/before-notebook.d/21-apptainer-bindpath.sh; shopt -q failglob; printf "%s" "${APPTAINER_BINDPATH:-}"') \
    && case ",${out}," in *",/mnt,"*) exit 1 ;; esac \
    && out=$(env -u APPTAINER_BIND -u APPTAINER_BINDPATH -u SINGULARITY_BIND -u SINGULARITY_BINDPATH \
        bash -ec 'unset GLOBIGNORE; shopt -s dotglob; . /usr/local/bin/before-notebook.d/21-apptainer-bindpath.sh; shopt -q dotglob; [ -z "${GLOBIGNORE+x}" ]; printf "%s" "${APPTAINER_BINDPATH:-}"') \
    && case ",${out}," in *",/mnt,"*) exit 1 ;; esac \
    && touch /mnt/.probe \
    && out=$(env -u APPTAINER_BIND -u APPTAINER_BINDPATH -u SINGULARITY_BIND -u SINGULARITY_BINDPATH \
        bash -ec 'GLOBIGNORE="*"; shopt -u dotglob; . /usr/local/bin/before-notebook.d/21-apptainer-bindpath.sh; [ "${GLOBIGNORE}" = "*" ]; if shopt -q dotglob; then exit 1; fi; printf "%s" "${APPTAINER_BINDPATH:-}"') \
    && rm -f /mnt/.probe \
    && case ",${out}," in *",/mnt,"*) ;; *) exit 1 ;; esac
