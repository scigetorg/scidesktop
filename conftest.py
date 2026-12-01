"""Fixtures and collection for the image tests in components/<name>/tests/.

    python3 -m pytest --ref scidesktop:ci --component slurm --component datalad

test/image-smoke.sh chooses the components, by the same rule as for the
shell suites, and passes each as --component.
"""
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "test"))

from harness.session import (  # noqa: E402
    Session,
    bind_pytest_session,
    defer_sigterm,
    in_pytest_teardown,
    install_sigterm_handler,
    sigterm_received,
)


def pytest_addoption(parser):
    parser.addoption("--ref", required=True, help="the built image to test")
    parser.addoption("--component", action="append", default=[],
                     help="a component whose tests run; repeatable")


def pytest_configure(config):
    """The first SIGTERM ends the run as Ctrl-C does (deferred if pytest is
    already tearing down fixtures so every finalizer finishes before stopping);
    later ones are ignored until the run ends. test/image-smoke.sh stops its
    pytest runs that way."""
    install_sigterm_handler()


def pytest_sessionstart(session):
    bind_pytest_session(session)


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_teardown(item, nextitem):
    with in_pytest_teardown():
        yield


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_sessionfinish(session, exitstatus):
    with in_pytest_teardown():
        yield
    if sigterm_received():
        session.exitstatus = pytest.ExitCode.INTERRUPTED


def pytest_ignore_collect(collection_path, config):
    """Only components/<name>/tests/ of the chosen components."""
    try:
        parts = collection_path.resolve().relative_to(ROOT / "components").parts
    except ValueError:
        return None
    if not parts:
        return None
    return parts[0] not in config.getoption("--component") or (len(parts) > 1 and parts[1] != "tests")


@pytest.fixture(scope="session")
def ref(pytestconfig):
    return pytestconfig.getoption("--ref")


@pytest.fixture(scope="session")
def session(ref):
    """The session the tests share: the notebook user and 4 GB. A test only
    reads it and works in folders of its own. A test that stops, restarts or
    starts it differently uses new_session."""
    shared = Session(ref, memory="4g")
    try:
        yield shared.run()
    finally:
        shared.remove()


@pytest.fixture(scope="session")
def eessi_session(ref):
    """A session started with an empty EESSI module tree mounted read-only at
    /cvmfs/software.eessi.io/init/modules, so the EESSI launchers register at
    start, and 2 GB of shared memory. The domain environment tests share it
    and work in folders of their own."""
    stub = tempfile.mkdtemp(prefix="sdtest-eessi-")
    Path(stub).chmod(0o755)
    shared = Session(ref, shm_size="2g", volumes=[f"{stub}:/cvmfs/software.eessi.io/init/modules:ro"])
    try:
        yield shared.run()
    finally:
        with defer_sigterm():
            shared.remove()
            shutil.rmtree(stub, ignore_errors=True)


VIEWER_URL = "/user/viewer-smoke/"
HUB_CSP = "default-src 'self', frame-ancestors 'none'; report-uri /hub/security/csp-report"


@pytest.fixture(scope="module")
def viewer_session(ref):
    """A session under a nested URL, with JupyterHub's service prefix and its
    Content-Security-Policy, as JupyterHub serves it. Each viewer component's
    tests get their own, so a failed save leaves nothing for another."""
    shared = Session(ref, base_url=VIEWER_URL, env={"JUPYTERHUB_SERVICE_PREFIX": VIEWER_URL},
                     args=['--ServerApp.tornado_settings={"headers":{"Content-Security-Policy":"' + HUB_CSP + '"}}'])
    try:
        yield shared.run()
    finally:
        shared.remove()


@pytest.fixture(scope="module")
def vscode_session(ref):
    """A session under a nested URL, with JupyterHub's service prefix, and no
    network, so an extension that had to be downloaded is missing. Each VS Code
    extension component's tests get their own, so each opens a fresh
    code-server; opening the VS Code tile starts it."""
    shared = Session(ref, base_url="/user/vscode-smoke/", env={"JUPYTERHUB_SERVICE_PREFIX": "/user/vscode-smoke/"},
                     options=["--network", "none"])
    try:
        yield shared.run()
    finally:
        shared.remove()


@pytest.fixture
def new_session(ref):
    """Containers of the test's own, removed after it: new_session(user=..., env=...)."""
    made = []

    def make(**options):
        made.append(Session(ref, **options))
        return made[-1].run()

    try:
        yield make
    finally:
        with defer_sigterm():
            for s in made:
                s.remove()
