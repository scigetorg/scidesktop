# syntax=docker/dockerfile:1
# Julia 1.14 and KomaMRI at /opt/julia: the official Julia binary, a precompiled
# KomaMRI + IJulia environment at /opt/julia/env (matching day2/simulation/setup.jl's
# Pkg.activate("/opt/julia/env")) and depot at /opt/julia/depot, the Julia 1.14
# Jupyter kernel, and a jupyter-server-proxy tile for KomaUI on port 9384.
# Optional component; copied by mrseqdesktop.

ARG UBUNTU_IMAGE
FROM ${UBUNTU_IMAGE} AS build
ARG JULIA_VERSION
ARG JULIA_SHA256_AMD64
ARG JULIA_SHA256_ARM64
ARG TARGETARCH
ARG APT_CACHE_ID
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN --mount=type=cache,id=apt-cache-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/cache/apt,sharing=private \
    --mount=type=cache,id=apt-lists-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/lib/apt/lists,sharing=private \
    apt-get update && apt-get install --no-install-recommends -y \
        ca-certificates curl python3
RUN --mount=type=bind,from=components,source=target-arch,target=/usr/local/bin/target-arch \
    --mount=type=bind,from=components,source=fetch,target=/usr/local/bin/fetch \
    : "${JULIA_VERSION:?}" "${JULIA_SHA256_AMD64:?}" "${JULIA_SHA256_ARM64:?}" \
    && case "${TARGETARCH}" in \
        amd64) sha="${JULIA_SHA256_AMD64}" dir="x64" \
               cpu_target="generic;sandybridge,-xsaveopt,clone_all;haswell,-rdrnd,base(1);x86-64-v4,-rdrnd,base(1)" ;; \
        arm64) sha="${JULIA_SHA256_ARM64}" dir="aarch64" \
               cpu_target="generic;cortex-a57;thunderx2t99;carmel,clone_all;apple-m1,base(3);neoverse-512tvb,base(3)" ;; \
        *) echo "unsupported TARGETARCH: ${TARGETARCH}" >&2; exit 1 ;; \
    esac \
    && minor="${JULIA_VERSION%.*}" \
    && url="https://julialang-s3.julialang.org/bin/linux/${dir}/${minor}/julia-${JULIA_VERSION}-linux-$(target-arch uname).tar.gz" \
    && fetch "${url}" "${sha}" /tmp/julia.tar.gz \
    && install -d -m 0755 /opt/julia/dist /opt/julia/env /opt/julia/depot \
    && tar -xzf /tmp/julia.tar.gz -C /opt/julia/dist --strip-components=1 \
    && printf '%s\n' "${cpu_target}" > /opt/julia/cpu-target \
    && rm -f /tmp/julia.tar.gz

COPY Project.toml Manifest.toml /opt/julia/env/
RUN JULIA_DEPOT_PATH="/opt/julia/depot:" \
    JULIA_PROJECT="/opt/julia/env" \
    JULIA_CPU_TARGET="$(cat /opt/julia/cpu-target)" \
    /opt/julia/dist/bin/julia -e 'using Pkg; Pkg.instantiate(); Pkg.precompile()'
RUN install -d -m 0755 /out/usr/local/bin /out/usr/local/share/jupyter/kernels /out/opt/scidesktop/manifest.d \
    && JULIA_DEPOT_PATH="/opt/julia/depot:" \
       JULIA_PROJECT="/opt/julia/env" \
       JUPYTER_DATA_DIR="/out/usr/local/share/jupyter" \
       /opt/julia/dist/bin/julia -e 'using IJulia; installkernel("Julia"; env=Dict("JULIA_NUM_THREADS" => "auto"))' \
    # Route the kernelspec through /opt/julia/bin/julia so every user (including
    # HPC foreign UIDs) stacks $HOME/.julia in front of /opt/julia/depot.
    && python3 -c 'import glob, json; p = glob.glob("/out/usr/local/share/jupyter/kernels/julia-*/kernel.json"); assert len(p) == 1, p; spec = json.load(open(p[0])); spec["argv"][0] = "/opt/julia/bin/julia"; json.dump(spec, open(p[0], "w"), indent=2)' \
    && ln -s /opt/julia/bin/julia /out/usr/local/bin/julia \
    && python3 -c 'import json, tomllib; m = tomllib.load(open("/opt/julia/env/Manifest.toml", "rb")); deps = m["deps"]; out = {"julia": m["julia_version"], **{k: deps[k][0]["version"] for k in ("IJulia", "KomaMRI", "KomaMRIBase", "KomaMRICore", "KomaMRIFiles", "KomaMRIPlots")}}; json.dump(out, open("/out/opt/scidesktop/manifest.d/julia.json", "w"))' \
    && cat /out/opt/scidesktop/manifest.d/julia.json \
    # Drop Julia's own test suite and non-active package dev/docs/benchmark
    # Manifest.toml files (only /opt/julia/env/Manifest.toml defines the active
    # environment; package tarballs only use Project.toml / Artifacts.toml).
    && rm -rf /opt/julia/depot/logs /opt/julia/dist/share/julia/test \
    && find /opt/julia/dist /opt/julia/depot/packages \
        -name 'Manifest.toml' -delete \
    && chmod -R a+rX,go-w /opt/julia /out

FROM ${UBUNTU_IMAGE} AS rootfs
COPY rootfs/ /rootfs/
RUN chmod 0755 /rootfs/opt/julia/bin/julia /rootfs/opt/julia/bin/komaui-server \
    && chmod -R a+rX,go-w /rootfs

FROM scratch AS component
COPY --from=rootfs /rootfs/ /
COPY --from=build /opt/julia /opt/julia
COPY --from=build /out/ /

FROM os AS test
COPY --from=component / /
USER ${NB_UID}
RUN julia --version \
    && julia -e 'import Pkg, Libdl; Pkg.activate("/opt/julia/env"); Pkg.instantiate(); using Downloads, LibCURL_jll, LibGit2_jll, OpenSSL_jll, p7zip_jll, KomaMRI, KomaMRICore, KomaMRIFiles, KomaMRIFiles.MAT; curl_ver = pkgversion(LibCURL_jll); @assert curl_ver >= v"8.23.0" curl_ver; @assert pkgversion(OpenSSL_jll) >= v"3.5.10" pkgversion(OpenSSL_jll); @assert pkgversion(LibGit2_jll) >= v"1.9.8" pkgversion(LibGit2_jll); rt_curl = unsafe_string(ccall((:curl_version, LibCURL_jll.libcurl), Cstring, ())); curl_libs = filter(p -> occursin("libcurl", p), Libdl.dllist()); println("libcurl ok: LibCURL_jll=", curl_ver, " runtime=", rt_curl, " loaded=", curl_libs); sys = Scanner(); seq = PulseDesigner.EPI_example(); obj = brain_phantom2D()[1:50:end]; raw = simulate(obj, seq, sys); @assert length(raw.profiles) > 0; println("julia-komamri ok: ", VERSION, " KomaMRI=", pkgversion(KomaMRI), " profiles=", length(raw.profiles))' \
    && test -x /opt/julia/bin/julia \
    && test -x /opt/julia/bin/komaui-server \
    # .github/scan-exceptions.txt: KomaUI has no protected route, Bonito's only use of MbedTLS.
    && ! grep -qi 'ProtectedRoute' /opt/julia/bin/komaui-server \
    && [ "$(grep -rl --include='*.jl' 'MbedTLS' /opt/julia/depot/packages/Bonito/*/src)" = "$(ls /opt/julia/depot/packages/Bonito/*/src/HTTPServer/protectedroute.jl)" ] \
    && test -r /usr/local/share/jupyter/kernels/julia-1.14/kernel.json \
    && grep -q '"/opt/julia/bin/julia"' /usr/local/share/jupyter/kernels/julia-1.14/kernel.json \
    && test -r /opt/scidesktop/manifest.d/julia.json
