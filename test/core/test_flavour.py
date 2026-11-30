"""Base integrity of a flavour image: the lighter checks (test/contract.py surfaces).

A flavour image's added components change no startup hook, shell profile,
home default, modulepath, CVMFS or desktop menu, and the base's layers are
copied unchanged, so the full desktop, CVMFS, Hub and Apptainer checks already
ran on the base. These check that the added layers did not break the desktop
route, loopback isolation or the manifest; test_common.py checks the server,
the shared folders and image hygiene. The desktop route starts the desktop,
so it has a container of its own; the rest reads the shared session.
"""
import pytest
from harness.probes import external_ports, http


@pytest.mark.ports("flavour-smoke.sh", "desktop route serves", "only 8888 listens externally")
def test_desktop_route_serves_and_stays_on_loopback(new_session):
    """The route opens first, so services it starts on demand (Selkies, the
    desktop session's helpers) are also held to loopback."""
    s = new_session()
    code = http(s, "/desktop/", timeout=180)[0]
    assert code == "200", f"desktop route serves (HTTP {code})"
    assert external_ports(s) == "8888"


@pytest.mark.ports("flavour-smoke.sh", "version manifest complete")
def test_version_manifest_complete(session):
    run = session.exec("python3", "-c", """
import glob, json, sys
names = {p.split("/")[-1][:-5] for p in glob.glob("/opt/scidesktop/manifest.d/*.json")}
[json.load(open(p)) for p in glob.glob("/opt/scidesktop/manifest.d/*.json")]
need = {"os-ubuntu", "startup", "jupyter-env", "selkies", "apptainer", "lmod", "sciget", "slurm", "launcher-links"}
sys.exit(0 if need <= names else f"missing: {need - names}")""")
    assert run.returncode == 0, run.stderr
