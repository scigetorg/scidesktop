"""The openmetadata-link component: optional OpenMetadata launcher tile."""


def test_openmetadata_launcher_link_enabled(session):
    """SCIDESKTOP_OPENMETADATA_URL enables the OpenMetadata tile and stays hidden when unset."""
    run = session.exec("/opt/conda/bin/python", "-c", """
import sys
sys.path.append("/opt/launcher-links/lib")
from scidesktop_launcher_links.handlers import collect_links

def openmetadata_links(env):
    return [link for link in collect_links(environ=env) if link["id"] == "openmetadata"]

assert openmetadata_links({}) == []
assert openmetadata_links({"SCIDESKTOP_OPENMETADATA_URL": "   "}) == []
assert openmetadata_links({"SCIDESKTOP_OPENMETADATA_URL": "javascript:alert(1)"}) == []
links = openmetadata_links({"SCIDESKTOP_OPENMETADATA_URL": "https://openmetadata.example.org"})
assert len(links) == 1, links
assert links[0]["title"] == "OpenMetadata", links
assert links[0]["url"] == "https://openmetadata.example.org", links
assert links[0]["icon"] == "openmetadata", links
""")
    assert run.returncode == 0, f"openmetadata launcher link: {run.stdout}{run.stderr}"
