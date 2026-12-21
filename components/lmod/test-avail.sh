#!/bin/bash
# Exercise the installed Lmod's formatting and resolution with no live mounts.
set -eo pipefail
work="$(mktemp -d)"
trap 'rm -rf "${work}"' EXIT
export HOME="${work}" LMOD_COLORIZE=no LMOD_PAGER=none
local_dir="${work}/sciget/modules/catalog"
view="${work}/cvmfs-modules/arch/catalog"
aliases="${work}/scidesktop-eessi-modules.abc123"
export EESSI_MODULE_ROOT="${work}/stacks"
mkdir -p "${local_dir}/viewer" "${view}/viewer" "${view}/ants_arm64" \
    "${aliases}/viewer-EESSI" "${EESSI_MODULE_ROOT}/EESSI" "${work}/native/viewer"
printf 'setenv("VIEWER", "local")\n' > "${local_dir}/viewer/1.lua"
printf 'setenv("VIEWER", "container")\n' > "${view}/viewer/1.lua"
printf 'whatis("registration")\n' > "${view}/ants_arm64/2.lua"
printf 'viewer\tvisualization\nants_arm64\timage registration\n' > "${view}/.scidesktop-categories"
printf 'viewer-EESSI\tvisualization\n' > "${aliases}/.scidesktop-categories"
printf 'depends_on("EESSI/2025.06")\ndepends_on("viewer/2-foss")\n' > "${aliases}/viewer-EESSI/2.lua"
printf 'prepend_path("MODULEPATH", "%s/native")\n' "${work}" > "${EESSI_MODULE_ROOT}/EESSI/2025.06.lua"
printf 'setenv("VIEWER", "native")\n' > "${work}/native/viewer/2-foss.lua"

export MODULEPATH="${local_dir}:${view}:${aliases}:${EESSI_MODULE_ROOT}"
. /opt/apps/lmod/lmod/init/bash
ml viewer
[ "${VIEWER}" = local ]
listing="$(ml av 2>&1)"
grep -q 'Image registration' <<<"${listing}"
grep -q 'ants_arm64/2' <<<"${listing}"
grep -Eq 'viewer/1 +\(L(,D)?\)' <<<"${listing}"
[ "$(grep -o 'viewer/1' <<<"${listing}" | wc -l)" -eq 1 ]
section="$(sed -n '/-- Visualization --/,/^$/p' <<<"${listing}")"
grep -q 'viewer/1' <<<"${section}"
grep -q 'viewer-EESSI/2' <<<"${section}"
[[ "${listing}" != *"EESSI software stacks"* && "${listing}" != *"EESSI/2025.06"* ]]
filtered="$(ml av EESSI 2>&1)"
[[ "${filtered}" == *"viewer-EESSI/2"* && "${filtered}" != *"EESSI/2025.06"* ]]
grep -Fxq "${view}:" <<<"$(ml -t av 2>&1)"
raw="$(module --style system avail 2>&1)"
[[ "${raw}" == *"${view}"* && "${raw}" == *"EESSI/2025.06"* ]]
ml -viewer
ml viewer-EESSI
[ "${VIEWER}" = native ]
ml -viewer-EESSI
[ -z "${VIEWER:-}" ]
! module is-loaded EESSI/2025.06
