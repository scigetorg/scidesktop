"""sciget-microscopy configures only the microscopy catalog: sciget
offers nextpyp and nothing outside it."""
from harness.catalog import CatalogChecks


class TestScigetMicroscopy(CatalogChecks):
    catalog, offered, other = "microscopy", "nextpyp", None
