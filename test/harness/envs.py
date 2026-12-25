"""Kernel and jupyter-server-proxy helpers shared by environment component tests.

EESSI-backed domain environments (components/<domain>-env/tests/) run in
eessi_session (conftest.py) so their EESSI desktop launchers register at start;
standalone kernel components (such as julia and mrseq-env) pass their own
dedicated session to run_kernels() and servers_info().
"""
import json

from harness.probes import http
from harness.session import TOKEN

# Run in the container by the Jupyter environment's Python:
#   python - <token> <ws_timeout> <base_url> <kernel> <code> [<kernel> <code> ...]
# Asserts the kernelspecs list <kernel> and python3 runs from /opt/conda, then
# executes each code in a fresh kernel and prints one JSON line of what each
# printed. For Python kernels, a `work` folder made by the code is removed
# before the kernel is.
KERNEL_RUNNER = r"""
import json
import sys
import urllib.request
import uuid
import websocket

token = sys.argv[1]
ws_timeout = int(sys.argv[2])
base = "http://127.0.0.1:8888" + sys.argv[3].rstrip("/")
headers = {"Authorization": f"token {token}"}

def req(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    if data is not None:
        r.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(r, timeout=60) as resp:
        raw = resp.read()
        return json.loads(raw) if raw else None

def execute(ws, code):
    msg_id = uuid.uuid4().hex
    ws.send(json.dumps({
        "header": {
            "msg_id": msg_id,
            "username": "smoke",
            "session": uuid.uuid4().hex,
            "msg_type": "execute_request",
            "version": "5.3",
        },
        "parent_header": {},
        "metadata": {},
        "content": {
            "code": code,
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
        raw = ws.recv()
        if isinstance(raw, bytes):
            continue  # A widget's arrays; output, errors and status come as text.
        msg = json.loads(raw)
        if msg.get("parent_header", {}).get("msg_id") != msg_id:
            continue
        mtype = msg["msg_type"]
        if mtype == "stream":
            out.append(msg["content"]["text"])
        elif mtype == "error":
            err.append(f'{msg["content"]["ename"]}: {msg["content"]["evalue"]}')
        elif mtype == "status" and msg["content"]["execution_state"] == "idle":
            break
    if err:
        raise AssertionError("; ".join(err))
    return "".join(out).strip()

# git-annex leaves read-only folders, which rmtree cannot empty until they are writable.
CLEANUP = ("import os as _o, shutil as _s\nif 'work' in globals():\n"
           "    for _r, _d, _f in _o.walk(str(work)): _o.chmod(_r, 0o700)\n"
           "    _s.rmtree(str(work), ignore_errors=True)")

specs = req("GET", "/api/kernelspecs")["kernelspecs"]

def run_code(kernel_name, code):
    k = req("POST", "/api/kernels", {"name": kernel_name})
    kid = k["id"]
    try:
        ws = websocket.create_connection(
            f"ws{base[4:]}/api/kernels/{kid}/channels?token={token}",
            timeout=ws_timeout,
        )
        try:
            return execute(ws, code)
        finally:
            if specs[kernel_name]["spec"].get("language") == "python":
                try:
                    execute(ws, CLEANUP)
                except Exception:
                    pass
            ws.close()
    finally:
        req("DELETE", f"/api/kernels/{kid}")

args = sys.argv[4:]
for name in args[0::2]:
    assert name in specs, f"missing {name} kernel: {list(specs)}"
assert specs["python3"]["spec"]["argv"][0].startswith("/opt/conda/"), specs["python3"]["spec"]["argv"]
print(json.dumps([run_code(name, code) for name, code in zip(args[0::2], args[1::2])]))
"""

# The Exec line of each xfce4-terminal EESSI launcher without --disable-server.
TERMINAL_WITHOUT_DISABLE_SERVER = r"""
for f in /etc/scidesktop/eessi-apps.d/*.desktop; do
    [ -f "${f}" ] || continue
    exec_line="$(sed -n "s/^Exec=//p" "${f}" | head -n 1)"
    case "${exec_line}" in
        *xfce4-terminal*)
            case "${exec_line}" in
                *--disable-server*) ;;
                *) echo "${f}: ${exec_line}" ;;
            esac
            ;;
    esac
done
"""


def run_kernels(s, *pairs, ws_timeout=120):
    """Runs each (kernel, code) in a fresh kernel of the session, as the
    container's user; returns what each printed. Fails with the kernel's error
    or the runner's assertion (kernel not registered, python3 not /opt/conda)."""
    argv = [str(ws_timeout), s.base_url, *(arg for pair in pairs for arg in pair)]
    run = s.exec("/opt/conda/bin/python", "-c", KERNEL_RUNNER, TOKEN, *argv, user=None, timeout=900)
    assert run.returncode == 0, f"kernel check failed (exit {run.returncode}):\n{(run.stdout + run.stderr)[-4000:]}"
    return json.loads(run.stdout.strip().splitlines()[-1])


def servers_info(s):
    """jupyter-server-proxy's list of registered servers, as text."""
    run = s.exec("curl", "-fsS", "-H", f"Authorization: token {TOKEN}",
                 "http://127.0.0.1:8888/server-proxy/servers-info", user=None)
    return run.stdout if run.returncode == 0 else ""


def eessi_applications(s):
    """Names with a launchable EESSI build in the shared application browser."""
    code, body = http(s, "/scidesktop/applications")
    assert code == "200", body[:400]
    return {app["name"] for app in json.loads(body)["apps"] for variant in app["variants"]
            if variant["origin"].startswith("EESSI") and variant["actions"]}


def terminal_launchers_without_disable_server(s):
    run = s.exec("bash", "-c", TERMINAL_WITHOUT_DISABLE_SERVER, user=None)
    return (run.stdout + run.stderr).strip()
