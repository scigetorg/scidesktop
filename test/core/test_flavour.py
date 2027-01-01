"""Base integrity of a flavour image: the lighter checks (test/contract.py surfaces).

A flavour image's added components change no startup hook, shell profile,
home default, modulepath, CVMFS or desktop menu, and the base's layers are
copied unchanged, so the full desktop, CVMFS, Hub and Apptainer checks already
ran on the base. These check that the added layers did not break the desktop
route or loopback isolation. test_common.py checks the server, manifest,
shared folders and image hygiene. The route starts the desktop, so it has
a container of its own.
"""
from harness.probes import external_ports, http


def test_desktop_route_serves_and_stays_on_loopback(new_session):
    """The route opens first, so services it starts on demand (Selkies, the
    desktop session's helpers) are also held to loopback."""
    s = new_session()
    code = http(s, "/desktop/", timeout=180)[0]
    assert code == "200", f"desktop route serves (HTTP {code})"
    assert external_ports(s) == "8888"
