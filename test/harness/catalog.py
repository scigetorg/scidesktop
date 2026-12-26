"""The checks of an image that copies a sciget catalog component
(components/sciget-<catalog>/tests/): it configures one catalog, and sciget,
run as the notebook user in a started session, offers only that catalog's
tools. The catalog is downloaded from its publisher, as in every session.

    class TestScigetMicroscopy(CatalogChecks):
        catalog, offered, other = "microscopy", "nextpyp", None

A component whose own domain has only EESSI tools so far lists that domain first,
names it in `primary`, and takes its containers from `catalog`.
"""
import json
import re
import shutil
import tempfile
import uuid
from pathlib import Path

import pytest
from harness.probes import http
from harness.session import Session

# Writes a module <name>/1.0 into the catalog's folder of sciget's module
# folder, and records the topmost folder it made; UNDO removes that folder.
# The name is new each time, so no existing module is overwritten.
MAKE_SMOKETOOL = """
d="$(sciget config get module_dir)/{catalog}/{name}"
top="${{d}}"
while [ ! -e "$(dirname "${{top}}")" ]; do top="$(dirname "${{top}}")"; done
echo "${{top}}" >/tmp/{name}
mkdir -p "${{d}}" && echo 'whatis("smoke")' >"${{d}}/1.0.lua"
"""
UNDO_SMOKETOOL = """
[ ! -s /tmp/{name} ] || rm -rf "$(cat /tmp/{name})"
rm -f /tmp/{name}
"""


def as_user(s, script, mode="-lc"):
    """What a bash of the notebook user in /tmp prints on stdout, as $(...) keeps it."""
    return s.exec("bash", mode, script).stdout.rstrip("\n")


def tools(lines):
    """`sciget find` lines as (tool/version, catalog) pairs; a line without a tab
    has an empty catalog."""
    return [(line.split("\t") + [""])[:2] for line in lines.splitlines()]


def offered(s, tool, catalog):
    """The first tool/version of `sciget find <tool>` from the catalog, or ''."""
    return next((name for name, cat in tools(as_user(s, f"sciget find {tool}"))
                 if name.startswith(f"{tool}/") and cat == catalog), "")


def native(s, tool, arm64=None):
    """The catalog's name of the tool's build for this machine. Neurodesk names
    an arm64 build <tool>_arm64, and sciget may hide an x86_64 build on arm64.
    Pass arm64 to name another tool there, for a tool without an arm64 build."""
    return f"{arm64 or tool}_arm64" if s.out("uname -m", login=False).strip() == "aarch64" else tool


def downloaded(s, catalog):
    """Whether the catalog's folder appears in the sciget cache within 60 s."""
    return s.sh(f"for _ in $(seq 1 60); do ls ~/.cache/sciget/catalogs/{catalog}-*/ >/dev/null 2>&1 && exit 0;"
                " sleep 1; done; exit 1").returncode == 0


class CatalogChecks:
    catalog = None      # the one catalog the component configures
    offered = None      # a tool of that catalog
    offered_arm64 = None  # a tool to look for on arm64, if `offered` has no <tool>_arm64 build
    other = None        # a tool of another catalog, which must not be offered
    primary = None      # a catalog listed before it that may have no containers yet

    def test_only_the_catalog_from_the_system_layer(self, session):
        """Nothing is copied into the home."""
        listed = "\n".join("\t".join(line.split("\t")[:3]) for line in as_user(session, "sciget catalog list").split("\n"))
        expected = "\n".join(f"{name}\t{rank}\tsystem" for rank, name in
                             enumerate(filter(None, (self.primary, self.catalog)), 1))
        assert listed == expected, f"got: {listed}"
        assert session.sh("[ ! -e ~/.config/sciget/catalogs.json ]").returncode == 0, "~/.config/sciget/catalogs.json exists"

    def test_catalog_is_downloaded_at_start(self, session):
        for name in filter(None, (self.primary, self.catalog)):
            assert downloaded(session, name), f"{name}: see ~/.cache/sciget/refresh.log"

    def test_offers_a_tool_of_the_catalog(self, session):
        assert downloaded(session, self.catalog), "see ~/.cache/sciget/refresh.log"
        tool = native(session, self.offered, self.offered_arm64)
        spec = offered(session, tool, self.catalog)
        assert spec, f"sciget offers no {tool} from {self.catalog}"
        code, body = http(session, "/scidesktop/applications")
        assert code == "200", body[:400]
        data = json.loads(body)
        assert any(f"{app['name']}/{v['version']}".casefold() == spec.casefold() and v["actions"]
                   for app in data["apps"] for v in app["variants"] if v["origin"] == self.catalog), \
            (spec, data["warning"])

    def test_offers_nothing_outside_the_catalog(self, session):
        assert downloaded(session, self.catalog), "see ~/.cache/sciget/refresh.log"
        run = session.exec("bash", "-lc", "sciget find")
        assert run.returncode == 0, "sciget find failed while checking catalog isolation"
        found = tools(run.stdout.rstrip("\n"))
        assert run.stdout.rstrip("\n"), "sciget find returned no tools"
        outside = [name for name, cat in found if cat not in ("", self.primary, self.catalog)]
        other = [name for name, _ in found if self.other and name.startswith(f"{self.other}/")]
        assert not other and not outside, f"{len(other)} {self.other}, {len(outside)} from other catalogs: {(other + outside)[:5]}"

    @pytest.fixture
    def smoketool(self, session):
        """A module of the catalog's: its name."""
        name = f"sdtest-smoketool-{uuid.uuid4().hex[:8]}"
        try:
            session.out(MAKE_SMOKETOOL.format(catalog=self.catalog, name=name))
            yield name
        finally:
            session.out(UNDO_SMOKETOOL.format(catalog=self.catalog, name=name))

    @pytest.mark.parametrize("mode", ["-lc", "-ic"])
    def test_sciget_modules_on_the_path(self, session, smoketool, mode):
        """New login shells (JupyterLab terminals) and other interactive shells
        (desktop terminals)."""
        run = session.exec("bash", mode, f"module -t avail {smoketool}")
        listed = run.stdout + run.stderr
        assert any(line.startswith(f"{smoketool}/1.0") for line in listed.splitlines()), \
            f"no {smoketool}/1.0 from bash {mode}: {listed[-2000:]}"

    def test_sciget_modules_on_the_jupyter_servers_path(self, session):
        """The Lmod panel lists the folders the server started with."""
        paths = http(session, "/module/paths")[1]
        assert f"sciget/modules/{self.catalog}" in paths, paths[:2000]

    @pytest.fixture(scope="class")
    @classmethod
    def cvmfs(cls, ref, session):
        """A session with a mock Neurodesk CVMFS repository: a foreign tool
        (cls.other or afni) in its neurodesk-modules tree and its containers'
        modules, and a tool of the catalog in its containers' modules. The
        jupyterlmod avail cache is read before `sciget refresh` makes the
        catalog's modules, as a running panel would have. Yields the session,
        the catalog tool/version, and the excluded foreign tool name."""
        assert downloaded(session, cls.catalog), "see ~/.cache/sciget/refresh.log"
        excluded = cls.other or "afni"
        sample = next(((name.split("/", 1)) for name, cat in tools(as_user(session, "sciget find"))
                       if cat == cls.catalog and name.find("/") > 0), None)
        assert sample and sample[1], f"could not pick a {cls.catalog} sample tool for CVMFS Lmod isolation check"
        tool, version = sample
        mock = Path(tempfile.mkdtemp(prefix="sdtest-cvmfs-"))
        s = None
        try:
            for d in (f"neurodesk-modules/functional_imaging/{excluded}",
                      f"containers/modules/{excluded}",
                      f"containers/modules/{tool}"):
                (mock / d).mkdir(parents=True)
            (mock / f"neurodesk-modules/functional_imaging/{excluded}/26.0.lua").write_text(
                f'whatis("{excluded}")\n')
            (mock / f"containers/modules/{excluded}/26.0.lua").write_text(f'whatis("{excluded}")\n')
            (mock / f"containers/modules/{tool}/{version}.lua").write_text(
                f'whatis("{tool}")\nsetenv("SCIDESKTOP_CVMFS_MOD_LOADED", "1")\n')
            for p in [mock, *mock.rglob("*")]:
                p.chmod(0o755 if p.is_dir() else 0o644)
            s = Session(ref, env={"SCIDESKTOP_SCIGET_REFRESH": "no"},
                        volumes=[f"{mock}:/cvmfs/neurodesk.ardc.edu.au:ro"])
            s.run()
            http(s, "/module/modules", user=None)
            s.sh("sciget refresh >/dev/null")
            yield s, f"{tool}/{version}", excluded
        finally:
            if s:
                s.remove()
            shutil.rmtree(mock, ignore_errors=True)

    def test_jupyter_lmod_shows_only_the_catalogs_cvmfs_modules(self, cvmfs):
        """Every domain catalog (including neuroimaging in neurodesktop) avoids
        the unfiltered neurodesk-modules tree; Lmod sees only the catalog's own
        CVMFS tools, and the running panel picks them up without a restart."""
        s, spec, excluded = cvmfs
        paths = http(s, "/module/paths", user=None)[1]
        assert re.search(rf"cvmfs-modules/[^/]+/{re.escape(self.catalog)}-", paths) \
            and "neurodesk-modules/" not in paths, f"got: {paths[:500]}"
        modules = http(s, "/module/modules", user=None)[1]
        assert f'"{spec}"' in modules and f'"{excluded}/' not in modules, f"got: {modules[:200]}"

    def test_symlinked_cvmfs_module_loads(self, cvmfs):
        s, spec, _ = cvmfs
        run = s.sh(f"module load '{spec}' && [ \"${{SCIDESKTOP_CVMFS_MOD_LOADED:-}}\" = 1 ]")
        assert run.returncode == 0, (run.stdout + run.stderr)[-2000:]
