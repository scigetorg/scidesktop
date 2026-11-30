"""sciget-preclinical configures only the preclinical catalog: sciget
offers brkraw, no qupath, and nothing outside it."""
from harness.catalog import CatalogChecks


class TestScigetPreclinical(CatalogChecks):
    catalog, offered, other = "preclinical", "brkraw", "qupath"
