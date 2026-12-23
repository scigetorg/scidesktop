"""sciget-ecology configures only the ecology catalog. The catalog is disabled
until apps-catalog's domains.json publishes its apps, which needs this image to
exist first, as omopdesktop's did.

Once it is published: set "use" to true in rootfs/etc/sciget/catalogs.json,
delete the test and the marker below, and add ecology to sciget-all.
"""
import pytest
from harness.catalog import CatalogChecks, as_user


def test_catalog_is_registered_but_disabled(session):
    listed = "\n".join("\t".join(line.split("\t")[:3]) for line in as_user(session, "sciget catalog list").split("\n"))
    assert listed == "ecology\t-\tsystem", f"got: {listed}"


@pytest.mark.xfail(strict=True, reason="the ecology catalog is disabled until apps-catalog publishes its apps")
class TestScigetEcology(CatalogChecks):
    """sciget offers qgis, no freesurfer, and nothing outside the catalog."""
    catalog, offered, other = "ecology", "qgis", "freesurfer"
