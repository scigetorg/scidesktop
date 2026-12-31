#!/usr/bin/env python3
# Copyright (c) Jupyter Development Team.
# Distributed under the terms of the Modified BSD License.
import json
import os
from pathlib import Path
import pwd
import ssl
import sys
import time
import urllib.parse
import urllib.request

# Several operations below deliberately don't check for possible errors
# As this is a health check, it should succeed or raise an exception on error

# Never execute user-writable /opt/conda or ~/.local code as root when the
# container's notebook user is non-root (HEALTHCHECK runs via run-as-user).
nb_user = os.environ.get("NB_USER", "jovyan")
if os.geteuid() == 0 and nb_user != "root":
    sys.exit("docker_healthcheck.py refuses to run as root when NB_USER != root")

# Resolve HOME cleanly when Docker invokes the healthcheck without HOME (or
# with /root for a non-root user), while preserving custom/foreign-UID $HOME,
# before importing jupyter_core.
if not os.environ.get("HOME") or (os.geteuid() != 0 and os.environ.get("HOME") == "/root"):
    try:
        os.environ["HOME"] = pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        os.environ["HOME"] = "/home/" + nb_user

from jupyter_core.paths import jupyter_runtime_dir

runtime_dir = Path(jupyter_runtime_dir())

# MCP writes jpserver-mcp-<pid>.json in this same directory; select only
# Jupyter Server's numeric jpserver-<pid>.json records. Prefer live PIDs and
# newest mtime first so a stale record left by an unclean stop does not hide a
# healthy server, while still probing synthetic records (e.g. unit tests).
candidates = []
for path in runtime_dir.glob("jpserver-*.json"):
    pid_str = path.stem.removeprefix("jpserver-")
    if not pid_str.isdecimal():
        continue
    live = Path(f"/proc/{pid_str}").exists()
    try:
        mtime = path.stat().st_mtime
    except OSError:
        mtime = 0.0
    candidates.append((live, mtime, path))

if not candidates:
    sys.exit(f"No jpserver-<pid>.json runtime record found in {runtime_dir}")

candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)

# Bypass environment HTTP proxies and skip TLS verification for self-signed certs.
ssl_ctx = ssl.create_default_context()
ssl_ctx.check_hostname = False
ssl_ctx.verify_mode = ssl.CERT_NONE
opener = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    urllib.request.HTTPSHandler(context=ssl_ctx),
)

deadline = time.monotonic() + 4.0
last_error = None
for _live, _mtime, json_file in candidates:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        break
    try:
        record = json.loads(json_file.read_bytes())
        url = record["url"]
        if not isinstance(url, str):
            raise TypeError("url is not a string")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        last_error = exc
        continue

    # The server might not be listening on HTTP(S), for example,
    # when it only listens on a UNIX socket (`c.ServerApp.sock` is configured).
    # In this case, there is no TCP URL we can check, so report a healthy state.
    if not url.startswith(("http://", "https://")):
        print(f"Skipping the check for the non-HTTP(S) server URL: {url}")
        sys.exit(0)

    try:
        parsed = urllib.parse.urlsplit(url + "api")
        api_url = urllib.parse.urlunsplit((
            parsed.scheme,
            parsed.netloc,
            urllib.parse.quote(parsed.path, safe="/:@!$&'()*+,;=-._~%"),
            urllib.parse.quote(parsed.query, safe="/?:@!$&'()*+,;=-._~%"),
            urllib.parse.quote(parsed.fragment, safe="/?:@!$&'()*+,;=-._~%"),
        ))
        with opener.open(api_url, timeout=min(3.0, remaining)) as resp:
            if resp.status < 200 or resp.status >= 400:
                raise RuntimeError(f"HTTP {resp.status} from {api_url}")
            print(resp.read())
            sys.exit(0)
    except Exception as exc:
        last_error = exc

raise RuntimeError(f"Healthcheck failed for all runtime records in {runtime_dir}: {last_error}")
