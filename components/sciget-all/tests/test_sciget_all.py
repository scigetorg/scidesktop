"""sciget-all configures every sciget domain catalog: sciget, run as the
notebook user in a started session, offers a tool of each and puts each
catalog's module folder on MODULEPATH. Domain images that narrow
/etc/sciget/catalogs.json with sciget-<domain> are checked by that
component's tests instead.
"""
import pytest
from harness.catalog import as_user, downloaded, native, offered
from harness.session import docker

CATALOGS = ["neuroimaging", "microscopy", "datascience", "dermatology", "preclinical", "molecular-imaging", "genomics", "omop", "ecology", "engineering"]
TOOLS = {"neuroimaging": "niimath", "microscopy": "nextpyp", "datascience": "postgresanalytics",
         "dermatology": "qupath", "preclinical": "brkraw", "molecular-imaging": "stir",
         "genomics": "nextflow", "omop": "usagi", "ecology": "qgis", "engineering": "frugaleda"}
# Tools to look for on arm64 where the tool above has no arm64 build.
TOOLS_ARM64 = {"microscopy": "cellpose", "molecular-imaging": "amide", "ecology": "biodiverse"}


@pytest.fixture(scope="module", autouse=True)
def not_narrowed(ref):
    """Read from the image, before any session starts."""
    script = (
        'import glob, json, os; '
        'print(" ".join(os.path.basename(p) for p in sorted(glob.glob("/opt/scidesktop/manifest.d/sciget-*.json")) '
        'if os.path.basename(p) != "sciget-all.json" and "catalog" in json.load(open(p))))'
    )
    run = docker("run", "--rm", "--entrypoint", "/opt/conda/bin/python3", ref, "-c", script, check=True)
    narrowing = run.stdout.split()
    if narrowing:
        pytest.skip(f"narrowed by a domain catalog ({narrowing[0]}); checked by its own tests")


def test_every_catalog_from_the_system_layer(session):
    """In this order, and nothing is copied into the home."""
    listed = "\n".join("\t".join(line.split("\t")[:3]) for line in as_user(session, "sciget catalog list").split("\n"))
    assert listed == "\n".join(f"{c}\t{i}\tsystem" for i, c in enumerate(CATALOGS, 1)), f"got: {listed}"
    assert session.sh("[ ! -e ~/.config/sciget/catalogs.json ]").returncode == 0, "~/.config/sciget/catalogs.json exists"


@pytest.mark.parametrize("catalog", CATALOGS)
def test_catalog_is_downloaded_at_start(session, catalog):
    assert downloaded(session, catalog)


@pytest.mark.parametrize("catalog", CATALOGS)
def test_offers_a_tool_of_each_catalog(session, catalog):
    tool = native(session, TOOLS[catalog], TOOLS_ARM64.get(catalog))
    assert downloaded(session, catalog), "see ~/.cache/sciget/refresh.log"
    assert offered(session, tool, catalog), f"sciget offers no {tool} from {catalog}"


def test_modulepath_has_every_catalogs_module_dir(session):
    mp = as_user(session, 'echo "${MODULEPATH:-}"')
    missing = [c for c in CATALOGS if f"/home/jovyan/.local/share/sciget/modules/{c}" not in mp.split(":")]
    assert not missing, f"missing {missing}; got: {mp}"
