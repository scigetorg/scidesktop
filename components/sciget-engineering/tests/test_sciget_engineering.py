"""sciget-engineering configures the engineering catalog, which has EESSI tools and no
containers yet, before datascience: sciget offers datascience's
postgresanalytics, no niimath, and nothing outside the two."""
from harness.catalog import CatalogChecks


class TestScigetEngineering(CatalogChecks):
    catalog, offered, other = "datascience", "postgresanalytics", "niimath"
    primary = "engineering"
