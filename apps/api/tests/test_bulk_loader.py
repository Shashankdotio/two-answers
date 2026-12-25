"""load_tables_bulk must behave exactly like the original executemany loader."""

import duckdb
import pytest

from app.dataset_loader import (
    DatasetValidationError,
    load_tables,
    load_tables_bulk,
    parse_csv_table,
    quote_identifier,
)

CASES = {
    "ints": "a,b\n1,2\n3,4\n",
    "nulls": "a,b\n1,\n,2\n,\n",
    "quotes": 'a,b\n"he said ""hi""",x\n"a,b",y\n',
    "newline in field": 'a,b\n"line1\nline2",1\n"cr\r\nlf",2\n',
    "unicode": "a,b\nñandú,1\n日本語,2\n😀,3\n",
    "surrounding spaces": "a,b\n  lead,1\ntrail  ,2\n",
    "null-like words": "a,b\nNULL,1\nnull,2\nNone,3\n",
    "backslashes": "a,b\nx\\y,1\n\\N,2\n",
    "decimals": "a,b\n1.50,2\n-0.25,3\n.5,4\n5.,5\n",
    "scientific": "a,b\n1E3,1\n2.5e-2,2\n",
    "plus sign": "a,b\n+5,1\n+1.5,2\n",
    "leading zeros": "a,b\n007,1\n0010,2\n",
    "padded numbers": "a,b\n 5,1\n6 ,2\n",
    "underscore number": "a,b\n1_0,1\n",
    "int64 bounds": "a,b\n9223372036854775807,1\n-9223372036854775808,2\n",
    "beyond int64": "a,b\n9223372036854775808,1\n",
    "numeric-looking text": "a,b\nabc,1\n123abc,2\n",
    "comment-like": "a,b\n#x,1\n--y,2\n",
    "header only": "a,b\n",
    "leading BOM in first cell": "a,b\n\ufeffx,1\n",
    "very long text": "a,b\n" + "x" * 100_000 + ",1\n",
    "stray quote": 'a,b\nab"c,1\n',
    "empty text column": "a,b\n,1\n,2\n",
    "mixed text and blanks": "a,b,c\nx,,3\n,y,\nz,w,5\n",
}


def snapshot(loader, table, workdir):
    connection = duckdb.connect(":memory:")
    try:
        loader(connection, [table], workdir) if loader is load_tables_bulk else loader(connection, [table])
        name = quote_identifier(table.name)
        rows = connection.execute(f"SELECT * FROM {name} ORDER BY ALL").fetchall()
        types = connection.execute(f"DESCRIBE {name}").fetchall()
        return rows, [(column[0], column[1]) for column in types]
    except duckdb.Error as exc:
        return ("duckdb error", type(exc).__name__)
    finally:
        connection.close()


@pytest.mark.parametrize("name", sorted(CASES))
def test_bulk_loader_matches_executemany_loader(name, tmp_path) -> None:
    try:
        table = parse_csv_table("t", CASES[name], "tables[0]")
    except DatasetValidationError:
        pytest.skip("rejected by the CSV validator before loading")
    assert snapshot(load_tables_bulk, table, str(tmp_path)) == snapshot(load_tables, table, None)


def test_bulk_loader_handles_many_tables_and_removes_its_csv_files(tmp_path) -> None:
    tables = [parse_csv_table(f"t{i}", "a,b\n1,x\n2,y\n", f"tables[{i}]") for i in range(5)]
    connection = duckdb.connect(":memory:")
    load_tables_bulk(connection, tables, str(tmp_path))
    for i in range(5):
        assert connection.execute(f"SELECT count(*) FROM t{i}").fetchone() == (2,)
    assert list((tmp_path / "load").iterdir()) == []
