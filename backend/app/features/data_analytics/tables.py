"""The table library. The only module of this feature that touches Data Quality: it shares its file
storage (one copy per content) and lists the files of saved runs. It never reads run results or scores."""
from __future__ import annotations

import csv
import gzip
import io
import re
from collections import Counter
from pathlib import Path

from app.features.data_analytics import store
from app.features.data_analytics.models import ColumnInfo, LibraryTable, TableVersion
from app.features.data_quality.samples import SAMPLE_FILE_HASHES, SAMPLE_MAX_BYTES
from app.features.data_quality.store import data_quality_store
from app.store.project_store import project_store
from app.time_utils import utc_now

TABLE_ID = re.compile(r"^[a-f0-9]{64}$")
PROFILE_ROWS = 50_000
DISTINCT_CAP = 10_000
EXAMPLE_LENGTH = 40
NUMBER = re.compile(r"^[-+]?(\d{1,3}([.,' ]\d{3})*|\d+)([.,]\d+)?$")
DATE = re.compile(r"^(\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4})([ T]\d{1,2}:\d{2}(:\d{2})?)?$")


def check_id(table_id: str) -> None:
    if not TABLE_ID.match(table_id):
        raise ValueError("Invalid table id.")


def _registry_path(project_id: str) -> Path:
    return project_store.project_dir(project_id) / "data_analytics" / "tables.json"


def _registry(project_id: str) -> dict[str, TableVersion]:
    raw = project_store.file_store.read_json(_registry_path(project_id), [])
    return {t["id"]: TableVersion.model_validate(t) for t in raw}


def _save_registry(project_id: str, tables: dict[str, TableVersion]) -> None:
    project_store.file_store.write_json(_registry_path(project_id), [t.model_dump() for t in tables.values()])


def is_stored(project_id: str, table_id: str) -> bool:
    try:
        data_quality_store.file_path(project_id, table_id)
        return True
    except FileNotFoundError:
        return False


def library(project_id: str) -> list[LibraryTable]:
    """Tables added here plus the files of saved data quality runs, one entry per content."""
    entries: dict[str, LibraryTable] = {}
    registry = _registry(project_id)
    for table in (t for t in registry.values() if not t.removed):
        entries[table.id] = LibraryTable(id=table.id, name=table.name, rows=table.rows, column_count=len(table.columns),
                                         stored=is_stored(project_id, table.id), added_at=table.added_at)
    for run in data_quality_store.list_runs(project_id):
        source = run.source
        if source.content_hash and source.stored and source.content_hash not in entries and not (source.content_hash in registry and registry[source.content_hash].removed):
            entries[source.content_hash] = LibraryTable(id=source.content_hash, name=source.name, rows=source.rows,
                                                        column_count=len(source.headers), added_at=run.created_at)
    return sorted(entries.values(), key=lambda t: t.added_at, reverse=True)


def get_tables(project_id: str, table_ids: list[str]) -> dict[str, TableVersion]:
    registry = _registry(project_id)
    return {table_id: registry[table_id] for table_id in table_ids if table_id in registry}


def register(project_id: str, table_ids: list[str]) -> list[TableVersion]:
    """Makes sure each selected table has a column profile here; the profile is kept even if the file goes later."""
    registry = _registry(project_id)
    names = {t.id: t.name for t in library(project_id)}
    changed = False
    for table_id in table_ids:
        check_id(table_id)
        if table_id in registry and not registry[table_id].removed:
            continue
        if table_id not in names:
            raise FileNotFoundError("This table is not in the project's library.")
        with gzip.open(data_quality_store.file_path(project_id, table_id), "rb") as handle:
            registry[table_id] = profile(handle, table_id, names[table_id])
        changed = True
    if changed:
        _save_registry(project_id, registry)
    return [registry[table_id] for table_id in table_ids]


def upload(project_id: str, compressed: bytes, name: str, restricted: bool) -> TableVersion:
    """Stores a gzip-compressed CSV in the shared file storage and adds it to the library."""
    clean_name = (name or "table.csv").strip()[:200] or "table.csv"
    if restricted:
        stored = data_quality_store.store_file(project_id, compressed, allowed_hashes=SAMPLE_FILE_HASHES, max_bytes=SAMPLE_MAX_BYTES)
    else:
        stored = data_quality_store.store_file(project_id, compressed)
    registry = _registry(project_id)
    if stored.content_hash not in registry or registry[stored.content_hash].removed:
        with gzip.open(data_quality_store.file_path(project_id, stored.content_hash), "rb") as handle:
            registry[stored.content_hash] = profile(handle, stored.content_hash, clean_name)
        _save_registry(project_id, registry)
    return registry[stored.content_hash]


def remove(project_id: str, table_id: str) -> None:
    """Takes a table out of this project. Its file goes too, unless a data quality run still shows it."""
    if table_id not in {t.id for t in library(project_id)}:
        raise FileNotFoundError("This table is not in the project's library.")
    if any(table_id in {t["id"] for t in h.tables} | {r.table for k in h.links for r in (k.left, k.right)} for h in store.handoffs(project_id)):
        raise ValueError("A check in Analysis Execution uses this table, so it cannot be removed.")
    register(project_id, [table_id])
    registry = _registry(project_id)
    registry[table_id].removed = True
    _save_registry(project_id, registry)
    data_quality_store.remove_file_if_unused(project_id, table_id)


def file_path(project_id: str, table_id: str) -> Path:
    check_id(table_id)
    return data_quality_store.file_path(project_id, table_id)


def _headers(raw: list[str]) -> list[str]:
    seen: Counter[str] = Counter()
    headers = []
    for index, value in enumerate(raw):
        name = value.strip() or f"Column {index + 1}"
        seen[name] += 1
        headers.append(name if seen[name] == 1 else f"{name} ({seen[name]})")
    return headers


def _kind(values: Counter[str], filled: int) -> str:
    if not filled:
        return "empty"
    sample = list(values.elements())[:2000] if sum(values.values()) <= 2000 else [v for v, _ in values.most_common(2000)]
    if sum(bool(NUMBER.match(v)) for v in sample) >= 0.9 * len(sample):
        return "number"
    if sum(bool(DATE.match(v)) for v in sample) >= 0.9 * len(sample):
        return "date"
    return "text"


def _reader(handle):
    text = io.TextIOWrapper(handle, encoding="utf-8-sig", errors="replace", newline="")
    head = text.read(65536)
    try:
        dialect = csv.Sniffer().sniff(head, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = ","
    return csv.reader(_chain(head, text), delimiter=delimiter)


def rows(project_id: str, table_id: str):
    """Every data row of a stored table, in the order of its columns."""
    with gzip.open(file_path(project_id, table_id), "rb") as handle:
        reader = _reader(handle)
        next(reader, None)
        yield from reader


def profile(handle, table_id: str, name: str) -> TableVersion:
    """Column names and simple statistics from the first rows of a CSV; no row is kept."""
    reader = _reader(handle)
    headers = _headers(next(reader, []))
    counters = [Counter() for _ in headers]
    blanks = [0] * len(headers)
    rows = 0
    for row in reader:
        if not any(cell.strip() for cell in row):
            continue
        rows += 1
        if rows > PROFILE_ROWS:
            continue
        for index in range(len(headers)):
            value = row[index].strip() if index < len(row) else ""
            if not value:
                blanks[index] += 1
            elif len(counters[index]) < DISTINCT_CAP or value in counters[index]:
                counters[index][value] += 1
    profiled = min(rows, PROFILE_ROWS)
    columns = []
    for index, header in enumerate(headers):
        counter = counters[index]
        filled = profiled - blanks[index]
        columns.append(ColumnInfo(
            name=header,
            type=_kind(counter, filled),
            blank_percent=round(100 * blanks[index] / profiled, 1) if profiled else 0,
            distinct=len(counter),
            examples=[value[:EXAMPLE_LENGTH] for value, _ in counter.most_common(3)],
        ))
    return TableVersion(id=table_id, name=name, rows=rows, columns=columns, profiled_rows=profiled, added_at=utc_now())


def _chain(head: str, rest):
    """Lines of the already-read head followed by the rest of the stream."""
    yield from io.StringIO(head + rest.readline()).readlines() if head else []
    yield from rest
