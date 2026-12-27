"""Reads a stored CSV into SQLite. Numbers and dates get one form, so that SQL can compare them; identifiers stay text.
A value that cannot be read counts as blank, and the auditor is told how many there are."""
from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from app.features.data_analytics import tables
from app.features.data_analytics.links import COMPACT_DATE, IDENTIFIERS, MEASURES, words
from app.features.data_analytics.models import TableVersion

ROW = "source_row"  # the row in the file, counted without the header
NUMBER = {
    ".": re.compile(r"^[-+]?(\d{1,3}([,' ]\d{3})+|\d+)?(\.\d+)?-?$"),
    ",": re.compile(r"^[-+]?(\d{1,3}([.' ]\d{3})+|\d+)?(,\d+)?-?$"),
}
DATE = re.compile(r"^(\d{1,4})([-/.])(\d{1,2})\2(\d{1,4})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?.*)?$")
LEADING_ZERO = re.compile(r"^0\d+$")


@dataclass
class Column:
    name: str  # in the file
    sql: str  # in the database
    type: str  # text, number or date
    decimal: str = "."
    day_first: bool = True
    compact: bool = False
    note: str = ""
    unreadable: int = 0
    example: str = ""

    def read(self, raw: str):
        value = raw.strip()
        if not value:
            return None
        if self.type == "text":
            return value
        result = (number(value, self.decimal) if self.type == "number" else day(value, self.day_first, self.compact))
        if result is None:
            self.unreadable += 1
            self.example = self.example or value[:40]
        return result


@dataclass
class Loaded:
    columns: list[Column]
    rows: int = 0
    notes: list[str] = field(default_factory=list)


def number(value: str, decimal: str) -> int | float | None:
    if not NUMBER[decimal].match(value) or not any(c.isdigit() for c in value):
        return None
    negative = value.startswith("-") or value.endswith("-")
    digits = re.sub(r"[-+' ]", "", value).replace("," if decimal == "." else ".", "").replace(",", ".")
    result = float(digits) if "." in digits else int(digits)
    if isinstance(result, int) and result > 2**62:
        result = float(result)
    return -result if negative else result


def day(value: str, day_first: bool, compact: bool = False) -> str | None:
    """ISO form, so that text order is date order."""
    try:
        if compact:
            return datetime.strptime(value, "%Y%m%d").strftime("%Y-%m-%d")
        match = DATE.match(value)
        if not match:
            return None
        a, _, b, c, hour, minute, second = match.groups()
        if len(a) == 4:
            year, month, date = int(a), int(b), int(c)
        else:
            date, month = (int(a), int(b)) if day_first else (int(b), int(a))
            year = int(c) + (2000 if len(c) <= 2 else 0)
        moment = datetime(year, month, date, int(hour or 0), int(minute or 0), int(second or 0))
    except ValueError:
        return None
    return moment.strftime("%Y-%m-%d %H:%M:%S" if hour else "%Y-%m-%d")


def sql_names(headers: list[str]) -> list[str]:
    """SQLite does not tell upper from lower case, so names that differ only there get a number."""
    seen = {ROW}
    names = []
    for header in headers:
        name, n = header, 2
        while name.lower() in seen:
            name, n = f"{header} ({n})", n + 1
        seen.add(name.lower())
        names.append(name)
    return names


def quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _filled_rows(project_id: str, table: TableVersion):
    width = len(table.columns)
    for row in tables.rows(project_id, table.id):
        if any(cell.strip() for cell in row):
            yield (row + [""] * width)[:width]


def read_columns(project_id: str, table: TableVersion, as_text: set[str]) -> list[Column]:
    """How each column is read. Join keys, identifiers and anything with leading zeros stay as text."""
    columns = [Column(name=c.name, sql=s, type="text" if c.type == "empty" else c.type) for c, s in zip(table.columns, sql_names([c.name for c in table.columns]))]
    open_ = {i for i, c in enumerate(columns) if c.type != "text" and c.name not in as_text}
    for i, c in enumerate(columns):
        c.type = c.type if i in open_ else "text"
    zeros: set[int] = set()
    not_compact: set[int] = set()
    decimal = {i: {".": 0, ",": 0, "?": 0} for i in open_}
    order = {i: {"day": 0, "month": 0, "?": 0} for i in open_}
    for row in _filled_rows(project_id, table):
        for i in open_:
            value = row[i].strip()
            if not value:
                continue
            if columns[i].type == "date":
                match = DATE.match(value)
                if match and len(match[1]) < 4:
                    first, second = int(match[1]), int(match[3])
                    order[i]["day" if first > 12 else "month" if second > 12 else "?"] += first != second
                continue
            if LEADING_ZERO.match(value):
                zeros.add(i)
            if not COMPACT_DATE.match(value):
                not_compact.add(i)
            marks = [c for c in value if c in ".,"]
            if len(set(marks)) == 2:
                decimal[i][marks[-1]] += 1
            elif len(marks) > 1:
                decimal[i]["," if marks[0] == "." else "."] += 1
            elif marks:
                decimal[i]["?" if len(value.rsplit(marks[0], 1)[1].rstrip("-")) == 3 else marks[0]] += 1
    for i in open_:
        c = columns[i]
        parts = set(words(c.name))
        if c.type == "date":
            c.day_first = order[i]["day"] >= order[i]["month"]
            if order[i]["?"] and not order[i]["day"] and not order[i]["month"]:
                c.note = f"The dates in “{c.name}” were read as day/month/year. No value shows whether that is right."
        elif i not in not_compact:
            c.type, c.compact = "date", True
        elif i in zeros or (parts & IDENTIFIERS and not parts & MEASURES):
            c.type = "text"
        else:
            c.decimal = "," if decimal[i][","] > decimal[i]["."] else "."
            if decimal[i]["?"] and not decimal[i][","] and not decimal[i]["."]:
                c.note = f"In “{c.name}” a point was read as the decimal sign and a comma as the thousands sign. No value shows whether that is right."
    return columns


def create(connection: sqlite3.Connection, name: str, columns: list[Column]) -> None:
    # No column type: SQLite then keeps every value exactly as it was read.
    connection.execute(f"CREATE TABLE {quote(name)} ({', '.join([ROW, *(quote(c.sql) for c in columns)])})")


def load(connection: sqlite3.Connection, project_id: str, table: TableVersion, name: str, as_text: set[str],
         stopped: Callable[[], bool] = lambda: False) -> Loaded:
    loaded = Loaded(columns=read_columns(project_id, table, as_text))
    create(connection, name, loaded.columns)
    insert = f"INSERT INTO {quote(name)} VALUES ({', '.join('?' * (len(loaded.columns) + 1))})"
    batch: list[tuple] = []
    for row in _filled_rows(project_id, table):
        loaded.rows += 1
        batch.append((loaded.rows, *(c.read(v) for c, v in zip(loaded.columns, row))))
        if len(batch) == 5000:
            connection.executemany(insert, batch)
            batch.clear()
            if stopped():
                break
    connection.executemany(insert, batch)
    for c in loaded.columns:
        if c.unreadable:
            loaded.notes.append(f"{c.unreadable:,} value{'s' if c.unreadable > 1 else ''} in “{c.name}” could not be read as a {c.type} "
                                f"(for example “{c.example}”) and count as blank.")
        if c.note:
            loaded.notes.append(c.note)
    return loaded
