"""sciget-omop configures the omop domain catalog (rank 1) alongside the
datascience companion catalog (rank 2), offering postgresanalytics and nothing
outside those two catalogs.
"""
import json
import re
import shutil
import tempfile
import uuid
from pathlib import Path

import pytest
from harness.catalog import MAKE_SMOKETOOL, UNDO_SMOKETOOL, as_user, downloaded, native, offered, tools
from harness.probes import http
from harness.session import Session

ACTIVE_CATALOGS = ("omop", "datascience")
OFFERED_TOOL = "postgresanalytics"
EXCLUDED_TOOL = "niimath"


def test_only_omop_and_datascience_from_system_layer(session):
    """System layer lists omop (rank 1) and datascience (rank 2); nothing copied into home."""
    listed = "\n".join("\t".join(line.split("\t")[:3]) for line in as_user(session, "sciget catalog list").split("\n"))
    assert listed == "omop\t1\tsystem\ndatascience\t2\tsystem", f"got: {listed}"
    assert session.sh("[ ! -e ~/.config/sciget/catalogs.json ]").returncode == 0, "~/.config/sciget/catalogs.json exists"


def test_active_catalogs_are_downloaded_at_start(session):
    for cat in ACTIVE_CATALOGS:
        assert downloaded(session, cat), f"{cat} not downloaded; see ~/.cache/sciget/refresh.log"


def test_offers_a_tool_of_the_active_catalogs(session):
    for cat in ACTIVE_CATALOGS:
        assert downloaded(session, cat), f"{cat} not downloaded; see ~/.cache/sciget/refresh.log"
    tool = native(session, OFFERED_TOOL)
    spec, origin = next(
        ((s, cat) for cat in ACTIVE_CATALOGS if (s := offered(session, tool, cat))),
        ("", ""),
    )
    assert spec, f"sciget offers no {tool} from {ACTIVE_CATALOGS}"
    code, body = http(session, "/scidesktop/applications")
    assert code == "200", body[:400]
    data = json.loads(body)
    assert any(
        f"{app['name']}/{v['version']}".casefold() == spec.casefold() and v["actions"]
        for app in data["apps"]
        for v in app["variants"]
        if v["origin"] == origin
    ), (spec, origin, data["warning"])


def test_offers_nothing_outside_the_active_catalogs(session):
    for cat in ACTIVE_CATALOGS:
        assert downloaded(session, cat), f"{cat} not downloaded; see ~/.cache/sciget/refresh.log"
    run = session.exec("bash", "-lc", "sciget find")
    assert run.returncode == 0, f"sciget find failed: {run.stderr}"
    found = tools(run.stdout.rstrip("\n"))
    assert run.stdout.rstrip("\n"), "sciget find returned no tools"
    outside = [name for name, cat in found if cat not in ("", *ACTIVE_CATALOGS)]
    other = [name for name, _ in found if name.startswith(f"{EXCLUDED_TOOL}/")]
    assert not other and not outside, f"{len(other)} {EXCLUDED_TOOL}, {len(outside)} from other catalogs: {(other + outside)[:5]}"


@pytest.fixture
def smoketool(session):
    name = f"sdtest-smoketool-{uuid.uuid4().hex[:8]}"
    try:
        session.out(MAKE_SMOKETOOL.format(catalog="omop", name=name))
        yield name
    finally:
        session.out(UNDO_SMOKETOOL.format(catalog="omop", name=name))


@pytest.mark.parametrize("mode", ["-lc", "-ic"])
def test_sciget_modules_on_the_path(session, smoketool, mode):
    run = session.exec("bash", mode, f"module -t avail {smoketool}")
    listed = run.stdout + run.stderr
    assert any(line.startswith(f"{smoketool}/1.0") for line in listed.splitlines()), \
        f"no {smoketool}/1.0 from bash {mode}: {listed[-2000:]}"


def test_sciget_modules_on_the_jupyter_servers_path(session):
    paths = http(session, "/module/paths")[1]
    for cat in ACTIVE_CATALOGS:
        assert f"sciget/modules/{cat}" in paths, paths[:2000]


@pytest.fixture(scope="module")
def cvmfs(ref, session):
    for cat in ACTIVE_CATALOGS:
        assert downloaded(session, cat), f"{cat} not downloaded; see ~/.cache/sciget/refresh.log"
    sample = next(
        ((name.split("/", 1), cat) for name, cat in tools(as_user(session, "sciget find"))
         if cat in ACTIVE_CATALOGS and "/" in name),
        None,
    )
    assert sample and sample[0][1], f"could not pick a sample tool from {ACTIVE_CATALOGS} for CVMFS Lmod isolation check"
    (tool, version), sample_cat = sample
    mock = Path(tempfile.mkdtemp(prefix="sdtest-cvmfs-"))
    s = None
    try:
        for d in (
            f"neurodesk-modules/functional_imaging/{EXCLUDED_TOOL}",
            f"containers/modules/{EXCLUDED_TOOL}",
            f"containers/modules/{tool}",
        ):
            (mock / d).mkdir(parents=True)
        (mock / f"neurodesk-modules/functional_imaging/{EXCLUDED_TOOL}/26.0.lua").write_text(
            f'whatis("{EXCLUDED_TOOL}")\n'
        )
        (mock / f"containers/modules/{EXCLUDED_TOOL}/26.0.lua").write_text(f'whatis("{EXCLUDED_TOOL}")\n')
        (mock / f"containers/modules/{tool}/{version}.lua").write_text(
            f'whatis("{tool}")\nsetenv("SCIDESKTOP_CVMFS_MOD_LOADED", "1")\n'
        )
        for p in [mock, *mock.rglob("*")]:
            p.chmod(0o755 if p.is_dir() else 0o644)
        s = Session(ref, env={"SCIDESKTOP_SCIGET_REFRESH": "no"},
                    volumes=[f"{mock}:/cvmfs/neurodesk.ardc.edu.au:ro"])
        s.run()
        http(s, "/module/modules", user=None)
        s.sh("sciget refresh >/dev/null")
        yield s, f"{tool}/{version}", EXCLUDED_TOOL, sample_cat
    finally:
        if s:
            s.remove()
        shutil.rmtree(mock, ignore_errors=True)


def test_jupyter_lmod_shows_only_active_catalogs_cvmfs_modules(cvmfs):
    s, spec, excluded, sample_cat = cvmfs
    paths = http(s, "/module/paths", user=None)[1]
    assert re.search(rf"cvmfs-modules/[^/]+/{re.escape(sample_cat)}-", paths) \
        and "neurodesk-modules/" not in paths, f"got: {paths[:500]}"
    modules = http(s, "/module/modules", user=None)[1]
    assert f'"{spec}"' in modules and f'"{excluded}/' not in modules, f"got: {modules[:200]}"


def test_symlinked_cvmfs_module_loads(cvmfs):
    s, spec, _, _ = cvmfs
    run = s.sh(f"module load '{spec}' && [ \"${{SCIDESKTOP_CVMFS_MOD_LOADED:-}}\" = 1 ]")
    assert run.returncode == 0, (run.stdout + run.stderr)[-2000:]
