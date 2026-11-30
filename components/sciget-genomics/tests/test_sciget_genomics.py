"""sciget-genomics configures only the genomics catalog: sciget
offers nextflow, no niimath, and nothing outside it."""
from harness.catalog import CatalogChecks


class TestScigetGenomics(CatalogChecks):
    catalog, offered, other = "genomics", "nextflow", "niimath"
