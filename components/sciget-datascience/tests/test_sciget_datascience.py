"""sciget-datascience configures only the datascience catalog: sciget
offers postgresanalytics and nothing outside it."""
from harness.catalog import CatalogChecks


class TestScigetDatascience(CatalogChecks):
    catalog, offered, other = "datascience", "postgresanalytics", None
