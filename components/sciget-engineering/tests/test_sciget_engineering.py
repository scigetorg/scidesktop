"""sciget-engineering configures the engineering catalog (priority 1) before the
datascience companion catalog (priority 2): sciget offers frugaleda from
engineering and postgresanalytics from datascience, no niimath, and nothing
outside the two."""
import json

from harness.catalog import CatalogChecks, downloaded, native, offered
from harness.probes import http


class TestScigetEngineering(CatalogChecks):
    catalog, offered, other = "datascience", "postgresanalytics", "niimath"
    primary = "engineering"

    def test_offers_frugaleda_from_engineering(self, session):
        assert downloaded(session, "engineering"), "see ~/.cache/sciget/refresh.log"
        tool = native(session, "frugaleda")
        spec = offered(session, tool, "engineering")
        assert spec, f"sciget offers no {tool} from engineering"
        code, body = http(session, "/scidesktop/applications")
        assert code == "200", body[:400]
        data = json.loads(body)
        assert any(
            f"{app['name']}/{v['version']}".casefold() == spec.casefold() and v["actions"]
            for app in data["apps"]
            for v in app["variants"]
            if v["origin"] == "engineering"
        ), (spec, data["warning"])
