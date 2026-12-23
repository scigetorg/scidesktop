"""sciget-ecology configures only the ecology catalog: sciget
offers qgis, no freesurfer, and nothing outside it."""
from harness.catalog import CatalogChecks


class TestScigetEcology(CatalogChecks):
    catalog, offered, other = "ecology", "qgis", "freesurfer"
    offered_arm64 = "biodiverse"
