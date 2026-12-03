"""
Where legacy rows come from: the legacy MySQL database, a dump of it (`mysqldump --xml`, for the shadow site's
nightly copy, spec 08 §8.3), or (in tests) plain Python lists.

All three give the importer the same thing: for a table name, an iterable of rows as dicts keyed by column name, with
the same Python types the MySQL driver gives (int, Decimal, datetime, ...).
"""

import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from xml.etree import ElementTree

import environ


class ListSource:
    """Rows held in memory: {"users": [{...}, ...], ...}. Used by the tests."""

    def __init__(self, tables: dict):
        self.tables = tables

    def rows(self, table: str, order_by: str = "id"):
        return iter(sorted(self.tables.get(table, []), key=lambda row: row.get(order_by) or 0))

    def count(self, table: str) -> int:
        return len(self.tables.get(table, []))


class MySQLSource:
    """The legacy database, read-only. `url` looks like mysql://user:password@127.0.0.1:3306/bbms."""

    def __init__(self, url: str):
        import pymysql  # only needed when importing, so imported here

        config = environ.Env.db_url_config(url)
        self._pymysql = pymysql
        self.connection = pymysql.connect(
            host=config.get("HOST") or "127.0.0.1",
            port=int(config.get("PORT") or 3306),
            user=config["USER"],
            password=config.get("PASSWORD") or "",
            database=config["NAME"],
            charset="utf8mb4",
        )
        with self.connection.cursor() as cursor:
            # Never write to the legacy database, even if the user given is allowed to (use a read-only user anyway).
            cursor.execute("SET SESSION TRANSACTION READ ONLY")
            # Times are stored in UTC (the legacy app's timezone); keep them as naive values and let the importer
            # attach UTC. Zero dates ('0000-00-00') come back as strings, which the importer treats as empty.
            cursor.execute("SET time_zone = '+00:00'")

    def rows(self, table: str, order_by: str = "id"):
        # A server-side cursor streams big tables (the access log) instead of loading them all at once.
        with self.connection.cursor(self._pymysql.cursors.SSDictCursor) as cursor:
            cursor.execute(f"SELECT * FROM `{table}` ORDER BY `{order_by}`")
            yield from cursor

    def count(self, table: str) -> int:
        with self.connection.cursor() as cursor:
            cursor.execute(f"SELECT COUNT(*) FROM `{table}`")
            return cursor.fetchone()[0]


NIL = "{http://www.w3.org/2001/XMLSchema-instance}nil"


def _converter(mysql_type: str):
    """How to turn a column's text from the dump into the value the MySQL driver (pymysql) would give."""
    base = re.match(r"[a-z]+", mysql_type.lower()).group(0)
    if base in ("tinyint", "smallint", "mediumint", "int", "integer", "bigint", "year"):
        return int
    if base in ("decimal", "numeric"):
        return Decimal
    if base in ("float", "double", "real"):
        return float
    if base in ("datetime", "timestamp"):
        return _datetime
    if base == "date":
        return _date
    if base == "time":
        return _time
    if base in ("blob", "tinyblob", "mediumblob", "longblob", "binary", "varbinary", "bit"):
        return lambda text: text.encode()
    return str


def _datetime(text):
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return text  # a zero date ('0000-00-00 00:00:00'): pymysql gives the string too, which the importer ignores


def _date(text):
    try:
        return date.fromisoformat(text)
    except ValueError:
        return text


def _time(text):
    sign = -1 if text.startswith("-") else 1
    hours, minutes, seconds = text.lstrip("-").split(":")
    return sign * timedelta(hours=int(hours), minutes=int(minutes), seconds=float(seconds))


class XmlDumpSource:
    """
    A dump of the legacy database made with `mysqldump --xml --single-transaction --order-by-primary` (times in UTC,
    mysqldump's default). The file is read as a stream: each row is dropped as soon as it has been read, so memory
    stays small however big the door log grows.
    """

    def __init__(self, path):
        self.path = str(path)
        self.types = {}  # table -> {column: converter}
        try:
            for _event, element, _container in self._elements():
                if element.tag == "table_structure":
                    self.types[element.get("name")] = {
                        field.get("Field"): _converter(field.get("Type")) for field in element.iter("field")
                    }
        except ElementTree.ParseError as error:
            raise ValueError(f"{self.path} isn't a mysqldump --xml file ({error})") from error
        if not self.types:
            raise ValueError(f"{self.path} isn't a mysqldump --xml file (no tables in it)")

    def _elements(self):
        """
        Every finished table_structure, table_data and row element, with the table it belongs to (for a row). Each is
        removed from the tree once the caller has looked at it, so nothing builds up.
        """
        parents = []
        for event, element in ElementTree.iterparse(self.path, events=("start", "end")):
            if event == "start":
                parents.append(element)
                continue
            parents.pop()
            if element.tag in ("table_structure", "table_data", "row"):
                table = parents[-1].get("name") if element.tag == "row" and parents else None
                yield event, element, table
                if parents:
                    parents[-1].remove(element)

    def _table(self, table):
        if table not in self.types:
            raise KeyError(f"The dump has no table {table!r}")
        convert = self.types[table]
        seen = False
        for _event, element, row_table in self._elements():
            if element.tag == "row" and row_table == table:
                seen = True
                row = {}
                for field in element.iter("field"):
                    name = field.get("name")
                    row[name] = None if field.get(NIL) == "true" else convert.get(name, str)(field.text or "")
                yield row
            elif element.tag == "table_data" and element.get("name") == table:
                return
            elif seen:
                return

    def rows(self, table: str, order_by: str = "id"):
        if order_by == "id":
            yield from self._table(table)  # the dump is in primary key order (--order-by-primary)
        else:
            yield from sorted(self._table(table), key=lambda row: row.get(order_by) or 0)

    def count(self, table: str) -> int:
        return sum(1 for _ in self._table(table))
