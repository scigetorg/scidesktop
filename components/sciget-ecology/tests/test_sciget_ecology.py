"""sciget-ecology configures only the ecology catalog: sciget
offers qgis, no freesurfer, and nothing outside it."""
import pytest
from harness.catalog import CatalogChecks

# apps-catalog can list the ecology apps only together with an image to launch,
# so until ecodesktop is published the catalog downloads but has no apps. Not
# strict: these checks start to pass when apps-catalog completes the domain, and
# that must not stop the other images from being published. Delete the marker
# and the four overrides then, and add ecology to sciget-all.
no_apps_yet = pytest.mark.xfail(raises=AssertionError, strict=False,
                                reason="apps-catalog does not list the ecology apps yet")


class TestScigetEcology(CatalogChecks):
    catalog, offered, other = "ecology", "qgis", "freesurfer"

    @no_apps_yet
    def test_offers_a_tool_of_the_catalog(self, session):
        super().test_offers_a_tool_of_the_catalog(session)

    @no_apps_yet
    def test_offers_nothing_outside_the_catalog(self, session):
        super().test_offers_nothing_outside_the_catalog(session)

    @no_apps_yet
    def test_jupyter_lmod_shows_only_the_catalogs_cvmfs_modules(self, cvmfs):
        super().test_jupyter_lmod_shows_only_the_catalogs_cvmfs_modules(cvmfs)

    @no_apps_yet
    def test_symlinked_cvmfs_module_loads(self, cvmfs):
        super().test_symlinked_cvmfs_module_loads(cvmfs)
