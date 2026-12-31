# syntax=docker/dockerfile:1
# All sciget domain catalogs (neuroimaging, microscopy, datascience,
# dermatology, preclinical, molecular-imaging, genomics, omop, ecology and
# engineering) for the scidesktop base image (/etc/sciget/catalogs.json), plus
# the CVMFS module folders (/etc/scidesktop/modulepath.d/60-neurodesk-cvmfs).
# Domain images that want a single domain override /etc/sciget/catalogs.json by
# copying sciget-<domain>.

ARG UBUNTU_IMAGE

FROM ${UBUNTU_IMAGE} AS rootfs
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs \
    && install -d -m 0755 /rootfs/opt/scidesktop/manifest.d \
    && printf '{"catalogs": ["neuroimaging", "microscopy", "datascience", "dermatology", "preclinical", "molecular-imaging", "genomics", "omop", "ecology", "engineering"], "catalogs_sha256": "%s"}\n' \
        "$(sha256sum /rootfs/etc/sciget/catalogs.json | cut -d ' ' -f 1)" \
        > /rootfs/opt/scidesktop/manifest.d/sciget-all.json

FROM scratch AS component
COPY --from=rootfs /rootfs/ /

FROM os AS test
ARG TARGETARCH
COPY --from=sciget / /
COPY --from=component / /
USER ${NB_UID}
RUN [ "$(sciget catalog list | cut -f 1-3)" = "$(printf 'neuroimaging\t1\tsystem\nmicroscopy\t2\tsystem\ndatascience\t3\tsystem\ndermatology\t4\tsystem\npreclinical\t5\tsystem\nmolecular-imaging\t6\tsystem\ngenomics\t7\tsystem\nomop\t8\tsystem\necology\t9\tsystem\nengineering\t10\tsystem')" ] \
    && [ "$(stat -c '%a %u' /etc/sciget /etc/sciget/catalogs.json)" = "$(printf '755 0\n644 0')" ] \
    && paths="$(/etc/scidesktop/modulepath.d/50-sciget)" \
    && grep -q '/neuroimaging$' <<<"${paths}" \
    && grep -q '/microscopy$' <<<"${paths}" \
    && grep -q '/datascience$' <<<"${paths}" \
    && grep -q '/dermatology$' <<<"${paths}" \
    && grep -q '/preclinical$' <<<"${paths}" \
    && grep -q '/molecular-imaging$' <<<"${paths}" \
    && grep -q '/genomics$' <<<"${paths}" \
    && grep -q '/omop$' <<<"${paths}" \
    && grep -q '/ecology$' <<<"${paths}" \
    && grep -q '/engineering$' <<<"${paths}" \
    && test -x /etc/scidesktop/modulepath.d/60-neurodesk-cvmfs \
    && test -x /opt/scidesktop/cvmfs-domain-modules \
    && [ -z "$(SCIDESKTOP_CVMFS_MODE=disabled /etc/scidesktop/modulepath.d/60-neurodesk-cvmfs)" ] \
    && /etc/scidesktop/modulepath.d/60-neurodesk-cvmfs \
    # Every active catalog (including neuroimaging in neurodesktop) exposes only
    # catalog-listed CVMFS modules, never neurodesk-modules/*, and respects
    # use:false, exact source hash, explicit architecture, key-derived image,
    # custom cache_dir, and stale-cache cleanup.
    && work="$(mktemp -d)" \
    && url="https://example.invalid/domains.json" \
    && cat_hash="$(printf '%s\n%s' "${url}" "microscopy" | sha256sum | cut -c1-12)" \
    && neuro_hash="$(printf '%s\n%s' "${url}" "neuroimaging" | sha256sum | cut -c1-12)" \
    && mkdir -p "${work}/cvmfs/neurodesk-modules/functional_imaging/afni" \
        "${work}/cvmfs/neurodesk-modules/microscopy/cellpose" \
        "${work}/cvmfs/containers/modules/afni" \
        "${work}/cvmfs/containers/modules/cellpose" \
        "${work}/cvmfs/containers/modules/armtool" \
        "${work}/cvmfs/containers/modules/x86tool" \
        "${work}/cvmfs/containers/modules/keytool" \
        "${work}/cvmfs/containers/modules/inteltool" \
        "${work}/cvmfs/containers/modules/keyedtool" \
        "${work}/cvmfs/containers/modules/namedtool" \
        "${work}/cache/sciget/catalogs/microscopy-${cat_hash}" \
        "${work}/cache/sciget/catalogs/neuroimaging-${neuro_hash}" \
        "${work}/cache/sciget/catalogs/microscopy-other-deadbeef1234" \
    && printf 'whatis("afni")\n' > "${work}/cvmfs/neurodesk-modules/functional_imaging/afni/26.0.lua" \
    && printf 'whatis("cellpose")\n' > "${work}/cvmfs/neurodesk-modules/microscopy/cellpose/4.2.1.1.lua" \
    && printf 'whatis("afni")\n' > "${work}/cvmfs/containers/modules/afni/26.0.lua" \
    && printf 'whatis("cellpose")\n' > "${work}/cvmfs/containers/modules/cellpose/4.2.1.1.lua" \
    && printf 'whatis("armtool")\n' > "${work}/cvmfs/containers/modules/armtool/1.0.lua" \
    && printf 'whatis("x86tool")\n' > "${work}/cvmfs/containers/modules/x86tool/1.0.lua" \
    && printf 'whatis("inteltool")\n' > "${work}/cvmfs/containers/modules/inteltool/1.0.lua" \
    && printf 'whatis("keyedtool")\n' > "${work}/cvmfs/containers/modules/keyedtool/1.0.lua" \
    && printf 'whatis("namedtool")\n' > "${work}/cvmfs/containers/modules/namedtool/1.0_x86_64.lua" \
    && printf 'whatis("keytool")\n' > "${work}/cvmfs/containers/modules/keytool/2.0" \
    && printf '[{"name":"microscopy","url":"%s","domain":"microscopy","use":true,"dir":"%s/cvmfs/containers"},{"name":"disabledcat","url":"%s","domain":"disabled","use":false,"dir":"%s/cvmfs/containers"}]\n' "${url}" "${work}" "${url}" "${work}" > "${work}/catalogs.json" \
    && printf '[{"name":"neuroimaging","url":"%s","domain":"neuroimaging","use":true,"dir":"%s/cvmfs/containers"}]\n' "${url}" "${work}" > "${work}/neuro-catalogs.json" \
    && printf '{"cellpose":{"categories":["image segmentation","visualization"],"apps":{"cellpose 4.2.1.1":{"image":"cellpose_4.2.1.1"}}},"armtool":{"apps":{"armtool 1.0":{"image":"armtool_1.0","architecture":"aarch64"},"armtoolGUI 1.0":{"image":"armtool_1.0"}}},"x86tool":{"apps":{"x86tool 1.0":{"image":"x86tool_1.0","architecture":"linux/amd64"}}},"inteltool":{"apps":{"inteltool 1.0":{"image":"inteltool_1.0","architecture":"x86_64"}}},"keyedtool":{"apps":{"keyedtool 1.0 x86_64":{"image":"keyedtool_1.0"}}},"namedtool":{"apps":{"namedtool 1.0_x86_64":{"image":"namedtool_1.0_x86_64"}}},"keytool":{"apps":{"keytool 2.0":{"version":"20260101"}}}}\n' > "${work}/cache/sciget/catalogs/microscopy-${cat_hash}/apps.json" \
    && printf '{"afni":{"apps":{"afni 26.0":{"image":"afni_26.0"}}}}\n' > "${work}/cache/sciget/catalogs/neuroimaging-${neuro_hash}/apps.json" \
    && printf '{"afni":{"apps":{"afni 26.0":{"image":"afni_26.0"}}}}\n' > "${work}/cache/sciget/catalogs/microscopy-other-deadbeef1234/apps.json" \
    && mkdir -p "${work}/custom-cfg" "${work}/custom-cache/catalogs/microscopy-${cat_hash}" \
    && printf '{"cache_dir":"%s/custom-cache"}\n' "${work}" > "${work}/custom-cfg/config.json" \
    && cp "${work}/cache/sciget/catalogs/microscopy-${cat_hash}/apps.json" "${work}/custom-cache/catalogs/microscopy-${cat_hash}/apps.json" \
    && filtered="$(SCIGET_SYSTEM_CATALOGS="${work}/catalogs.json" NEURODESK_CVMFS_ROOT="${work}/cvmfs" XDG_CACHE_HOME="${work}/cache" XDG_CONFIG_HOME="${work}/cfg" /etc/scidesktop/modulepath.d/60-neurodesk-cvmfs)" \
    && [ "$(printf '%s\n' "${filtered}" | wc -l)" -eq 1 ] \
    && [[ "${filtered}" == "${work}/cache/sciget/cvmfs-modules/"*"/microscopy-${cat_hash}" ]] \
    && ! test -e "${filtered}/afni" \
    && test -L "${filtered}/cellpose/4.2.1.1.lua" \
    && grep -Fxq $'cellpose\timage segmentation' "${filtered}/.scidesktop-categories" \
    && grep -Fxq $'keytool\tother' "${filtered}/.scidesktop-categories" \
    && test -L "${filtered}/keytool/2.0" \
    && case "${TARGETARCH}" in \
         arm64) test -L "${filtered}/armtool/1.0.lua" && ! test -e "${filtered}/x86tool" ;; \
         *) test -L "${filtered}/x86tool/1.0.lua" && ! test -e "${filtered}/armtool" ;; \
       esac \
    # On arm64, arch_arm64 decides as in sciget: each name exactly as written
    # (x86tool is linux/amd64), each entry on its own (armtool has one without an
    # architecture), the user's list over the system's, in the same view
    # folder. Another system list has a folder of its own.
    && mkdir -p "${work}/bin" \
    && printf '#!/bin/sh\necho aarch64\n' > "${work}/bin/arch" && chmod 755 "${work}/bin/arch" \
    && arm_tools() { \
         printf '%s\n' "$1" > "${work}/arm-system.json" && printf '%s\n' "${2:-{\}}" > "${work}/arm-user.json" \
         && view="$(PATH="${work}/bin:${PATH}" SCIGET_SYSTEM_CATALOGS="${work}/catalogs.json" SCIGET_SYSTEM_CONFIG="${work}/arm-system.json" SCIGET_CONFIG="${work}/arm-user.json" NEURODESK_CVMFS_ROOT="${work}/cvmfs" XDG_CACHE_HOME="${work}/cache" /etc/scidesktop/modulepath.d/60-neurodesk-cvmfs)" \
         && test -L "${view}/cellpose/4.2.1.1.lua" \
         && for tool in armtool inteltool keyedtool namedtool x86tool; do [ ! -e "${view}/${tool}" ] || printf '%s ' "${tool}"; done; } \
    && both='{"arch_arm64":["aarch64","arm64","x86_64","amd64","x64","x86-64"]}' \
    && arm_tools '{}' > "${work}/got" && [ "$(cat "${work}/got")" = "armtool " ] \
    && native_view="${view}" \
    && arm_tools "${both}" > "${work}/got" && [ "$(cat "${work}/got")" = "armtool inteltool keyedtool namedtool " ] \
    && [ "${view}" != "${native_view}" ] && ! test -e "${native_view}/inteltool" \
    && both_view="${view}" \
    && arm_tools "${both}" '{"arch_arm64":["AArch64"]}' > "${work}/got" && [ "$(cat "${work}/got")" = "armtool " ] \
    && [ "${view}" = "${both_view}" ] \
    && arm_tools '{"arch_arm64":["arm64"]}' > "${work}/got" && [ "$(cat "${work}/got")" = "armtool " ] \
    && arm_tools '{"arch_arm64":["amd64"]}' > "${work}/got" && [ "$(cat "${work}/got")" = "armtool " ] \
    && arm_tools '{"arch_arm64":["aarch64","linux/amd64"]}' > "${work}/got" && [ "$(cat "${work}/got")" = "armtool x86tool " ] \
    && neuro_filtered="$(SCIGET_SYSTEM_CATALOGS="${work}/neuro-catalogs.json" NEURODESK_CVMFS_ROOT="${work}/cvmfs" XDG_CACHE_HOME="${work}/cache" XDG_CONFIG_HOME="${work}/cfg" /etc/scidesktop/modulepath.d/60-neurodesk-cvmfs)" \
    && [ "$(printf '%s\n' "${neuro_filtered}" | wc -l)" -eq 1 ] \
    && [[ "${neuro_filtered}" == "${work}/cache/sciget/cvmfs-modules/"*"/neuroimaging-${neuro_hash}" ]] \
    && test -L "${neuro_filtered}/afni/26.0.lua" \
    && ! test -e "${neuro_filtered}/cellpose" \
    && mkdir -p "${work}/cfg/sciget" \
    && printf '[{"name":"neuroimaging","use":false}]\n' > "${work}/cfg/sciget/catalogs.json" \
    && SCIGET_SYSTEM_CATALOGS="${work}/neuro-catalogs.json" NEURODESK_CVMFS_ROOT="${work}/cvmfs" XDG_CACHE_HOME="${work}/cache" XDG_CONFIG_HOME="${work}/cfg" /opt/scidesktop/cvmfs-domain-modules --ensure \
    && ! test -e "${neuro_filtered}/afni" \
    # Relative SCIGET_CONFIG=config.json resolves ./catalogs.json and honors disabled overrides.
    && rel_out="$(cd "${work}/cfg/sciget" && SCIGET_SYSTEM_CATALOGS="${work}/neuro-catalogs.json" SCIGET_CONFIG="config.json" NEURODESK_CVMFS_ROOT="${work}/cvmfs" XDG_CACHE_HOME="${work}/cache" /etc/scidesktop/modulepath.d/60-neurodesk-cvmfs)" \
    && [ -z "${rel_out}" ] \
    && rm -f "${work}/cfg/sciget/catalogs.json" \
    && custom_filtered="$(SCIGET_SYSTEM_CATALOGS="${work}/catalogs.json" SCIGET_CONFIG="${work}/custom-cfg/config.json" NEURODESK_CVMFS_ROOT="${work}/cvmfs" XDG_CACHE_HOME="${work}/empty-cache" /etc/scidesktop/modulepath.d/60-neurodesk-cvmfs)" \
    && [[ "${custom_filtered}" == "${work}/custom-cache/cvmfs-modules/"*"/microscopy-${cat_hash}" ]] \
    && test -L "${custom_filtered}/cellpose/4.2.1.1.lua" \
    && rm -f "${work}/cache/sciget/catalogs/microscopy-${cat_hash}/apps.json" \
    && SCIGET_SYSTEM_CATALOGS="${work}/catalogs.json" NEURODESK_CVMFS_ROOT="${work}/cvmfs" XDG_CACHE_HOME="${work}/cache" XDG_CONFIG_HOME="${work}/cfg" /opt/scidesktop/cvmfs-domain-modules --sync \
    && ! test -e "${filtered}/cellpose" \
    && ! test -e "${filtered}/.scidesktop-categories" \
    # Empty domain field, zero-byte/corrupt apps.json preservation, valid `{}`
    # pruning, same-size same-mtime replacement (both modules pre-created), and
    # Lmod spider-cache invalidation on view changes.
    && direct_url="https://example.invalid/direct/apps.json" \
    && direct_hash="$(printf '%s\n%s' "${direct_url}" "" | sha256sum | cut -c1-12)" \
    && mkdir -p "${work}/cache/sciget/catalogs/direct-${direct_hash}" "${work}/lmod-cache" "${work}/cvmfs/containers/modules/bfni" \
    && printf 'whatis("bfni")\n' > "${work}/cvmfs/containers/modules/bfni/26.0.lua" \
    && touch "${work}/lmod-cache/spiderT.x86_64_Linux.lua" \
    && printf '[{"name":"direct","url":"%s","domain":"","use":true,"dir":"%s/cvmfs/containers"}]\n' "${direct_url}" "${work}" > "${work}/direct-catalogs.json" \
    && direct_apps="${work}/cache/sciget/catalogs/direct-${direct_hash}/apps.json" \
    && printf '{"afni":{"apps":{"afni 26.0":{"image":"afni_26.0"}}}}\n' > "${direct_apps}" \
    && touch -d '2026-01-01 00:00:00 UTC' "${direct_apps}" \
    && direct_dir="$(SCIGET_SYSTEM_CATALOGS="${work}/direct-catalogs.json" NEURODESK_CVMFS_ROOT="${work}/cvmfs" XDG_CACHE_HOME="${work}/cache" XDG_CONFIG_HOME="${work}/cfg" NEURODESKTOP_LMOD_USER_CACHE_DIR="${work}/lmod-cache" /etc/scidesktop/modulepath.d/60-neurodesk-cvmfs)" \
    && test -L "${direct_dir}/afni/26.0.lua" \
    && test -e "${work}/lmod-cache/invalidated" \
    && rm -f "${work}/lmod-cache/invalidated" \
    && : > "${direct_apps}" \
    && SCIGET_SYSTEM_CATALOGS="${work}/direct-catalogs.json" NEURODESK_CVMFS_ROOT="${work}/cvmfs" XDG_CACHE_HOME="${work}/cache" XDG_CONFIG_HOME="${work}/cfg" NEURODESKTOP_LMOD_USER_CACHE_DIR="${work}/lmod-cache" /opt/scidesktop/cvmfs-domain-modules --sync \
    && test -L "${direct_dir}/afni/26.0.lua" \
    && ! test -e "${work}/lmod-cache/invalidated" \
    && printf '{corrupt json' > "${direct_apps}" \
    && SCIGET_SYSTEM_CATALOGS="${work}/direct-catalogs.json" NEURODESK_CVMFS_ROOT="${work}/cvmfs" XDG_CACHE_HOME="${work}/cache" XDG_CONFIG_HOME="${work}/cfg" NEURODESKTOP_LMOD_USER_CACHE_DIR="${work}/lmod-cache" /opt/scidesktop/cvmfs-domain-modules --sync \
    && test -L "${direct_dir}/afni/26.0.lua" \
    && ! test -e "${work}/lmod-cache/invalidated" \
    && printf '{"bfni":{"apps":{"bfni 26.0":{"image":"bfni_26.0"}}}}\n' > "${direct_apps}" \
    && touch -d '2026-01-01 00:00:00 UTC' "${direct_apps}" \
    && SCIGET_SYSTEM_CATALOGS="${work}/direct-catalogs.json" NEURODESK_CVMFS_ROOT="${work}/cvmfs" XDG_CACHE_HOME="${work}/cache" XDG_CONFIG_HOME="${work}/cfg" NEURODESKTOP_LMOD_USER_CACHE_DIR="${work}/lmod-cache" /opt/scidesktop/cvmfs-domain-modules --ensure \
    && test -L "${direct_dir}/bfni/26.0.lua" \
    && ! test -e "${direct_dir}/afni" \
    && test -e "${work}/lmod-cache/invalidated" \
    && rm -f "${work}/lmod-cache/invalidated" \
    && printf '{}\n' > "${direct_apps}" \
    && SCIGET_SYSTEM_CATALOGS="${work}/direct-catalogs.json" NEURODESK_CVMFS_ROOT="${work}/cvmfs" XDG_CACHE_HOME="${work}/cache" XDG_CONFIG_HOME="${work}/cfg" NEURODESKTOP_LMOD_USER_CACHE_DIR="${work}/lmod-cache" /opt/scidesktop/cvmfs-domain-modules --ensure \
    && ! test -e "${direct_dir}/bfni" \
    && test -e "${work}/lmod-cache/invalidated" \
    && rm -rf "${work}"
