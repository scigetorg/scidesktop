#!/bin/bash
# Component test for jupyterlab-clowder: verifies federated labextension
# registration, starts a real Jupyter server under a nested base_url using the
# actual /usr/local/etc/jupyter/jupyter_server_config.py loader, and exercises
# auth, Origin/XSRF protections, SSRF/path-confinement rejection, and mock
# Clowder v1/v2 browse, pull, push, and job cancellation flows.
set -euo pipefail
python=/opt/conda/bin/python
work="$(mktemp -d)"
server=""
trap '[ -z "${server}" ] || { kill "${server}" 2>/dev/null; wait "${server}" 2>/dev/null; } || true; rm -rf "${work}" || true' EXIT

export HOME="${work}/home"
mkdir -p "${HOME}"

# JupyterLab discovers the federated extension under /usr/local/share/jupyter/labextensions.
"${python}" -m jupyter labextension list >"${work}/labextensions" 2>&1
grep -A 40 '^/usr/local/share/jupyter/labextensions' "${work}/labextensions" \
    | grep -q 'jupyterlab-clowder.*enabled.*OK' \
    || { cat "${work}/labextensions"; exit 1; }

base=/user/clowder-test/
port="$("${python}" -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')"
"${python}" -m jupyter lab --no-browser --ip=127.0.0.1 --port="${port}" --ServerApp.port_retries=0 \
    --MCPExtensionApp.mcp_port=0 \
    --ServerApp.base_url="${base}" --IdentityProvider.token=clowder-test --ServerApp.root_dir="${HOME}" \
    >"${work}/jupyter.log" 2>&1 &
server=$!
ready=0
deadline=$((SECONDS + 180))
while [ "${SECONDS}" -lt "${deadline}" ]; do
    if ! kill -0 "${server}" 2>/dev/null; then
        echo "jupyter lab exited before becoming ready" >&2
        break
    fi
    if curl -fsS --max-time 5 -o /dev/null "http://127.0.0.1:${port}${base}api/status?token=clowder-test" 2>/dev/null; then
        ready=1
        break
    fi
    sleep 1
done
if [ "${ready}" -ne 1 ]; then
    echo "jupyter lab did not become ready within 180s" >&2
    { grep -v "Skipped non-installed" "${work}/jupyter.log" || true; } | tail -n 100 >&2
    exit 1
fi

PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/opt/jupyterlab-clowder/lib "${python}" /tmp/test_handlers.py

PYTHONDONTWRITEBYTECODE=1 "${python}" /tmp/jupyterlab-clowder-check.py \
    "http://127.0.0.1:${port}${base}" clowder-test "${HOME}" \
    || { grep -v "Skipped non-installed" "${work}/jupyter.log" | tail -n 100; exit 1; }

# Nothing root-owned is writable by group or others, and the user can read it all.
if find /opt/jupyterlab-clowder /usr/local/share/jupyter/labextensions/jupyterlab-clowder \
        /etc/scidesktop/jupyter_server_config.d/jupyterlab-clowder.py \
        ! -type l \( -perm /022 -o ! -readable \) -print | grep .; then
    echo "bad permissions on the files above" >&2
    exit 1
fi
if find /opt/jupyterlab-clowder \( -name __pycache__ -o -name '*.pyc' -o -name '*.pyo' \) | grep -q .; then
    echo "unexpected Python bytecode under /opt/jupyterlab-clowder" >&2
    exit 1
fi
echo "jupyterlab-clowder: labextension and API work"
