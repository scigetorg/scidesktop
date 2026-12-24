"""The size limits of the tabular viewer. patch_tabular_viewer.py puts the calls
into upstream's readers.

The viewer reads a whole table into the notebook server's memory, so a file
that is too large could end the session. Each limit is checked before, or
while, the table is read. The viewer shows a ValueError such as TooLarge in the
file's tab.
"""
import os
import zipfile

import openpyxl
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

MAX_BYTES = 512 * 1024**2
# Reading these holds a table's text about three times over.
MAX_SQLITE_XLSX_BYTES = 256 * 1024**2
MAX_SQLITE_CELLS = 5_000_000
MAX_XLSX_CELLS = 1_000_000
XLSX_ROWS = 1_048_576
PARQUET_BATCH_ROWS = 65_536
PARQUET_PIECE_BYTES = 16 * 1024**2


class TooLarge(ValueError):
    pass


def too_large(what):
    return TooLarge(f"This table is too large to preview: it has {what}. "
                    "Read it in a notebook instead, for example with DuckDB or Polars.")


def check_bytes(size, limit=MAX_BYTES):
    if size > limit:
        raise too_large(f"over {limit // 1024**2} MB of data")


def check_text_file(path):
    check_bytes(os.path.getsize(path))


def check_parquet(file):
    """Refuse from the footer alone: the least the table can take in memory is
    its fixed-width columns, and its text as the file holds it, uncompressed."""
    size = 0
    for field in file.schema_arrow:
        try:
            size += file.metadata.num_rows * field.type.bit_width // 8
        except ValueError:  # text, lists and other types without a fixed width
            pass
    for group in map(file.metadata.row_group, range(file.metadata.num_row_groups)):
        for column in map(group.column, range(group.num_columns)):
            if column.physical_type == "BYTE_ARRAY":
                size += column.total_uncompressed_size
    check_bytes(size)


def text_columns(metadata):
    columns = map(metadata.schema.column, range(metadata.num_columns))
    return [c.path for c in columns if c.physical_type == "BYTE_ARRAY" and c.logical_type.type != "DECIMAL"]


def decoded_size(array):
    """The bytes a column takes once each row has its own copy of its text."""
    if pa.types.is_dictionary(array.type):
        return pc.sum(pc.binary_length(array.dictionary).take(array.indices)).as_py() or 0
    if pa.types.is_map(array.type):
        first, last = array.offsets[0].as_py(), array.offsets[-1].as_py()
        return sum(decoded_size(part.slice(first, last - first)) for part in (array.keys, array.items))
    if pa.types.is_struct(array.type):
        return sum(map(decoded_size, array.flatten()))
    if pa.types.is_nested(array.type):
        return decoded_size(array.flatten())
    return array.nbytes


def read_parquet(path, served_type, json_text):
    """The table as upstream serves it, converted and counted batch by batch.

    A file holds a text that repeats only once, and pyarrow would copy it into
    every row of a batch before anything could be counted. Read as dictionaries,
    text stays as the file holds it until its size is checked. Each row group has
    its own dictionary, and pyarrow cannot put two into one batch of nested text,
    so no batch spans row groups."""
    def served(table):
        for index, field in enumerate(table.schema):
            column = table.column(index)
            if pa.types.is_nested(field.type):
                column = pa.array([None if v is None else json_text(v) for v in column.to_pylist()], pa.string())
            elif served_type(field.type) != field.type:
                column = column.cast(served_type(field.type))
            else:
                continue
            table = table.set_column(index, field.name, column)
        return table

    with pq.ParquetFile(path, read_dictionary=text_columns(pq.read_metadata(path))) as file:
        check_parquet(file)
        schema = pq.read_schema(path)
        tables, size = [served(schema.empty_table())], 0
        try:
            for group in range(file.num_row_groups):
                for batch in file.iter_batches(PARQUET_BATCH_ROWS, row_groups=[group]):
                    decoded = sum(map(decoded_size, batch.columns))
                    check_bytes(size + decoded)
                    # A piece at a time: nested rows take several times their size while they become text.
                    rows = max(1, batch.num_rows * PARQUET_PIECE_BYTES // max(decoded, PARQUET_PIECE_BYTES))
                    for start in range(0, batch.num_rows, rows):
                        piece = pa.Table.from_batches([batch.slice(start, rows)])
                        tables.append(served(piece.cast(schema)))
                        size += tables[-1].nbytes
                        if rows < batch.num_rows:
                            # Or the copies each piece leaves behind add up to hundreds of MB.
                            pa.default_memory_pool().release_unused()
                        check_bytes(size)
        except ValueError:
            # Without this the server keeps what a refused table took.
            tables.clear()
            pa.default_memory_pool().release_unused()
            raise
    return pa.concat_tables(tables)


def check_sqlite(connection, table, columns):
    """`table` and `columns` are quoted SQL names."""
    # The viewer reads the table in the same transaction, so it reads the rows
    # counted here and none that another program adds meanwhile.
    connection.execute("BEGIN")
    rows = MAX_SQLITE_CELLS // len(columns)
    (found,) = connection.execute(f"SELECT count(*) FROM (SELECT 1 FROM {table} LIMIT {rows + 1})").fetchone()
    if found > rows:
        raise too_large(f"over {MAX_SQLITE_CELLS:,} cells")
    # The viewer shows a BLOB's size and never reads its bytes.
    text = " + ".join(f"CASE typeof({c}) WHEN 'text' THEN octet_length({c}) ELSE 8 END" for c in columns)
    check_bytes(connection.execute(f"SELECT total({text}) FROM {table}").fetchone()[0], MAX_SQLITE_XLSX_BYTES)


def open_xlsx(handle, **options):
    """openpyxl's load_workbook, which reads all but the worksheets at once."""
    try:
        with zipfile.ZipFile(handle) as archive:
            check_bytes(sum(part.file_size for part in archive.infolist()
                            if part.filename.endswith(".xml") and not part.filename.startswith("xl/worksheets/")),
                        MAX_SQLITE_XLSX_BYTES)
        return openpyxl.load_workbook(handle, **options)
    except (zipfile.BadZipFile, KeyError) as e:
        raise ValueError(f"Not a readable .xlsx workbook: {e}") from e


def xlsx_rows(rows):
    """The sheet's rows up to the last that holds a value, counted as they are
    read: the size a sheet declares can be missing or wrong."""
    kept, blank, width, size = [], 0, 0, 0
    for number, row in enumerate(rows, 1):
        if number > XLSX_ROWS:
            raise too_large(f"over {XLSX_ROWS:,} rows")
        if kept and all(value is None for value in row):
            blank += 1
            continue
        kept += [()] * blank + [row]
        blank = 0
        width = max(width, len(row))
        size += sum(len(value) for value in row if isinstance(value, str))
        if len(kept) * width > MAX_XLSX_CELLS:
            raise too_large(f"over {MAX_XLSX_CELLS:,} cells")
        check_bytes(size, MAX_SQLITE_XLSX_BYTES)
    return kept
