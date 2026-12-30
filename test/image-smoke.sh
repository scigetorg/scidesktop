#!/bin/bash
# Every end-to-end check of one image in images/.
#
#   ./test/image-smoke.sh <image> [ref]
#
# <image> is a folder in images/; [ref] is the built image to check
# (default: <image>, as `docker buildx bake` tags it).
#
#   1. The image holds the components its bake target names and nothing of
#      any other component (test/contract.py image).
#   2. Base-integrity checks, the pytest tests in test/core/:
#      - test_common.py, test_notebook_sciget.py (whose catalog differs per
#        image) and test_hpc.py (foreign-UID startup & loopback-only check) on
#        every image.
#      - test_smoke.py on the base image and any domain image whose added
#        components touch startup hooks, shell profiles, home defaults,
#        modulepath, CVMFS, or desktop menus (test/contract.py surfaces -> full).
#      - test_security_profiles.py on scidesktop (or when SMOKE_SECURITY_PROFILES=1)
#        to verify deploy/seccomp-apptainer.json and deploy/apparmor-scidesktop.
#      - test_flavour.py on domain images whose added components only add
#        kernels, catalogs, Jupyter config parts, or VS Code extensions
#        (test/contract.py surfaces -> flavour). Set SMOKE_FULL_BASE=1 to force
#        test_smoke.py on every image.
#   3. The checks of each component the image adds to the image it is FROM
#      (test/contract.py added): the pytest tests in
#      components/<component>/tests/. A component is tested once, in the
#      first image that holds it; the images built FROM that one hold the
#      same layer. SMOKE_ALL_COMPONENTS=1 tests every component the image
#      holds instead.
#      The pytest tests of steps 2 and 3 run in one python3 -m pytest
#      (install test/requirements.txt first), over SMOKE_WORKERS pytest-xdist
#      workers, each test file in one worker: the tests in one worker share
#      its session. SMOKE_WORKERS is 4 by default, and 0 (no workers, one
#      session) when ai-ready runs beside, which takes the CPUs.
#      When ai-ready is in the list, its tests run in a second python3 -m
#      pytest beside the first by default (set SMOKE_PARALLEL_AI_READY=0 to
#      run them in the first), over two workers, one per test.
#   4. The image's own checks, images/<image>/smoke.sh, when it has them.
#
# SMOKE_PART splits these between runners: all (the default) runs every
# check; ai-ready runs only the ai-ready tests, and fails if the image does
# not add ai-ready; common runs every other check.
#
# A domain image lists nothing here: copying a component brings its checks.

set -uo pipefail

image="${1:?usage: image-smoke.sh <image> [ref]}"
ref="${2:-${image}}"
here="$(dirname "$0")"
failed=0
part="${SMOKE_PART:-all}"
case "${part}" in
    all|common|ai-ready) ;;
    *) echo "  FAIL  SMOKE_PART=${part}: expected all, common or ai-ready"; exit 1 ;;
esac
# The two ai-ready tests run in about 6 min, in containers of their own at
# --cpus=2 --memory=4g, so two workers take four CPUs.
ai_ready=(python3 -m pytest "${here}/../components" --ref "${ref}" --component ai-ready -n 2 --dist load --durations=20)

# Each check runs as a job of this script and is waited for, so a signal to
# the script stops it at once: INT and TERM end the script (130, 143), and the
# exit trap sends SIGTERM to the jobs still running and waits for them, which
# lets pytest remove its containers.
running=""
run() {
    echo "--- $*"
    "$@" &
    running=$!
    wait "${running}" || failed=1
    running=""
}

ai_ready_pid=""
ai_ready_log=""
cleanup() {
    trap '' INT TERM
    for pid in ${running} ${ai_ready_pid}; do
        # Its pytest-xdist workers first: each removes its own containers.
        pkill -TERM -P "${pid}" 2>/dev/null
        kill -TERM "${pid}" 2>/dev/null
    done
    for pid in ${running} ${ai_ready_pid}; do
        wait "${pid}" 2>/dev/null
    done
    if [ -n "${ai_ready_log}" ]; then
        echo "--- ${ai_ready[*]} (stopped)"
        cat "${ai_ready_log}"
        rm -f "${ai_ready_log}"
    fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

if [ "${part}" != ai-ready ]; then
    run python3 "${here}/contract.py" image "${image}" "${ref}"
fi
surface="$(python3 "${here}/contract.py" surfaces "${image}")" \
    || { echo "  FAIL  cannot determine test surface of ${image}"; exit 1; }
if [ "${SMOKE_ALL_COMPONENTS:-0}" = 1 ]; then
    components="$(docker run --rm --entrypoint ls "${ref}" /opt/scidesktop/manifest.d | sed 's/\.json$//')" \
        || { echo "  FAIL  cannot list the components of ${ref}"; exit 1; }
else
    components="$(python3 "${here}/contract.py" added "${image}")" \
        || { echo "  FAIL  cannot list the components ${image} adds"; exit 1; }
fi

if [ "${part}" = ai-ready ]; then
    if grep -qx 'ai-ready' <<<"${components}"; then
        run "${ai_ready[@]}"
    else
        echo "  FAIL  SMOKE_PART=ai-ready: ${image} does not add ai-ready"
        failed=1
    fi
    echo
    if [ "${failed}" -eq 0 ]; then
        echo "image smoke (ai-ready): ${ref} passed"
    else
        echo "image smoke (ai-ready): ${ref} FAILED"
    fi
    exit "${failed}"
fi
if [ "${part}" = common ]; then
    components="$(grep -vx 'ai-ready' <<<"${components}")"
fi

# Overlap the ai-ready tests with the rest of this image's checks so they do
# not sit on top of them on the critical path.
if [ "${SMOKE_PARALLEL_AI_READY:-1}" = 1 ] && grep -qx 'ai-ready' <<<"${components}"; then
    ai_ready_log="$(mktemp)"
    "${ai_ready[@]}" >"${ai_ready_log}" 2>&1 &
    ai_ready_pid=$!
fi

pytest_paths=("${here}/core/test_common.py")
if [ "${SMOKE_FULL_BASE:-0}" = 1 ] || [ "${surface}" = full ]; then
    pytest_paths+=("${here}/core/test_smoke.py")
else
    pytest_paths+=("${here}/core/test_flavour.py")
fi
if [ "${image}" = scidesktop ] || [ "${SMOKE_SECURITY_PROFILES:-0}" = 1 ]; then
    pytest_paths+=("${here}/core/test_security_profiles.py")
fi
pytest_paths+=("${here}/core/test_notebook_sciget.py" "${here}/core/test_hpc.py")

pytest_args=()
for component in ${components}; do
    if [ "${component}" = "ai-ready" ] && [ -n "${ai_ready_pid}" ]; then
        continue
    fi
    if [ -d "${here}/../components/${component}/tests" ]; then
        pytest_args+=(--component "${component}")
    fi
done
if [ "${#pytest_args[@]}" -gt 0 ]; then
    pytest_paths+=("${here}/../components")
fi
workers="${SMOKE_WORKERS:-4}"
if [ -z "${SMOKE_WORKERS:-}" ] && [ -n "${ai_ready_pid}" ]; then
    workers=0
fi
run python3 -m pytest "${pytest_paths[@]}" --ref "${ref}" "${pytest_args[@]}" \
    -n "${workers}" --dist loadfile --durations=20
if [ -x "${here}/../images/${image}/smoke.sh" ]; then
    run "${here}/../images/${image}/smoke.sh" "${ref}"
fi
if [ -n "${ai_ready_pid}" ]; then
    echo "--- ${ai_ready[*]}"
    ai_rc=0
    wait "${ai_ready_pid}" || ai_rc=$?
    ai_ready_pid=""
    cat "${ai_ready_log}"
    rm -f "${ai_ready_log}"
    ai_ready_log=""
    if [ "${ai_rc}" -ne 0 ]; then
        failed=1
    fi
fi

echo
if [ "${failed}" -eq 0 ]; then
    echo "image smoke: ${ref} passed"
else
    echo "image smoke: ${ref} FAILED"
fi
exit "${failed}"
