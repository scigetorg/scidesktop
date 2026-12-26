"""sciget-astronomy configures the astronomy catalog, which has EESSI tools and no
containers yet, before datascience: sciget offers datascience's
postgresanalytics, no niimath, and nothing outside the two."""
from harness.catalog import CatalogChecks


class TestScigetAstronomy(CatalogChecks):
    catalog, offered, other = "datascience", "postgresanalytics", "niimath"
    primary = "astronomy"
