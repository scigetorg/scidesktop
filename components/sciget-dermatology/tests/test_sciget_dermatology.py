"""sciget-dermatology configures only the dermatology catalog: sciget
offers qupath, no freesurfer, and nothing outside it."""
from harness.catalog import CatalogChecks


class TestScigetDermatology(CatalogChecks):
    catalog, offered, other = "dermatology", "qupath", "freesurfer"
