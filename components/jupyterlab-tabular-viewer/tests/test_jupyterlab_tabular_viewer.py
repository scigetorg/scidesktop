"""jupyterlab-tabular-viewer opens Parquet, .xlsx and SQLite files from the home
with the right values, refuses those too large for the notebook server, and
cannot keep the server from starting."""
import json

import pytest

from harness.session import TOKEN
from harness.viewer import ViewerChecks

LIB = "/opt/jupyterlab-tabular-viewer/lib"
PREFIX = "jupyterlab-tabular-data-viewer-extension/"
POSTS = ("metadata", "data", "column-stats", "unique-values")
PYTHON = "for p in /opt/datascience-env /opt/omop-env; do [ -x $p/bin/python ] && exec $p/bin/python -; done"

SEED = f"""
import datetime as dt, os, sqlite3, sys, zipfile
from decimal import Decimal
import pyarrow as pa, pyarrow.parquet as pq
sys.path.append("{LIB}")
import openpyxl

os.makedirs("/tmp/tabular-outside")
os.makedirs("/home/jovyan/tabular")
os.chdir("/home/jovyan/tabular")

ns = pa.array([1704067200123456789, None], pa.timestamp("ns"))
brisbane = dt.timezone(dt.timedelta(hours=10))
values = pa.table({{
    "id": [2**53 + 1, 7],
    "price": pa.array([Decimal("12345678901234567.89"), Decimal("12.50")], pa.decimal128(20, 2)),
    "day": [dt.date(2024, 2, 29), dt.date(1850, 1, 1)],
    "at": pa.array([dt.datetime(2024, 1, 1, 10, tzinfo=brisbane), None], pa.timestamp("us", "Australia/Brisbane")),
    "ns": ns,
    "city": pa.array(["Zürich", None]).dictionary_encode(),
    "tags": [["a", "b"], None],
    "units": pa.array([[("price", ["AUD"])], None], pa.map_(pa.string(), pa.list_(pa.string()))),
}})
pq.write_table(values, "values.parquet")
pq.write_table(values, "/tmp/tabular-outside/values.parquet")
cities = ["Perth", None, "Zürich", "Perth", "Cairns"]
pq.write_table(pa.table({{
    "list": [[c, "x"] for c in cities],
    "struct": [{{"city": c, "n": i}} for i, c in enumerate(cities)],
    "map": pa.array([[("city", c)] for c in cities], pa.map_(pa.string(), pa.string())),
}}), "row-groups.parquet", row_group_size=2)
open("broken.parquet", "wb").write(open("values.parquet", "rb").read()[:900])
open("broken.xlsx", "wb").write(b"not a workbook")
open("broken.sqlite", "wb").write(b"SQLite format 3\\0" + b"x" * 5000)

# 512 MB: 66,076,419 whole numbers of eight bytes and a bit that says whether
# the value is there. The text is one value, which
# the file holds once and the viewer would hold 600,000 times.
for name, rows in (("under", 66_000_000), ("over", 67_200_000)):
    pq.write_table(pa.table({{"n": pa.repeat(pa.scalar(1), rows)}}), name + ".parquet")
pq.write_table(pa.table({{"t": pa.repeat(pa.scalar("x" * 1000), 600_000)}}), "over-text.parquet")
long = pa.repeat(pa.scalar("x" * 500_000), 4096)
pq.write_table(pa.table({{"t": long}}), "over-long-text.parquet")
pq.write_table(pa.table({{"t": pa.ListArray.from_arrays(pa.array(range(4097), pa.int32()), long)}}),
               "over-nested-text.parquet")
pq.write_table(pa.table({{"t": pa.MapArray.from_arrays(pa.array(range(4097), pa.int32()), pa.repeat(pa.scalar("k"), 4096),
                                                    long)}}), "over-row-groups.parquet", row_group_size=256)

numbers = "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < ?)"
for name, rows in (("under", 500_000), ("over", 500_001)):
    with sqlite3.connect(name + ".sqlite") as db:
        db.execute("CREATE TABLE t (" + ", ".join("abcdefghij") + ")")
        db.execute("INSERT INTO t " + numbers + " SELECT " + ", ".join("i" * 10) + " FROM n", (rows,))
with sqlite3.connect("over-first.sqlite") as db:
    db.execute("CREATE TABLE big (" + ", ".join("abcdefghij") + ")")
    db.execute("INSERT INTO big " + numbers + " SELECT " + ", ".join("i" * 10) + " FROM n", (500_001,))
    db.execute("CREATE TABLE small AS SELECT 7 AS n")
# 256 MB: few cells of long text, a million characters each.
for name, rows in (("under", 268), ("over", 269)):
    with sqlite3.connect(name + "-text.sqlite") as db:
        db.execute("CREATE TABLE t (i, t TEXT AS (printf('%.*c', 1000000, 'x')) VIRTUAL)")
        db.execute("INSERT INTO t " + numbers + " SELECT i FROM n", (rows,))

openpyxl.Workbook().save("/tmp/tabular-outside/empty.xlsx")
two = openpyxl.Workbook()
two.create_sheet("Second")
two.save("two-sheets.xlsx")

def workbook(name, rows, dimension="", last=""):
    with zipfile.ZipFile("/tmp/tabular-outside/empty.xlsx") as empty, \\
            zipfile.ZipFile(name, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as out:
        for part in empty.namelist():
            if part != "xl/worksheets/sheet1.xml":
                out.writestr(part, empty.read(part))
        with out.open("xl/worksheets/sheet1.xml", "w") as sheet:
            sheet.write(b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                        + dimension.encode() + b"<sheetData>")
            for i in range(1, rows + 1):
                sheet.write((f'<row r="{{i}}">' + f"<c><v>{{i}}</v></c>" * 10 + "</row>").encode())
            sheet.write(last.encode() + b"</sheetData></worksheet>")

wrong = '<dimension ref="A1:B2"/>'
workbook("under.xlsx", 100_000, wrong)
workbook("over.xlsx", 100_001, wrong)
workbook("over-no-size.xlsx", 100_001)
# A formatted cell with no value in the last row an Excel sheet can have.
workbook("formatted-to-the-end.xlsx", 3, wrong, '<row r="1048576"><c r="A1048576"/></row>')
"""

# Reads [[address, body or null, authenticated], ...], prints [[status, body], ...].
CLIENT = f"""
import json, sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen
base, calls = json.loads(sys.argv[1])
answers = []
try:
    login = urlopen(base + "login").headers.get_all("Set-Cookie")
except HTTPError as error:
    login = error.headers.get_all("Set-Cookie")
xsrf = next(cookie for cookie in login if cookie.startswith("_xsrf=")).split(";")[0]
for address, body, authenticated in calls:
    headers = {{"Content-Type": "application/json"}}
    if authenticated:
        headers["Authorization"] = "token {TOKEN}"
    else:
        headers |= {{"Cookie": xsrf, "X-XSRFToken": xsrf.partition("=")[2]}}
    data = None if body is None else json.dumps(body).encode()
    try:
        with urlopen(Request(base + address, data, headers), timeout=300) as response:
            answers.append([response.status, response.read().decode("latin-1")])
    except HTTPError as error:
        answers.append([error.code, error.read().decode()])
print(json.dumps(answers))
"""


def ask(session, *calls, authenticated=True):
    """The answers to (address, body) calls, a GET where the body is None."""
    base = f"http://127.0.0.1:8888{session.base_url}"
    run = session.exec("/opt/conda/bin/python", "-c", CLIENT,
                       json.dumps([base, [[address, body, authenticated] for address, body in calls]]))
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def open_table(session, name):
    """What the viewer asks when a file opens: the columns, then the first row."""
    body = {"path": f"tabular/{name}", "limit": 1}
    return ask(session, (PREFIX + "metadata", body), (PREFIX + "data", body))


def server_memory(session, reset=False):
    """The most MB the notebook server has held since the last reset."""
    run = session.exec("/opt/conda/bin/python", "-c", f"""
import psutil, re
pid = next(c.pid for c in psutil.net_connections() if c.laddr and c.laddr.port == 8888 and c.status == "LISTEN")
if {reset}:
    open(f"/proc/{{pid}}/clear_refs", "w").write("5")
print(int(re.search(r"VmHWM:\\s+(\\d+)", open(f"/proc/{{pid}}/status").read())[1]) // 1024)""")
    assert run.returncode == 0, run.stderr
    return int(run.stdout)


@pytest.fixture(scope="module")
def tables(viewer_session):
    run = viewer_session.exec("bash", "-c", PYTHON, input=SEED)
    assert run.returncode == 0, run.stderr
    return viewer_session


class TestJupyterlabTabularViewer(ViewerChecks):
    component = "jupyterlab-tabular-viewer"
    extension = "@stellarshenson/jupyterlab-tabular-data-viewer-extension"

    def test_values(self, tables):
        """Nothing is rounded: not an ID above 2^53, a long decimal, or nanoseconds."""
        [(status, body)] = ask(tables, (PREFIX + "data", {"path": "tabular/values.parquet"}))
        assert status == 200, body
        assert json.loads(body)["data"] == [
            {"__row_index__": 1, "id": "9007199254740993", "price": "12345678901234567.89", "day": "2024-02-29",
             "at": "2024-01-01T10:00:00+10:00", "ns": "2024-01-01T00:00:00.123456789", "city": "Zürich",
             "tags": '["a", "b"]', "units": '[["price", ["AUD"]]]'},
            {"__row_index__": 2, "id": 7, "price": 12.5, "day": "1850-01-01", "at": None, "ns": None, "city": None,
             "tags": None, "units": None},
        ]

    def test_nested_text_in_several_row_groups(self, tables):
        [(status, body)] = ask(tables, (PREFIX + "data", {"path": "tabular/row-groups.parquet"}))
        assert status == 200, body[-500:]
        assert [[json.loads(row[name]) for name in ("list", "struct", "map")] for row in json.loads(body)["data"]] == [
            [[city, "x"], {"city": city, "n": i}, [["city", city]]]
            for i, city in enumerate(["Perth", None, "Zürich", "Perth", "Cairns"])]

    @pytest.mark.parametrize("name, rows", [
        ("under.parquet", 66_000_000), ("under.sqlite", 500_000), ("under-text.sqlite", 268),
        ("under.xlsx", 99_999), ("formatted-to-the-end.xlsx", 2)])
    def test_opens_a_table_just_under_a_limit(self, tables, name, rows):
        metadata, data = open_table(tables, name)
        assert (metadata[0], data[0]) == (200, 200), (metadata[1][:500], data[1][:500])
        assert json.loads(metadata[1])["totalRows"] == json.loads(data[1])["totalRows"] == rows

    @pytest.mark.parametrize("name, limit", [
        ("over.parquet", "512 MB"), ("over.sqlite", "5,000,000 cells"), ("over-text.sqlite", "256 MB"),
        ("over.xlsx", "1,000,000 cells"), ("over-no-size.xlsx", "1,000,000 cells")])
    def test_refuses_a_table_over_a_limit(self, tables, name, limit):
        for status, body in open_table(tables, name):
            assert status == 400 and "too large to preview" in body and limit in body, (status, body[:500])

    def test_opens_the_other_tables_when_the_first_is_too_large(self, tables):
        """The grid draws its tabs from the first answer, and shows the error in the second."""
        metadata, data = open_table(tables, "over-first.sqlite")
        assert metadata[0] == 200 and json.loads(metadata[1])["sheets"] == ["big", "small"], metadata
        assert data[0] == 400 and "too large to preview" in data[1], data
        [(status, body)] = ask(tables, (PREFIX + "data", {"path": "tabular/over-first.sqlite", "sheet": "small"}))
        assert status == 200 and json.loads(body)["data"] == [{"__row_index__": 1, "n": 7}], body

    @pytest.mark.parametrize("name", ["over-first.sqlite", "two-sheets.xlsx"])
    def test_refuses_a_table_the_file_does_not_have(self, tables, name):
        body = {"path": f"tabular/{name}", "sheet": "missing"}
        for status, answer in ask(tables, (PREFIX + "metadata", body), (PREFIX + "data", body)):
            assert status == 400 and "missing" in answer, (status, answer[:500])

    def test_reads_the_rows_it_counted(self, tables):
        """Another program adds a row between the size check and the read."""
        run = tables.exec("/opt/conda/bin/python", "-c", f"""
import sqlite3, sys
sys.path.append("{LIB}")
import scidesktop_tabular_viewer as viewer
viewer.upstream_routes()
import scidesktop_tabular_limits as limits
from jupyterlab_tabular_data_viewer_extension import readers
other = sqlite3.connect("/home/jovyan/tabular/live.sqlite", isolation_level=None)
other.execute("PRAGMA journal_mode=WAL")
other.execute("CREATE TABLE t AS SELECT 1 AS n")
check = limits.check_sqlite
def check_then_add(*args):
    check(*args)
    other.execute("INSERT INTO t VALUES (2)")
limits.check_sqlite = check_then_add
print(*[len(readers._read_sqlite("/home/jovyan/tabular/live.sqlite")) for _ in range(2)])
""")
        assert run.stdout.split() == ["1", "2"], run.stdout + run.stderr

    @pytest.mark.parametrize("name", ["over-text.parquet", "over-long-text.parquet", "over-nested-text.parquet",
                                      "over-row-groups.parquet"])
    def test_refuses_text_that_grows_when_read(self, tables, name):
        """The Parquet file's own sizes do not show it, so the columns are listed
        first. The server never holds much more than the 512 MB it allows."""
        ask(tables, (PREFIX + "data", {"path": "tabular/values.parquet"}))  # loads the readers
        before = server_memory(tables, reset=True)
        _, (status, body) = open_table(tables, name)
        assert status == 400 and "too large to preview" in body, (status, body[:500])
        assert server_memory(tables) - before < 700

    @pytest.mark.parametrize("name", ["broken.parquet", "broken.xlsx", "broken.sqlite"])
    def test_says_a_file_is_broken(self, tables, name):
        for status, body in open_table(tables, name):
            assert status == 400 and json.loads(body)["error"], (status, body[:500])

    def test_exports_times_with_a_zone_to_excel(self, tables):
        [(status, body)] = ask(tables, (PREFIX + "download?path=tabular/values.parquet&format=xlsx", None))
        assert (status, body[:2]) == (200, "PK"), body[:500]

    def test_same_files_as_the_notebook_server(self, tables):
        """A path outside the home opens in neither."""
        for path in ("/tmp/tabular-outside/values.parquet", "../../tmp/tabular-outside/values.parquet"):
            calls = [(PREFIX + name, {"path": path, "columnName": "id"}) for name in POSTS]
            answers = ask(tables, *calls, (PREFIX + f"download?path={path}&format=csv", None))
            assert [status for status, _ in answers] == [404] * 5, answers

    def test_needs_the_login(self, tables):
        """The requests carry a valid XSRF token, so the login is what refuses them."""
        calls = [(PREFIX + name, {"path": "tabular/values.parquet", "columnName": "id"}) for name in POSTS]
        answers = ask(tables, *calls, (PREFIX + "download?path=tabular/values.parquet", None), authenticated=False)
        assert [status for status, _ in answers] == [403] * 5, answers
        assert not any("xsrf" in body.lower() for _, body in answers), answers

    def test_kernels_do_not_see_it(self, viewer_session):
        """The component's packages are on the notebook server's import path only."""
        run = viewer_session.sh("/opt/conda/bin/python -c 'import scidesktop_tabular_viewer'")
        assert "ModuleNotFoundError" in run.stderr, run.stdout + run.stderr

    @pytest.mark.parametrize("options, status, says", [
        (["--tmpfs", "/opt/datascience-env", "--tmpfs", "/opt/omop-env"], 503, "not available in this session"),
        (["-v", f"/dev/null:{LIB}/jupyterlab_tabular_data_viewer_extension/readers.py:ro"], 503, "not available in this session"),
        (["-v", f"/dev/null:{LIB}/scidesktop_tabular_viewer.py:ro"], 404, ""),
    ], ids=["no-kernel", "broken-package", "broken-extension"])
    def test_jupyterlab_starts_without_it(self, new_session, options, status, says):
        """A viewer that cannot be imported costs the viewer, not the session."""
        session = new_session(options=options)
        lab, viewer = ask(session, ("lab", None), (PREFIX + "metadata", {"path": "x.parquet"}))
        assert lab[0] == 200
        assert viewer[0] == status and says in viewer[1], viewer
