# syntax=docker/dockerfile:1
# Lmod built from its release tarball on plain Ubuntu of the OS layer's
# release, so an OS package update (a snapshot bump) does not rebuild it or
# change its layer. Runtime needs lua5.4, lua-posix, lua-filesystem and tcl
# from the OS layer; the test runs it there.

# Versions come from docker-bake.hcl.
ARG UBUNTU_IMAGE

FROM ${UBUNTU_IMAGE} AS build
ARG LMOD_VERSION
ARG LMOD_SHA256
ARG TARGETARCH
ARG APT_CACHE_ID
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN --mount=type=cache,id=apt-cache-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/cache/apt,sharing=private \
    --mount=type=cache,id=apt-lists-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/lib/apt/lists,sharing=private \
    apt-get update && apt-get install --no-install-recommends -y \
        gcc make bc pkg-config liblua5.4-dev tcl-dev \
        lua5.4 lua-posix lua-filesystem tcl curl ca-certificates
RUN --mount=type=bind,from=components,source=fetch,target=/usr/local/bin/fetch \
    : "${LMOD_VERSION:?}" "${LMOD_SHA256:?}" \
    && fetch "https://github.com/TACC/Lmod/archive/refs/tags/${LMOD_VERSION}.tar.gz" \
        "${LMOD_SHA256}" /tmp/lmod.tar.gz \
    && mkdir -p /tmp/lmod && tar -xzf /tmp/lmod.tar.gz -C /tmp/lmod --strip-components=1 \
    && cd /tmp/lmod \
    # The build has no csh to find; the image's is /bin/csh (tcsh component).
    && ./configure --prefix=/opt/apps --with-spiderCacheDir=/var/cache/lmod PATH_TO_CSH=/bin/csh \
    && make install \
    && /opt/apps/lmod/lmod/libexec/lmod --version 2>&1 | grep -F "${LMOD_VERSION}" \
    && install -d -m 0755 /out/manifest \
    && printf '{"lmod": "%s"}\n' "${LMOD_VERSION}" > /out/manifest/lmod.json \
    # Start-up hook for the Jupyter server: just the variables jupyterlmod and
    # Lmod's commands need, taken from Lmod's own init. Sourcing the full init
    # there would also export BASH_ENV and the module functions, making every
    # later bash process the server starts load Lmod again.
    && install -d -m 0755 /out/hooks \
    && { printf '%s\n' '# Generated at build time from Lmod'"'"'s init (components/lmod/Dockerfile).' \
           '# Sourced by start.sh: Lmod'"'"'s variables for the Jupyter server (jupyterlmod).'; \
         env -i HOME=/root PATH=/usr/bin:/bin bash -c '. /opt/apps/lmod/lmod/init/profile >/dev/null 2>&1; \
           for v in LMOD_CMD LMOD_DIR LMOD_PKG LMOD_ROOT MODULESHOME MODULEPATH MODULEPATH_ROOT; do \
             [ -n "${!v:-}" ] || { echo "Lmod init did not set ${v}" >&2; exit 1; }; \
             printf "[ -n \"\${%s:-}\" ] || export %s=%q\n" "${v}" "${v}" "${!v}"; \
           done'; } > /out/hooks/15-lmod.sh \
    && chmod 0644 /out/hooks/15-lmod.sh

# The standard avail hook only sees whole MODULEPATH directories. Add a
# display style at Lmod's grouping step, after terse output has returned.
# Fail the build if a new release moves either integration point.
RUN --mount=type=bind,source=ScidesktopAvail.lua,target=/ScidesktopAvail.lua \
    cd /opt/apps/lmod/lmod/libexec \
    && install -m 0644 /ScidesktopAvail.lua . \
    && test "$(grep -Fxc 'local function regroup_avail_blocks(availStyle, availA)' Hub.lua)" = 1 \
    && sed -i '/^local function regroup_avail_blocks(availStyle, availA)$/a\   if availStyle == "categories" then availA = require("ScidesktopAvail")(availA) end' Hub.lua \
    && test "$(grep -Fc 'default = "<system>",' myGlobals.lua)" = 1 \
    && sed -i 's/default = "<system>",/default = "categories:system",/' myGlobals.lua

# Integration files from rootfs/ (hooks, symlinks, config) at their image paths,
# without group or other write permission whatever the checkout's umask.
FROM ${UBUNTU_IMAGE} AS rootfs
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs && install -d -m 0755 /rootfs/var/cache/lmod

# Lmod and its shell setup: login shells via /etc/profile.d, other interactive
# bash shells via /etc/bash.bashrc.d, csh and tcsh via /etc/csh/cshrc.d.
FROM scratch AS component
COPY --from=rootfs /rootfs/ /
COPY --from=build /opt/apps /opt/apps
COPY --from=build /out/manifest/ /opt/scidesktop/manifest.d/
COPY --from=build /out/hooks/ /usr/local/bin/before-notebook.d/

# With tcsh, whose /etc/csh.cshrc sources /etc/csh/cshrc.d.
FROM os AS test
COPY --from=tcsh / /
COPY --from=component / /
RUN --mount=type=bind,source=test-avail.sh,target=/test-avail.sh bash /test-avail.sh
RUN bash -lc 'module --version 2>&1 | grep -q "Modules based on Lua"' \
    && bash -ic 'type -t module' 2>/dev/null | grep -qx function \
    && bash -c 'source /opt/apps/lmod/lmod/init/bash && module avail 2>&1 | tail -1' \
    # The start-up hook gives the Jupyter server Lmod's environment (jupyterlmod).
    && env -u LMOD_CMD -u BASH_ENV bash -ec '. /usr/local/bin/before-notebook.d/15-lmod.sh; test -x "${LMOD_CMD}"; [ -n "${MODULEPATH}" ]; [ -z "${BASH_ENV:-}" ]; ! declare -F module' \
    && cat /usr/local/bin/before-notebook.d/15-lmod.sh \
    && test -x /opt/scidesktop/warm-lmod-cache \
    # Without a managed CVMFS module view, LMOD_SHORT_TIME stays unset.
    && bash -lc '[ -z "${LMOD_SHORT_TIME:-}" ]'
# warm-lmod-cache builds a private CVMFS-only spider cache in an isolated
# staging directory, repairs expired (>24 h) and externally overwritten caches,
# keeps newly installed local modules live in both `avail` and `spider`,
# guards NB_USER=root and read-only homes, and scopes LMOD_SHORT_TIME=86400 to
# sessions with an active /cvmfs-modules/ view (both Bash and tcsh).
RUN work="$(mktemp -d)" \
    && mkdir -p "${work}/cvmfs-modules/x86_64/cat/toolA" "${work}/local/toolB" \
        "${work}/home-on" "${work}/home-off" "${work}/home-ro" \
    && printf 'whatis("A")\n' > "${work}/cvmfs-modules/x86_64/cat/toolA/1.0.lua" \
    && printf 'whatis("B")\n' > "${work}/local/toolB/1.0.lua" \
    && chown -R "${NB_UID}:${NB_GID}" "${work}" \
    && chmod 0555 "${work}/home-ro" \
    # NB_USER=root exits cleanly without looping, and read-only HOME exits 0.
    && NB_USER=root /opt/scidesktop/warm-lmod-cache "${work}/cvmfs-modules/x86_64/cat" \
    && setpriv --reuid "${NB_UID}" --regid "${NB_GID}" --init-groups -- \
        env HOME="${work}/home-ro" /opt/scidesktop/warm-lmod-cache "${work}/cvmfs-modules/x86_64/cat" \
    && setpriv --reuid "${NB_UID}" --regid "${NB_GID}" --init-groups -- \
        env HOME="${work}/home-off" SCIDESKTOP_LMOD_CACHE_WARMUP=no \
        /opt/scidesktop/warm-lmod-cache "${work}/cvmfs-modules/x86_64/cat" \
    && [ ! -e "${work}/home-off/.cache/lmod" ] \
    && setpriv --reuid "${NB_UID}" --regid "${NB_GID}" --init-groups -- \
        env HOME="${work}/home-on" \
        /opt/scidesktop/warm-lmod-cache "${work}/cvmfs-modules/x86_64/cat" \
    && state_dir="${work}/home-on/.cache/lmod/.scidesktop-warmup" \
    && test -f "${state_dir}/.warm.stamp" \
    && [ "$(stat -c '%a' "${state_dir}")" = 700 ] \
    && lua_cache="$(find "${work}/home-on/.cache/lmod" -maxdepth 1 -type f -name 'spiderT.*.lua' | head -n 1)" \
    && test -f "${lua_cache}" \
    && mkdir -p "${work}/cvmfs-modules/x86_64/cat/toolA2" "${work}/local/toolC" \
    && printf 'whatis("A2")\n' > "${work}/cvmfs-modules/x86_64/cat/toolA2/1.0.lua" \
    && printf 'whatis("C")\n' > "${work}/local/toolC/1.0.lua" \
    && chown -R "${NB_UID}:${NB_GID}" "${work}/cvmfs-modules/x86_64/cat/toolA2" "${work}/local/toolC" \
    # With LMOD_SHORT_TIME=86400, toolA2 stays hidden behind the CVMFS cache
    # (proving cache hit), while newly added local toolC is visible live in both
    # avail and spider (proving local modules are never poisoned by the cache).
    && avail_out="$(setpriv --reuid "${NB_UID}" --regid "${NB_GID}" --init-groups -- \
        env HOME="${work}/home-on" MODULEPATH="${work}/local:${work}/cvmfs-modules/x86_64/cat" LMOD_SHORT_TIME=86400 \
        bash -c '. /opt/apps/lmod/lmod/init/bash && module avail' 2>&1)" \
    && grep -q 'toolA/1\.0' <<<"${avail_out}" \
    && ! grep -q 'toolA2/1\.0' <<<"${avail_out}" \
    && grep -q 'toolC/1\.0' <<<"${avail_out}" \
    && spider_out="$(setpriv --reuid "${NB_UID}" --regid "${NB_GID}" --init-groups -- \
        env HOME="${work}/home-on" MODULEPATH="${work}/local:${work}/cvmfs-modules/x86_64/cat" LMOD_SHORT_TIME=86400 \
        bash -c '. /opt/apps/lmod/lmod/init/bash && module spider' 2>&1)" \
    && grep -q 'toolC/1\.0' <<<"${spider_out}" \
    # Re-running warm-lmod-cache detects the changed CVMFS dir and rebuilds.
    && setpriv --reuid "${NB_UID}" --regid "${NB_GID}" --init-groups -- \
        env HOME="${work}/home-on" \
        /opt/scidesktop/warm-lmod-cache "${work}/cvmfs-modules/x86_64/cat" \
    && avail_after="$(setpriv --reuid "${NB_UID}" --regid "${NB_GID}" --init-groups -- \
        env HOME="${work}/home-on" MODULEPATH="${work}/local:${work}/cvmfs-modules/x86_64/cat" LMOD_SHORT_TIME=86400 \
        bash -c '. /opt/apps/lmod/lmod/init/bash && module avail' 2>&1)" \
    && grep -q 'toolA2/1\.0' <<<"${avail_after}" \
    # Expired (>24 h) cache is detected and rebuilt even when the view is unchanged.
    && touch -d '25 hours ago' "${lua_cache}" \
    && old_mtime="$(stat -c '%Y' "${lua_cache}")" \
    && setpriv --reuid "${NB_UID}" --regid "${NB_GID}" --init-groups -- \
        env HOME="${work}/home-on" \
        /opt/scidesktop/warm-lmod-cache "${work}/cvmfs-modules/x86_64/cat" \
    && [ "$(stat -c '%Y' "${lua_cache}")" -gt "${old_mtime}" ] \
    # External overwrite of spiderT.*.lua is detected via metadata in .warm.stamp and repaired.
    && printf -- '-- externally overwritten\n' >> "${lua_cache}" \
    && setpriv --reuid "${NB_UID}" --regid "${NB_GID}" --init-groups -- \
        env HOME="${work}/home-on" \
        /opt/scidesktop/warm-lmod-cache "${work}/cvmfs-modules/x86_64/cat" \
    && ! grep -q 'externally overwritten' "${lua_cache}" \
    # LMOD_SHORT_TIME scoping: set in Bash and tcsh when /cvmfs-modules/ is on
    # MODULEPATH, and unset when SCIDESKTOP_LMOD_CACHE_WARMUP=no.
    && mkdir -p /etc/scidesktop/modulepath.d \
    && printf '#!/bin/sh\necho %s/cvmfs-modules/x86_64/cat\n' "${work}" > /etc/scidesktop/modulepath.d/98-cvmfs-test \
    && chmod 0755 /etc/scidesktop/modulepath.d/98-cvmfs-test \
    && bash -lc 'test "${LMOD_SHORT_TIME:-}" = 86400' \
    && SCIDESKTOP_LMOD_CACHE_WARMUP=no bash -lc '[ -z "${LMOD_SHORT_TIME:-}" ]' \
    && [ "$(echo 'echo ${?LMOD_SHORT_TIME}:${LMOD_SHORT_TIME}' | env -i HOME=/tmp PATH=/usr/bin:/bin bash -c 'exec -a -tcsh tcsh' 2>/dev/null | grep -E '^1:86400$')" = "1:86400" ] \
    && rm -f /etc/scidesktop/modulepath.d/98-cvmfs-test \
    && chmod 0755 "${work}/home-ro" \
    && rm -rf "${work}"
# A catalog folder that another process fills during the build is in the cache.
# The provider stands in for that process: it fills "late" once a build has begun.
RUN work="$(mktemp -d)" \
    && mkdir -p "${work}/cvmfs-modules/x86_64/early/toolA" "${work}/cvmfs-modules/x86_64/late" "${work}/home" \
    && printf 'whatis("A")\n' > "${work}/cvmfs-modules/x86_64/early/toolA/1.0.lua" \
    && printf '%s\n' '#!/bin/bash' 'cd "$(dirname "$0")/cvmfs-modules/x86_64" || exit 1' \
        'if compgen -G "../../home/.cache/lmod/.scidesktop-warmup/.stage.*" >/dev/null; then mkdir -p late/toolL; echo "whatis(\"L\")" > late/toolL/1.0.lua; fi' \
        'printf "%s\n" "${PWD}/early" "${PWD}/late"' > "${work}/provider" \
    && chmod 0755 "${work}/provider" \
    && chown -R "${NB_UID}:${NB_GID}" "${work}" \
    && setpriv --reuid "${NB_UID}" --regid "${NB_GID}" --init-groups -- \
        env HOME="${work}/home" SCIDESKTOP_LMOD_CVMFS_PROVIDER="${work}/provider" /opt/scidesktop/warm-lmod-cache \
    && grep -q 'late/toolL/1\.0' "${work}"/home/.cache/lmod/spiderT.*.lua \
    # A second warm-up waits for the one that holds the lock, then does its work.
    && rm "${work}"/home/.cache/lmod/spiderT.* \
    && { flock "${work}/home/.cache/lmod/.scidesktop-warmup/.warm.lock" sh -c "touch '${work}/held'; sleep 3" & } \
    && until [ -e "${work}/held" ]; do sleep 0.1; done \
    && setpriv --reuid "${NB_UID}" --regid "${NB_GID}" --init-groups -- \
        env HOME="${work}/home" SCIDESKTOP_LMOD_CVMFS_PROVIDER="${work}/provider" /opt/scidesktop/warm-lmod-cache \
    && grep -q 'late/toolL/1\.0' "${work}"/home/.cache/lmod/spiderT.*.lua \
    && rm -rf "${work}"
# csh and tcsh: login shells add the components' module folders, every shell
# has the module alias, and its helper runs under /bin/csh.
RUN mkdir -p /tmp/mods/csh-test /etc/scidesktop/modulepath.d \
    && printf '#%%Module\nsetenv CSH_TEST_LOADED 1\n' > /tmp/mods/csh-test/1.0 \
    && printf '#!/bin/sh\necho /tmp/mods\n' > /etc/scidesktop/modulepath.d/99-test \
    && chmod 0755 /etc/scidesktop/modulepath.d/99-test \
    && head -n 1 /opt/apps/lmod/lmod/libexec/protectedVarsHelper.csh | grep -qx '#!/bin/csh -f' \
    && for s in csh tcsh; do \
        # tcsh warns on stdout that it has no terminal.
        echo 'module load csh-test && echo "loaded=${CSH_TEST_LOADED}"' \
            | env -i HOME=/tmp PATH=/usr/bin:/bin bash -c "exec -a -${s} ${s}" | grep -qx loaded=1 \
        && env -i HOME=/tmp PATH=/usr/bin:/bin MODULEPATH=/tmp/mods "${s}" -c 'module load csh-test && echo "loaded=${CSH_TEST_LOADED}"' \
            | grep -qx loaded=1 \
        || exit 1; \
    done \
    && rm -r /tmp/mods /etc/scidesktop/modulepath.d/99-test
