#!/usr/bin/env python3
"""Checks an AI Ready session the way its user reaches it: through the
notebook server, under a nested URL. Called by
components/ai-ready/tests/test_ai_ready.py.

    ai-ready-check.py first     <base url> <token>   a session on a new home
    ai-ready-check.py again     <base url> <token>   restarted on the same home
    ai-ready-check.py recovered <base url> <token>   started again after a kill
    ai-ready-check.py shutdown  <base url> <token>   stop the notebook server through its API
    ai-ready-check.py kernel    <base url> <token>

All but `kernel` need only the standard library and run outside the
container. `again` and `recovered` expect what `first` created to still be
there; `recovered` checks only that. `kernel` runs inside the container with
Jupyter's Python, which has the websocket client that talking to a kernel
needs.
"""

import json
import re
import socket
import sys
import time
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

MODE, BASE, TOKEN = sys.argv[1:4]
BASE_PATH = urlsplit(BASE).path
ORIGIN = "{0.scheme}://{0.netloc}".format(urlsplit(BASE))

# The smoke test reaches the session under a name that is not loopback, as a
# hub's users do: services treat loopback names more leniently. Names under
# .test stand for this machine.
_getaddrinfo = socket.getaddrinfo
socket.getaddrinfo = lambda host, *args, **kwargs: _getaddrinfo(
    "127.0.0.1" if isinstance(host, str) and host.endswith(".test") else host, *args, **kwargs)
EXPERIMENT = "scidesktop-smoke"
DAG = "pathogenicity_training"


def request(path, data=None, authenticated=True, method=None, bearer=None, origin=None):
    headers = {"Authorization": f"token {TOKEN}"} if authenticated else {}
    if origin:
        headers["Origin"] = origin
    if bearer:
        # Airflow wants its own token in the header, so Jupyter's goes in the URL.
        headers["Authorization"] = f"Bearer {bearer}"
        path += ("&" if "?" in path else "?") + f"token={TOKEN}"
    if data is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(data).encode()
    with urlopen(Request(BASE + path, data=data, headers=headers, method=method), timeout=60) as response:
        return response.read(), response.url


def get_json(path, **kwargs):
    return json.loads(request(path, **kwargs)[0])


def wait_for(path, seconds=300):
    deadline = time.monotonic() + seconds
    while True:
        try:
            return request(path)[0]
        except (HTTPError, OSError) as error:
            if time.monotonic() > deadline:
                raise RuntimeError(f"{path} did not answer within {seconds} seconds: {error}")
            time.sleep(2)


def ok(message):
    print(f"  ok    {message}", flush=True)


def tools():
    _, url = request("")
    assert url.startswith(BASE + "lab"), f"the session opens {url}, not JupyterLab"
    ok("the session opens JupyterLab")

    body, _ = request("ai-ready/")
    html = body.decode()
    assert "AI-Ready Container" in html, "the workshop page is missing the Intersect banner"
    links = set(re.findall(r'data-ai-ready-app href="([^"]+)" target="_blank"', html))
    assert links == {BASE_PATH + path for path in
                     ("lab/tree/ai-ready/notebooks", "airflow/", "mlflow/", "desktop/")}, links
    imgs = set(re.findall(r'<img[^>]+src="([^"]+)"', html))
    assert imgs == {BASE_PATH + "ai-ready/img/" + name for name in
                    ("Nectar-logo.svg", "Intersect-logo.svg", "jupyterlab.svg",
                     "mlflow.svg", "airflow.svg", "desktop.svg")}, imgs
    for src in sorted(imgs):
        asset, _ = request(src.removeprefix(BASE_PATH))
        assert b"<svg" in asset, f"{src} is not an SVG"
    ok("the workshop page renders Intersect's start page with logos and tool links")

    launcher_links = {item["id"]: item for item in get_json("scidesktop-launcher-links/links")["links"]}
    workshop_tile = launcher_links.get("ai-ready-workshop")
    assert workshop_tile and workshop_tile["title"] == "AI Ready Workshop", launcher_links
    assert workshop_tile["category"] == "AI Ready", workshop_tile
    assert workshop_tile["path"] == "ai-ready/", workshop_tile
    assert workshop_tile.get("icon_url") == "ai-ready/img/ai-ready-workshop.svg", workshop_tile
    workshop_icon, _ = request(workshop_tile["icon_url"])
    assert b"<svg" in workshop_icon, "AI Ready Workshop tile icon is not an SVG"
    ok("JupyterLab's launcher has an AI Ready Workshop tile opening /ai-ready/")

    tiles = {server["name"]: server["launcher_entry"]
             for server in get_json("server-proxy/servers-info")["server_processes"]}
    for name, title in (("airflow", "Airflow"), ("mlflow", "MLflow")):
        assert tiles[name]["enabled"] and tiles[name]["title"] == title, tiles[name]
        assert tiles[name]["category"] == "AI Ready", tiles[name]
        icon, _ = request(tiles[name]["icon_url"].removeprefix(BASE_PATH))
        assert b"<svg" in icon, f"{name} icon is not an SVG"
    assert tiles["desktop"]["enabled"], "the desktop tile is gone"
    ok("JupyterLab's launcher has Airflow and MLflow tiles with icons, beside the desktop's")

    # desktop/ starts the desktop on first use; that it still serves proves
    # the component's proxy entries were added to the base's, not put in
    # their place.
    for path in ("api/status", "ai-ready/", "ai-ready/img/Nectar-logo.svg",
                 "ai-ready/img/ai-ready-workshop.svg", "lab", "airflow/", "mlflow/", "desktop/"):
        assert wait_for(path), path
        try:
            _, url = request(path, authenticated=False)
            assert "/login" in url, f"{path} answered without a login, at {url}"
        except HTTPError as error:
            assert error.code in (401, 403), f"{path} without a login: HTTP {error.code}"
        ok(f"{path} serves with a login and refuses without one")

    spec = get_json("api/kernelspecs")["kernelspecs"]["ai-ready"]["spec"]
    assert spec["argv"][0] == "/opt/ai-ready/env/bin/python", spec["argv"]
    ok(f"kernel offered: {spec['display_name']}")

    notebooks = [item["path"] for item in get_json("api/contents/ai-ready/notebooks")["content"]
                 if item["name"].endswith(".ipynb")]
    assert notebooks, "no workshop notebooks in ~/ai-ready/notebooks"
    for path in notebooks:
        kernel = get_json(f"api/contents/{path}")["content"]["metadata"]["kernelspec"]["name"]
        assert kernel == "ai-ready", f"{path} opens with the {kernel} kernel"
    ok(f"{len(notebooks)} workshop notebooks seeded, opening with the ai-ready kernel")


def experiment(kept):
    wait_for("mlflow/")
    try:
        created = get_json("mlflow/api/2.0/mlflow/experiments/create", data={"name": EXPERIMENT})
        assert not kept, "the MLflow experiment from the session before is gone"
        ok(f"MLflow experiment created ({created['experiment_id']})")
    except HTTPError as error:
        assert error.code == 400 and b"RESOURCE_ALREADY_EXISTS" in error.read()
        assert kept, "a new home already has the smoke test's MLflow experiment"
        ok("MLflow experiment is still there")
    found = get_json("mlflow/api/2.0/mlflow/experiments/get-by-name?experiment_name=" + EXPERIMENT)
    assert found["experiment"]["name"] == EXPERIMENT
    browser_writes(found["experiment"]["experiment_id"])


def browser_writes(experiment_id):
    """A browser's write carries its Origin. MLflow accepts the session's own
    and refuses any other; the session's is a public name on a hub."""
    tag = "mlflow/api/2.0/mlflow/experiments/set-experiment-tag"
    data = {"experiment_id": experiment_id, "key": "smoke", "value": "1"}
    get_json(tag, data=data, origin=ORIGIN)
    try:
        get_json(tag, data=data, origin="https://elsewhere.example.org")
        raise AssertionError("MLflow accepted a write from another origin")
    except HTTPError as error:
        assert error.code == 403, f"a write from another origin: HTTP {error.code}"
    ok("MLflow accepts a browser's write from the session's origin and refuses another's")


def airflow_token():
    wait_for("airflow/")
    return get_json("airflow/auth/token")["access_token"]


def dag_run():
    """A real workshop DAG, through the proxy the browser uses: the scheduler,
    the task execution API, the workshop's libraries and MLflow together."""
    token = airflow_token()
    dag = f"airflow/api/v2/dags/{DAG}"
    deadline = time.monotonic() + 600
    while True:
        try:
            request(dag, {"is_paused": False}, method="PATCH", bearer=token)
            break
        except HTTPError as error:
            if error.code != 404 or time.monotonic() > deadline:
                raise
            time.sleep(2)
    # The workshop's DAG fails a model under its quality threshold, and the
    # unseeded training lands on either side of it. That gate is not under test.
    request("airflow/api/v2/variables/vep_mcc_threshold",
            {"key": "vep_mcc_threshold", "value": "0"}, method="PATCH", bearer=token)
    run = "smoke-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    request(dag + "/dagRuns", {"dag_run_id": run, "logical_date": None}, bearer=token)
    while True:
        state = get_json(f"{dag}/dagRuns/{run}", bearer=token)["state"]
        if state == "success":
            break
        assert state != "failed", f"the {DAG} DAG failed; see the task logs under ~/.ai-ready/airflow/logs"
        assert time.monotonic() < deadline, f"the {DAG} DAG is still {state} after 10 minutes"
        time.sleep(2)
    ok(f"the {DAG} DAG ran to success")


def past_runs():
    runs = get_json(f"airflow/api/v2/dags/{DAG}/dagRuns", bearer=airflow_token())["dag_runs"]
    assert any(run["state"] == "success" for run in runs), "Airflow lost its earlier DAG runs"
    ok("Airflow still has its earlier DAG runs")


def kernel():
    import asyncio
    import uuid

    from tornado.websocket import websocket_connect

    code = ("import os, site, sys, mlflow, vep_pipeline\n"
            "assert site.ENABLE_USER_SITE is False, site.ENABLE_USER_SITE\n"
            "assert mlflow.get_experiment_by_name('scidesktop-smoke') is not None\n"
            "assert mlflow.get_tracking_uri().endswith('?host=' + os.environ['AI_READY_RUNTIME'])\n"
            "print('KERNEL', sys.executable, mlflow.get_tracking_uri(), vep_pipeline.__file__)")
    started = get_json("api/kernels", data={"name": "ai-ready"})

    async def run():
        base_ws = f"ws{BASE.removeprefix('http')}api/kernels/{started['id']}/channels?token={TOKEN}"
        # Reconnect repeatedly with distinct session IDs to exercise the
        # /channels WebSocket upgrade path in integration (guarding against
        # ServerApp LazyConfigValue list doubling on connect).
        for _ in range(8):
            probe = await websocket_connect(f"{base_ws}&session_id={uuid.uuid4().hex}")
            probe.close()
            try:
                while await asyncio.wait_for(probe.read_message(), 2) is not None:
                    pass
            except asyncio.TimeoutError:
                pass
        socket = await websocket_connect(f"{base_ws}&session_id={uuid.uuid4().hex}")
        try:
            await socket.write_message(json.dumps({
                "channel": "shell",
                "header": {"msg_id": uuid.uuid4().hex, "msg_type": "execute_request",
                           "username": "", "session": uuid.uuid4().hex, "version": "5.3"},
                "parent_header": {}, "metadata": {},
                "content": {"code": code, "silent": False},
            }))
            while True:
                message = json.loads(await asyncio.wait_for(socket.read_message(), 120))
                content = message["content"]
                if message["msg_type"] == "error":
                    raise AssertionError("\n".join(content["traceback"]))
                if message["msg_type"] == "stream" and content["text"].startswith("KERNEL"):
                    return content["text"].split()[1:]
        finally:
            socket.close()

    try:
        executable, tracking, module = asyncio.run(run())
    finally:
        request(f"api/kernels/{started['id']}", method="DELETE")
    assert executable == "/opt/ai-ready/env/bin/python", executable
    assert tracking.startswith("postgresql+psycopg2://aiready@/mlflow?host=/tmp/ai-ready-"), tracking
    assert module.endswith("/ai-ready/src/vep_pipeline.py"), module
    ok("a notebook kernel imports the workshop's modules and finds MLflow")


if MODE in ("first", "again"):
    wait_for("api/status")
    tools()
    experiment(kept=MODE == "again")
    dag_run()
elif MODE == "recovered":
    wait_for("api/status")
    experiment(kept=True)
    past_runs()
elif MODE == "shutdown":
    request("api/shutdown", data={})
elif MODE == "kernel":
    kernel()
else:
    sys.exit(__doc__)
