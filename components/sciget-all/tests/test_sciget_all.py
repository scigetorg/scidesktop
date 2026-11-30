"""sciget-all configures every sciget domain catalog: sciget, run as the
notebook user in a started session, offers a tool of each and puts each
catalog's module folder on MODULEPATH. Domain images that narrow
/etc/sciget/catalogs.json with sciget-<domain> are checked by that
component's tests instead.
"""
import pytest
from harness.catalog import as_user, downloaded, offered
from harness.session import docker

CATALOGS = ["neuroimaging", "microscopy", "datascience", "dermatology", "preclinical", "molecular-imaging", "genomics"]
TOOLS = {"neuroimaging": "niimath", "microscopy": "nextpyp", "datascience": "postgresanalytics",
         "dermatology": "qupath", "preclinical": "brkraw", "molecular-imaging": "stir", "genomics": "nextflow"}


@pytest.fixture(scope="module", autouse=True)
def not_narrowed(ref):
    """Read from the image, before any session starts."""
    manifests = docker("run", "--rm", "--entrypoint", "ls", ref, "/opt/scidesktop/manifest.d", check=False).stdout.split()
    narrowing = [m for m in manifests if m in {f"sciget-{c}.json" for c in CATALOGS}]
    if narrowing:
        pytest.skip(f"narrowed by a domain catalog ({narrowing[0]}); checked by its own tests")


@pytest.mark.ports("sciget-all-smoke.sh", "neuroimaging, microscopy, datascience, dermatology, preclinical, "
                   "molecular-imaging and genomics catalogs come from the system layer")
def test_every_catalog_from_the_system_layer(session):
    """In this order, and nothing is copied into the home."""
    listed = "\n".join("\t".join(line.split("\t")[:3]) for line in as_user(session, "sciget catalog list").split("\n"))
    assert listed == "\n".join(f"{c}\t{i}\tsystem" for i, c in enumerate(CATALOGS, 1)), f"got: {listed}"
    assert session.sh("[ ! -e ~/.config/sciget/catalogs.json ]").returncode == 0, "~/.config/sciget/catalogs.json exists"


@pytest.mark.parametrize("catalog", CATALOGS)
@pytest.mark.ports("sciget-all-smoke.sh", "the ${catalog} catalog is downloaded at start")
def test_catalog_is_downloaded_at_start(session, catalog):
    assert downloaded(session, catalog)


@pytest.mark.parametrize("catalog", CATALOGS)
@pytest.mark.ports("sciget-all-smoke.sh",
                   'sciget offers niimath ($(cut -f 1 <<<"${found_neuro}"))',
                   'sciget offers nextpyp ($(cut -f 1 <<<"${found_micro}"))',
                   'sciget offers postgresanalytics ($(cut -f 1 <<<"${found_ds}"))',
                   'sciget offers qupath ($(cut -f 1 <<<"${found_derm}"))',
                   'sciget offers brkraw ($(cut -f 1 <<<"${found_preclin}"))',
                   'sciget offers stir ($(cut -f 1 <<<"${found_mol}"))',
                   'sciget offers nextflow ($(cut -f 1 <<<"${found_gen}"))')
def test_offers_a_tool_of_each_catalog(session, catalog):
    tool = TOOLS[catalog]
    assert downloaded(session, catalog), "see ~/.cache/sciget/refresh.log"
    assert offered(session, tool, catalog), f"sciget offers no {tool} from {catalog}"


@pytest.mark.ports("sciget-all-smoke.sh", "Lmod MODULEPATH includes neuroimaging, microscopy, datascience, dermatology, "
                   "preclinical, molecular-imaging and genomics sciget module dirs")
def test_modulepath_has_every_catalogs_module_dir(session):
    mp = as_user(session, 'echo "${MODULEPATH:-}"')
    missing = [c for c in CATALOGS if f"/home/jovyan/.local/share/sciget/modules/{c}" not in mp.split(":")]
    assert not missing, f"missing {missing}; got: {mp}"
