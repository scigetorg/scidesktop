"""sciget-molecular-imaging configures only the molecular-imaging catalog: sciget
offers stir, no qupath, and nothing outside it."""
from harness.catalog import CatalogChecks


class TestScigetMolecularImaging(CatalogChecks):
    catalog, offered, other = "molecular-imaging", "stir", "qupath"
    offered_arm64 = "amide"
