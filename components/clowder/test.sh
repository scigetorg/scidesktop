#!/usr/bin/env bash
set -euo pipefail

# 1. Manifest, symlink, and no-bytecode checks
test -r /opt/scidesktop/manifest.d/clowder.json
test -x /usr/local/bin/clowder
test -x /opt/clowder/lib/clowder_cli.py
if find /opt/clowder \( -name __pycache__ -o -name '*.pyc' -o -name '*.pyo' \) | grep -q .; then
    echo "Unexpected Python bytecode under /opt/clowder" >&2
    exit 1
fi

# 2. Verify /opt/conda/bin/python3 -I provides httpx (explicit assertion so a
# jupyter-env update that drops transitive httpx fails loudly here).
/opt/conda/bin/python3 -I -c 'import httpx; print("httpx:", httpx.__version__)'

# 3. Verify CLI help and version output under isolated interpreter from a read-only cwd
(cd / && clowder --version | grep -q '^clowder ')
(cd / && clowder --help | grep -q 'pull')

# 4. Verify launcher-links drop-in registers SCIDESKTOP_CLOWDER_URL cleanly
/opt/conda/bin/python3 -I -c '
import sys
sys.path.append("/opt/launcher-links/lib")
from scidesktop_launcher_links.handlers import collect_links

assert [l for l in collect_links(environ={}) if l["id"] == "clowder"] == []
links = [
    l for l in collect_links(environ={"SCIDESKTOP_CLOWDER_URL": "https://clowder.example.org"})
    if l["id"] == "clowder"
]
assert len(links) == 1, links
assert links[0]["title"] == "Clowder", links
assert links[0]["url"] == "https://clowder.example.org", links
assert links[0]["icon"] == "external", links
print("launcher-link ok:", links[0]["url"])
'

# 5. Run full offline unit + mock Clowder v1 & v2 test suite (without writing bytecode)
PYTHONDONTWRITEBYTECODE=1 /opt/conda/bin/python3 -I /tmp/test_unit.py
echo "clowder component test ok"
