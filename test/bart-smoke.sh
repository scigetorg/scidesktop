#!/bin/bash
# End-to-end check of the bart component inside an assembled image.
# Usage: ./test/bart-smoke.sh [image]
set -euo pipefail

IMAGE="${1:-mrseqdesktop}"
FAILED=0
pass() { echo "  PASS  $*"; }
fail() { echo "  FAIL  $*"; FAILED=$((FAILED + 1)); }

echo "=== bart smoke: ${IMAGE} ==="

if docker run --rm --entrypoint bash "${IMAGE}" -lc '
    set -euo pipefail
    [ "${BART_TOOLBOX_PATH}" = "/opt/bart" ]
    [ "${TOOLBOX_PATH}" = "/opt/bart" ]
    bart version
    tmp="$(mktemp -d)"
    trap "rm -rf \"${tmp}\"" EXIT
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 bart phantom -x 32 "${tmp}/p"
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 bart fft 3 "${tmp}/p" "${tmp}/k"
    test -s "${tmp}/k.hdr" && test -s "${tmp}/k.cfl"
'; then
    pass "bart CLI phantom + FFT and BART_TOOLBOX_PATH/TOOLBOX_PATH"
else
    fail "bart CLI phantom + FFT and BART_TOOLBOX_PATH/TOOLBOX_PATH"
fi

if docker run --rm --entrypoint bash "${IMAGE}" -c 'test -r /opt/bart/python/bart.py && test -r /opt/bart/python/cfl.py && test -r /opt/bart/python/wslsupport.py && test -r /opt/scidesktop/manifest.d/bart.json'; then
    pass "bart Python helpers and manifest present"
else
    fail "bart Python helpers and manifest present"
fi

echo
if [ "${FAILED}" -eq 0 ]; then
    echo "bart smoke: all checks passed"
else
    echo "bart smoke: ${FAILED} check(s) failed"
fi
exit "${FAILED}"
