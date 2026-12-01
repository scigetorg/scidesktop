# syntax=docker/dockerfile:1
# Berkeley Advanced Reconstruction Toolbox (BART) at /opt/bart: the CLI binary,
# its bundled runtime shared libraries (so the OS layer stays lean for images
# that do not need BART), and its official Python helpers (bart.py, cfl.py,
# wslsupport.py). Optional component; copied by mrseqdesktop.

ARG UBUNTU_IMAGE
FROM ${UBUNTU_IMAGE} AS build
ARG BART_VERSION
ARG BART_SHA256
ARG TARGETARCH
ARG APT_CACHE_ID
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN --mount=type=cache,id=apt-cache-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/cache/apt,sharing=private \
    --mount=type=cache,id=apt-lists-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/lib/apt/lists,sharing=private \
    apt-get update && apt-get install --no-install-recommends -y \
        build-essential ca-certificates curl gfortran \
        libfftw3-dev liblapacke-dev libopenblas-dev libpng-dev patchelf
RUN --mount=type=bind,from=components,source=fetch,target=/usr/local/bin/fetch \
    : "${BART_VERSION:?}" "${BART_SHA256:?}" \
    && fetch "https://github.com/mrirecon/bart/archive/refs/tags/v${BART_VERSION}.tar.gz" \
        "${BART_SHA256}" /tmp/bart.tar.gz \
    && mkdir -p /tmp/bart && tar -xzf /tmp/bart.tar.gz -C /tmp/bart --strip-components=1 \
    && cd /tmp/bart \
    # Use GCC's native heap trampolines (-ftrampoline-impl=heap) instead of
    # BART's NOEXEC_STACK=1 x86-64 opcode check (which asserts on GCC 15),
    # keeping GNU_STACK non-executable on both amd64 and arm64.
    && printf 'OPT = -O2 -ftrampoline-impl=heap\n' > Makefile.local \
    && make -j"$(nproc)" OPENBLAS=1 NOEXEC_STACK=0 PARALLEL=0 \
    && install -d -m 0755 /opt/bart/lib /opt/bart/python /out/usr/local/bin /out/opt/scidesktop/manifest.d \
    && install -m 0755 bart /opt/bart/bart \
    && install -m 0644 LICENSE /opt/bart/LICENSE \
    && install -m 0644 python/bart.py python/cfl.py python/wslsupport.py /opt/bart/python/ \
    # Bundle runtime shared libraries not shipped in os-ubuntu (FFTW, OpenBLAS,
    # LAPACKE, libpng, OpenMP, Fortran runtime) so BART stays self-contained in
    # /opt/bart without adding apt packages to every scidesktop flavour.
    && ldd /opt/bart/bart | awk '/=> \// {print $3}' | sort -u | while read -r lib; do \
        base="$(basename "${lib}")"; \
        case "${base}" in \
            libc.so.*|libm.so.*|libpthread.so.*|libdl.so.*|librt.so.*|libgcc_s.so.*|libstdc++.so.*|libz.so.*|ld-linux*.so.*) \
                continue ;; \
        esac; \
        cp -L "${lib}" "/opt/bart/lib/${base}"; \
    done \
    && patchelf --set-rpath '$ORIGIN/lib' /opt/bart/bart \
    && for so in /opt/bart/lib/*.so*; do \
        [ -f "${so}" ] || continue; \
        patchelf --set-rpath '$ORIGIN' "${so}" 2>/dev/null || true; \
    done \
    && ln -s /opt/bart/bart /out/usr/local/bin/bart \
    && version="$(/opt/bart/bart version | head -n 1 | tr -d '\r\n')" \
    && printf '{"bart": "%s"}\n' "${version}" > /out/opt/scidesktop/manifest.d/bart.json \
    && cat /out/opt/scidesktop/manifest.d/bart.json \
    && rm -rf /tmp/bart /tmp/bart.tar.gz \
    && chmod -R a+rX,go-w /opt/bart /out

FROM ${UBUNTU_IMAGE} AS rootfs
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs

FROM scratch AS component
COPY --from=rootfs /rootfs/ /
COPY --from=build /opt/bart /opt/bart
COPY --from=build /out/ /

FROM os AS test
COPY --from=component / /
USER ${NB_UID}
RUN bart version \
    && OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 bart phantom -x 16 /tmp/bart-test \
    && test -s /tmp/bart-test.hdr && test -s /tmp/bart-test.cfl \
    && rm -f /tmp/bart-test.hdr /tmp/bart-test.cfl \
    && bash -lc '[ "${BART_TOOLBOX_PATH}" = "/opt/bart" ] && [ "${TOOLBOX_PATH}" = "/opt/bart" ]' \
    && test -r /opt/bart/python/bart.py \
    && test -r /opt/bart/python/cfl.py \
    && test -r /opt/bart/python/wslsupport.py \
    && test -r /opt/scidesktop/manifest.d/bart.json
