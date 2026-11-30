#!/bin/bash
# End-to-end check of the julia component inside an assembled image:
#   - Julia CLI + Pkg.activate("/opt/julia/env") + KomaMRI simulation
#   - JupyterLab julia-1.10 kernel execution via WebSocket
#   - KomaUI server-proxy launcher registration (without listening on 9384 at boot)
# Usage: ./test/julia-smoke.sh [image]
set -euo pipefail

IMAGE="${1:-mrseqdesktop}"
TOKEN="julia-smoke-token"
NAME="scidesktop-julia-smoke-$$"
FAILED=0
pass() { echo "  PASS  $*"; }
fail() { echo "  FAIL  $*"; FAILED=$((FAILED + 1)); }

cleanup() {
    docker rm -f "${NAME}" >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "=== julia smoke: ${IMAGE} ==="
docker run -d --name "${NAME}" --shm-size=1g \
    -e "JUPYTER_TOKEN=${TOKEN}" \
    -e "SCIDESKTOP_SLURM=no" \
    "${IMAGE}" >/dev/null

ready=0
for _ in $(seq 1 90); do
    if docker exec "${NAME}" curl -fsS -o /dev/null -H "Authorization: token ${TOKEN}" \
        "http://127.0.0.1:8888/api/kernelspecs" 2>/dev/null; then
        ready=1
        break
    fi
    sleep 1
done
if [ "${ready}" -ne 1 ]; then
    docker logs "${NAME}" > "/tmp/${NAME}.log" 2>&1 || true
    fail "Jupyter server became ready (log at /tmp/${NAME}.log)"
    exit 1
fi
pass "Jupyter server ready"

if docker exec "${NAME}" /opt/conda/bin/python - <<'PY'; then
import json, urllib.request, uuid
import websocket

BASE = "http://127.0.0.1:8888"
TOKEN = "julia-smoke-token"
HDR = {"Authorization": f"token {TOKEN}", "Content-Type": "application/json"}

def req(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, headers=HDR, method=method)
    with urllib.request.urlopen(r, timeout=60) as resp:
        raw = resp.read()
        return json.loads(raw) if raw else None

specs = req("GET", "/api/kernelspecs")["kernelspecs"]
assert "julia-1.10" in specs, sorted(specs)

k = req("POST", "/api/kernels", {"name": "julia-1.10"})
kid = k["id"]
try:
    ws = websocket.create_connection(
        f"ws://127.0.0.1:8888/api/kernels/{kid}/channels?token={TOKEN}",
        timeout=300,
    )
    msg_id = str(uuid.uuid4())
    ws.send(json.dumps({
        "header": {
            "msg_id": msg_id,
            "username": "smoke",
            "session": str(uuid.uuid4()),
            "msg_type": "execute_request",
            "version": "5.3",
        },
        "parent_header": {},
        "metadata": {},
        "content": {
            "code": """
import Pkg
Pkg.activate("/opt/julia/env")
Pkg.instantiate()
using Downloads, p7zip_jll, KomaMRI, KomaMRICore, KomaMRIFiles, KomaMRIFiles.MAT
sys = Scanner()
seq = PulseDesigner.EPI_example()
obj = brain_phantom2D()[1:50:end]
raw = simulate(obj, seq, sys)
@assert length(raw.profiles) > 0
println("JULIA_KOMAMRI_OK ", VERSION, " ", pkgversion(KomaMRI), " ", length(raw.profiles))
""",
            "silent": False,
            "store_history": False,
            "user_expressions": {},
            "allow_stdin": False,
        },
        "buffers": [],
        "channel": "shell",
    }))
    out, err = [], []
    while True:
        msg = json.loads(ws.recv())
        if msg.get("parent_header", {}).get("msg_id") != msg_id:
            continue
        mtype = msg["msg_type"]
        if mtype == "stream":
            out.append(msg["content"]["text"])
        elif mtype == "error":
            err.append(f'{msg["content"]["ename"]}: {msg["content"]["evalue"]}')
        elif mtype == "status" and msg["content"]["execution_state"] == "idle":
            break
    ws.close()
    assert not err, "; ".join(err)
    joined = "".join(out)
    assert "JULIA_KOMAMRI_OK" in joined, joined
    print(joined.strip())
finally:
    req("DELETE", f"/api/kernels/{kid}")
PY
    pass "julia-1.10 kernel runs Pkg.activate('/opt/julia/env') and KomaMRI Bloch simulation"
else
    fail "julia-1.10 kernel runs Pkg.activate('/opt/julia/env') and KomaMRI Bloch simulation"
fi

servers="$(docker exec "${NAME}" curl -fsS -H "Authorization: token ${TOKEN}" \
    "http://127.0.0.1:8888/server-proxy/servers-info" 2>/dev/null || true)"
if grep -q '"komaui"' <<<"${servers}"; then
    pass "JupyterLab launcher registers KomaUI proxy on port 9384"
else
    fail "JupyterLab launcher registers KomaUI proxy on port 9384"
fi

echo
if [ "${FAILED}" -eq 0 ]; then
    echo "julia smoke: all checks passed"
else
    docker logs "${NAME}" > "/tmp/${NAME}.log" 2>&1 || true
    echo "julia smoke: ${FAILED} check(s) failed; container log at /tmp/${NAME}.log"
fi
exit "${FAILED}"
