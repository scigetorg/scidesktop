#!/usr/bin/env python3
"""Limit the size of the tables the tabular viewer reads, and fix two of its
answers.

    patch_tabular_viewer.py <folder the viewer is installed in>

Version 1.8.10 reads a table of any size into the notebook server's memory. The
limits are in scidesktop_tabular_limits.py; this puts the calls in. It also

- lists the sheets of a workbook, or the tables of a database, when the one
  asked for is too large: the grid showed no tabs, so the others could not be opened;
- raises the read cache to the largest table the viewer opens, or every page of
  a larger one would read the file again;
- writes times with a time zone to .xlsx as text, as the grid shows them: Excel
  has no time zones, and the export answered 500;
- sends a decimal that a floating-point number cannot hold as text, where the
  grid showed it rounded.

The build stops if upstream changes the lines this replaces.
"""
import sys
from pathlib import Path

NOTICE = "# Modified by scidesktop (patch_tabular_viewer.py).\n"

READ_SHEET = """\
                    table = read_as_arrow_table(
                        str(abs_path), sheet or (sheets[0] if sheets else None)
                    )
"""
READ_SHEET_OR_NONE = """\
                    try:
                        table = read_as_arrow_table(
                            str(abs_path), sheet or (sheets[0] if sheets else None)
                        )
                    except limits.TooLarge:
                        if len(sheets) < 2:
                            raise
                        # The grid needs this answer to draw the tabs. It asks
                        # for the rows next, and that answer says what is wrong.
                        table = pa.table({})
"""

READ_PARQUET = """\
        table = pq.read_table(file_path)
        for index, field in enumerate(table.schema):
            served = _served_type(field.type)
            if served == field.type:
                continue
            column = table.column(index)
            if pa.types.is_nested(field.type):
                # arrow has no cast from a nested type to string
                values = column.to_pylist()
                column = pa.array(
                    [None if v is None else _json_text(v) for v in values], pa.string()
                )
            else:
                column = column.cast(served)
            table = table.set_column(index, field.name, column)
        return table
"""


def edit(path, *edits, notice=NOTICE):
    text = path.read_text(encoding="utf-8")
    for old, new, count in edits:
        if text.count(old) != count:
            raise SystemExit(f"patch_tabular_viewer: expected {old!r} {count} time(s) in {path}, "
                             f"found {text.count(old)}")
        text = text.replace(old, new)
    path.write_text(notice + text, encoding="utf-8")


def main(lib):
    static = lib / "share/jupyter/labextensions/@stellarshenson/jupyterlab-tabular-data-viewer-extension/static"
    grids = [path for path in static.glob("*.js") if "_showError(e){" in path.read_text(encoding="utf-8")]
    if len(grids) != 1:
        raise SystemExit(f"patch_tabular_viewer: expected one file that draws the grid in {static}, found {grids}")
    # With no columns the grid is 60 pixels wide, and so was the error in it.
    edit(grids[0], ("_showError(e){", '_showError(e){this._columns.length||(this._colgroup.innerHTML="",'
                    'this._table.style.width="100%");', 1), notice="")
    package = lib / "jupyterlab_tabular_data_viewer_extension"
    edit(package / "readers.py",
         ("import openpyxl\n", "import scidesktop_tabular_limits as limits\n", 1),
         ("openpyxl.load_workbook(", "limits.open_xlsx(", 2),
         ("rows = [row for row in worksheet.iter_rows(values_only=True)]",
          "rows = limits.xlsx_rows(worksheet.iter_rows(values_only=True))", 1),
         ("        # typeof() answers from the value's storage class without reading the\n",
          "        limits.check_sqlite(conn, ident, [_quote_ident(column) for column in columns])\n"
          "        # typeof() answers from the value's storage class without reading the\n", 1),
         ("_CACHE_MAX_BYTES = 256 * 1024 * 1024\n", "_CACHE_MAX_BYTES = limits.MAX_BYTES\n", 1),
         (READ_PARQUET, "        return limits.read_parquet(file_path, _served_type, _json_text)\n", 1),
         ("    source = _delimited_source(file_path, delimiter)\n",
          "    limits.check_text_file(file_path)\n    source = _delimited_source(file_path, delimiter)\n", 1))
    edit(package / "routes.py",
         ("import pyarrow as pa\n", "import pyarrow as pa\nimport scidesktop_tabular_limits as limits\n", 1),
         ("                    parquet_file = pq.ParquetFile(str(abs_path))\n",
          "                    parquet_file = pq.ParquetFile(str(abs_path))\n"
          "                    limits.check_parquet(parquet_file)\n", 1),
         (READ_SHEET, READ_SHEET_OR_NONE, 1),
         ("        return float(value)\n    elif isinstance(value, bytes):\n",
          "        return float(value) if Decimal(repr(float(value))) == value else str(value)\n"
          "    elif isinstance(value, bytes):\n", 1),
         ('        elif output_format in ("csv", "tsv") and pa.types.is_duration(field.type):\n',
          '        elif output_format == "excel" and pa.types.is_timestamp(field.type) and field.type.tz:\n'
          "            column = column_as_text(table.column(index))\n"
          '        elif output_format in ("csv", "tsv") and pa.types.is_duration(field.type):\n', 1))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
