"""sciget-neuroimaging configures only the neuroimaging catalog: sciget
offers niimath, no nextpyp, and nothing outside it."""
from harness.catalog import CatalogChecks


class TestScigetNeuroimaging(CatalogChecks):
    catalog, offered, other = "neuroimaging", "niimath", "nextpyp"
