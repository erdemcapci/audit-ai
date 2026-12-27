"""Runs the SQL steps. SQLite asks `_authorizer` before every action: a step can only read the tables it was approved
for. It cannot write, open files, change settings or load code. Time, rows and memory are limited."""
from __future__ import annotations

import os
import re
import sqlite3
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from app.features.data_analytics.execution import functions, loading
from app.features.data_analytics.execution.models import Step

STEP_SECONDS = 120
MAX_ROWS = 2_000_000
MAX_STEPS = 12
PREVIEW_ROWS = 100
MEMORY_BYTES = 1024**3
NAME = re.compile(r"^[a-z][a-z0-9_]{0,40}$")
RESULT = "result"
RECORD_ID = "Record ID"
# The same steps on the same files must always give the same result.
CHANGES_EACH_TIME = re.compile(r"'\s*now\s*'|\b(date|time|datetime|julianday|unixepoch)\s*\(\s*\)", re.IGNORECASE)
# clean_id("Order") or clean_name(o."Supplier"): what tables are usually joined on.
CLEANED_COLUMN = re.compile(r"""\b(clean_id|clean_name)\s*\(\s*(?:(?:\w+|"[^"]+")\s*\.\s*)?(\w+|"[^"]+")\s*\)""", re.IGNORECASE)
NOT_ALLOWED = {"load_extension", "random", "randomblob", "zeroblob", "current_date", "current_time", "current_timestamp", "readfile", "writefile", "edit"}
ACTIONS = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}


class StepError(ValueError):
    """A step that cannot be used or did not finish, in words the auditor and the AI can work with."""

    def __init__(self, step: str, message: str):
        super().__init__(message)
        self.step = step


class Cancelled(Exception):
    pass


def _authorizer(known: set[str], allowed: set[str], seen: set[str]):
    def check(action, first, second, _database, _source) -> int:
        if action not in ACTIONS:
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_FUNCTION and str(second).lower() in NOT_ALLOWED:
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_READ:
            name = str(first).lower()
            if name.startswith(("sqlite_", "pragma_")):
                return sqlite3.SQLITE_DENY
            if name in known:  # any other name is a subquery inside the step
                if name not in allowed:
                    return sqlite3.SQLITE_DENY
                seen.add(name)
        return sqlite3.SQLITE_OK
    return check


def _reader(path: Path, stopped: Callable[[], bool]) -> sqlite3.Connection:
    connection = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    connection.execute(f"PRAGMA hard_heap_limit={MEMORY_BYTES}")
    functions.register(connection)
    connection.setconfig(sqlite3.SQLITE_DBCONFIG_DQS_DML, False)  # otherwise a mistyped column silently becomes a text
    connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 10_000_000)
    connection.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, 50_000)
    connection.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
    connection.set_progress_handler(lambda: int(stopped()), 20_000)
    return connection


def _execute(connection: sqlite3.Connection, sql: str, known: set[str], allowed: set[str], seen: set[str]) -> sqlite3.Cursor:
    """Starts a query. SQLite does not ask about every table of a join, so the tables its plan opens are checked as well."""
    connection.set_authorizer(None)
    roots = {root: name.lower() for name, root in connection.execute("SELECT tbl_name, rootpage FROM sqlite_master WHERE rootpage > 0")}  # an index counts as its table
    connection.set_authorizer(_authorizer(known, allowed, seen))
    cursor = connection.execute(f"EXPLAIN {sql}")
    if cursor.description is None or cursor.description[1][0] != "opcode":
        raise sqlite3.OperationalError("not authorized")
    for row in cursor.fetchall():
        if row[1] == "OpenRead" and row[4] == 0:
            name = roots.get(row[3], "")
            if name not in allowed:
                raise sqlite3.OperationalError("not authorized")
            seen.add(name)
    return connection.execute(sql)


def _columns(step: str, cursor: sqlite3.Cursor) -> list[str]:
    if cursor.description is None:
        raise StepError(step, "The step must be one SELECT query.")
    names = [d[0] for d in cursor.description]
    double = {n for n in names if [x.lower() for x in names].count(n.lower()) > 1}
    if double:
        raise StepError(step, f"Two columns of the result have the same name: {', '.join(sorted(double))}. Give each its own name with AS.")
    return names


def _create(connection: sqlite3.Connection, name: str, columns: list[str], first: str = "") -> str:
    names = ([first] if first else []) + columns
    connection.execute(f"CREATE TABLE {loading.quote(name)} ({', '.join(loading.quote(c) for c in names)})")
    return f"INSERT INTO {loading.quote(name)} VALUES ({', '.join('?' * len(names))})"


def check_steps(schema: dict[str, list[loading.Column]], steps: list[Step]) -> list[Step]:
    """Tries the steps on empty tables: no record is read. Returns them with the tables each one really reads."""
    if not steps:
        raise StepError("", "There are no steps.")
    if len(steps) > MAX_STEPS:
        raise StepError("", f"Use at most {MAX_STEPS} steps.")
    known = set(schema)
    checked: list[Step] = []
    with tempfile.TemporaryDirectory(prefix="analysis-") as folder:
        path = Path(folder) / "empty.db"
        writer = sqlite3.connect(path)
        try:
            for name, columns in schema.items():
                loading.create(writer, name, columns)
            writer.commit()
            for step in steps:
                if not NAME.match(step.name) or step.name.startswith(("sqlite_", "pragma_")) or step.name in known or step.name == RESULT:
                    raise StepError(step.name, f"“{step.name}” is not a usable step name. Use a new name in small letters, digits and underscores.")
                if CHANGES_EACH_TIME.search(step.sql):
                    raise StepError(step.name, "The step uses today's date. Use a fixed date, so that the result can be repeated.")
                if wrong := functions.never_equal(step.sql):
                    raise StepError(step.name, f"{wrong[0]}() never returns '{wrong[1]}', so this comparison is wrong for every record. Compare fixed texts with lower(trim(…)).")
                seen: set[str] = set()
                end = time.monotonic() + 10
                reader = _reader(path, lambda: time.monotonic() > end)
                try:
                    columns = _columns(step.name, _execute(reader, step.sql, known, known, seen))
                except (sqlite3.Error, sqlite3.Warning) as exc:
                    raise StepError(step.name, _message(exc)) from exc
                finally:
                    reader.close()
                if not seen:
                    raise StepError(step.name, "The step reads no table.")
                _create(writer, step.name, columns)
                writer.commit()
                known.add(step.name)
                checked.append(step.model_copy(update={"inputs": [n for n in [*schema, *(s.name for s in checked)] if n in seen], "columns": columns}))
        finally:
            writer.close()
    used = {i for s in checked for i in s.inputs}
    loose = [s.name for s in checked[:-1] if s.name not in used]
    if loose:
        raise StepError(loose[0], f"No later step uses “{loose[0]}”. Every step must lead to the last one.")
    return checked


def _message(exc: Exception) -> str:
    text = str(exc)
    if "not authorized" in text or "prohibited" in text:
        return f"The step tries something that is not allowed; it may only read its own tables ({text})."
    if "one statement" in text:
        return "The step must be one SELECT query."
    return text


class Workspace:
    """The database of one run, in a temporary folder that disappears with it."""

    def __init__(self, stopped: Callable[[], bool]):
        self._folder = tempfile.TemporaryDirectory(prefix="analysis-")
        self._path = Path(self._folder.name) / "run.db"
        self._stopped = stopped
        self._writer = sqlite3.connect(self._path)
        self._writer.execute("PRAGMA journal_mode=WAL")
        self._writer.execute("PRAGMA synchronous=OFF")
        functions.register(self._writer)
        self._known: set[str] = set()

    def __enter__(self) -> Workspace:
        return self

    def __exit__(self, *_: object) -> None:
        self._writer.close()
        self._folder.cleanup()

    def load(self, project_id: str, table, name: str, as_text: set[str]) -> loading.Loaded:
        loaded = loading.load(self._writer, project_id, table, name, as_text, self._stopped)
        self._writer.commit()
        self._known.add(name)
        if self._stopped():
            raise Cancelled
        return loaded

    def _index(self, step: Step) -> None:
        """Without an index on the cleaned columns, a join compares every row with every other one."""
        wanted = {(f.lower(), c.strip('"').lower()) for f, c in CLEANED_COLUMN.findall(step.sql)}
        for table in (t for t in step.inputs if t in self._known):
            for (column, *_) in self._writer.execute(f"SELECT * FROM {loading.quote(table)} LIMIT 0").description:
                for function in ("clean_id", "clean_name"):
                    if (function, column.lower()) in wanted:
                        index = loading.quote(f"{table} {function} {column}")
                        self._writer.execute(f"CREATE INDEX IF NOT EXISTS {index} ON {loading.quote(table)} ({function}({loading.quote(column)}))")
        self._writer.commit()

    def run(self, step: Step) -> int:
        """Calculates one step over all records and keeps its rows for the next steps."""
        self._index(step)
        end = time.monotonic() + STEP_SECONDS
        reader = _reader(self._path, lambda: self._stopped() or time.monotonic() > end)
        rows = 0
        try:
            cursor = _execute(reader, step.sql, self._known, set(step.inputs), set())
            insert = _create(self._writer, step.name, _columns(step.name, cursor))
            while batch := cursor.fetchmany(5000):
                rows += len(batch)
                if rows > MAX_ROWS:
                    raise StepError(step.name, f"The step gives more than {MAX_ROWS:,} rows. The tables are probably joined on columns that are not unique.")
                self._writer.executemany(insert, [[v.hex() if isinstance(v, bytes) else v for v in row] for row in batch])
            self._writer.commit()
        except (sqlite3.Error, sqlite3.Warning, MemoryError) as exc:
            if self._stopped():
                raise Cancelled from exc
            if time.monotonic() > end:
                raise StepError(step.name, f"The step took longer than {STEP_SECONDS} seconds and was stopped.") from exc
            raise StepError(step.name, _message(exc) or "The step needs too much memory.") from exc
        finally:
            reader.close()
        self._known.add(step.name)
        return rows

    def save(self, steps: list[Step], path: Path, table_id: str) -> None:
        """Keeps the whole result, with an id per record, and the first rows of the steps before it."""
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.unlink(missing_ok=True)
        target = sqlite3.connect(temporary)
        try:
            for step in steps[:-1]:
                insert = _create(target, step.name, step.columns)
                target.executemany(insert, self._writer.execute(f"SELECT * FROM {loading.quote(step.name)} ORDER BY rowid LIMIT {PREVIEW_ROWS}"))
            last = steps[-1]
            insert = _create(target, RESULT, last.columns, RECORD_ID if RECORD_ID not in last.columns else "Result record ID")
            target.executemany(insert, ((f"{table_id}-{i:07d}", *row) for i, row in
                                        enumerate(self._writer.execute(f"SELECT * FROM {loading.quote(last.name)} ORDER BY rowid"), start=1)))
            target.commit()
        finally:
            target.close()
        os.replace(temporary, path)


def read_rows(path: Path, table: str, offset: int = 0, limit: int = -1):
    """Column names, number of saved rows and the rows of a saved table. The caller only passes names of the run's steps."""
    connection = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    try:
        total = connection.execute(f"SELECT count(*) FROM {loading.quote(table)}").fetchone()[0]
        cursor = connection.execute(f"SELECT * FROM {loading.quote(table)} ORDER BY rowid LIMIT ? OFFSET ?", (limit, offset))
        return [d[0] for d in cursor.description], total, cursor.fetchall()
    finally:
        connection.close()
