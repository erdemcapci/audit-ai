"""Which tables can be joined. Links are found by code from the values themselves, never guessed by the AI:
two columns link two tables when the identifiers of one appear in the other. Dates, amounts and short codes
that overlap by chance do not count. Results are kept per pair of tables, as a table's content never changes."""
from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field
from itertools import combinations

from app.features.data_analytics import tables as table_files
from app.features.data_analytics.models import ColumnRef, ItemContent, TableLink, TableVersion
from app.store.project_store import project_store

SAMPLE = 2000  # distinct values compared per column, spread evenly over the whole file
MIN_MATCH = 30  # percent
LINKS_PER_PAIR = 3
KEY_GAP = "Key that links "  # starts the "missing" entry of a check whose tables cannot be joined

MEASURES = {"amount", "amt", "qty", "quantity", "price", "value", "total", "net", "gross", "weight", "rate", "percent", "limit",
            "dmbtr", "wrbtr", "menge", "netwr", "netpr", "brgew", "ntgew"}
GENERIC = {"id", "no", "nr", "number", "item", "line", "row", "index", "key", "code", "name", "description", "text", "status", "type"}
IDENTIFIERS = {"id", "no", "nr", "num", "number", "doc", "document", "key", "ref", "reference",
               "ebeln", "banfn", "lifnr", "kunnr", "matnr", "belnr", "vbeln", "aufnr", "awkey", "mblnr", "xblnr", "kostl", "hkont", "saknr", "anln1"}
COMPACT_DATE = re.compile(r"^(19|20)\d{2}(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])$")
DECIMAL = re.compile(r"^[-+]?[\d.,' ]*[.,]\d{1,3}$")


def words(name: str) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9]+", re.sub(r"([a-z])([A-Z])", r"\1_\2", name).lower()) if w]


def clean(value: str) -> str:
    """Exports often drop leading zeros or change case; both are ignored when values are compared."""
    value = value.strip().upper()
    return (value.lstrip("0") or "0") if value.isdigit() else value


@dataclass
class Sample:
    """A fair sample of one column's distinct values, and how often each occurs."""

    table: str
    column: str
    counts: dict[str, int] = field(default_factory=dict)
    raw: dict[str, str] = field(default_factory=dict)
    limit: int = 2**64

    def add(self, value: str) -> None:
        key = clean(value)
        if key in self.counts:
            self.counts[key] += 1
            return
        if (hash(key) & 0xFFFFFFFFFFFFFFFF) >= self.limit:
            return
        self.counts[key] = 1
        self.raw[key] = value
        if len(self.counts) >= 2 * SAMPLE:
            self.trim()

    def trim(self) -> None:
        # Keeping the smallest hashes keeps the same values from first to last row, so the counts stay right.
        if len(self.counts) <= SAMPLE:
            return
        ranked = sorted(self.counts, key=lambda k: hash(k) & 0xFFFFFFFFFFFFFFFF)
        self.limit = hash(ranked[SAMPLE]) & 0xFFFFFFFFFFFFFFFF
        self.counts = {k: self.counts[k] for k in ranked[:SAMPLE]}
        self.raw = {k: self.raw[k] for k in self.counts}

    def finish(self) -> "Sample":
        self.trim()
        total = sum(self.counts.values())
        size = max(1, len(self.counts))
        self.unique = bool(total) and len(self.counts) / total >= 0.95
        self.numeric = sum(k.isdigit() for k in self.counts) >= 0.9 * size
        self.short = self.numeric and sum(len(k) <= 4 for k in self.counts) >= 0.5 * size
        dates = sum(bool(COMPACT_DATE.match(k)) for k in self.counts)
        decimals = sum(bool(DECIMAL.match(v)) for v in self.raw.values())
        self.usable = len(self.counts) >= 2 and dates < 0.9 * size and decimals < 0.1 * size
        return self


def _is_key(a: Sample, b: Sample, shared: int, percent: float) -> bool:
    if shared < 2 or percent < MIN_MATCH:
        return False
    name = words(a.column)
    same = name == words(b.column) and not set(name) <= GENERIC
    if a.unique or b.unique:
        if same:
            return True
        if a.short or b.short:
            return False  # counters such as 1, 2, 3 overlap by chance
        return shared >= 20 or (shared >= 5 and percent >= 80 and not a.numeric)
    # Both sides repeat (order lines and invoice lines): only an identifier with the same name counts.
    return same and shared >= 20 and not a.short and bool(set(name) & IDENTIFIERS)


def _samples(project_id: str, table: TableVersion, only: set[str] | None = None) -> list[Sample]:
    wanted = [(i, Sample(table.id, c.name)) for i, c in enumerate(table.columns)
              if (c.name in only if only is not None else c.type not in ("empty", "date") and not set(words(c.name)) & MEASURES)]
    for row in table_files.rows(project_id, table.id):
        for index, sample in wanted:
            if index < len(row) and row[index].strip():
                sample.add(row[index].strip())
    done = [sample.finish() for _, sample in wanted]
    return done if only is not None else [s for s in done if s.usable]


def _matches(project_id: str, tables: list[TableVersion], samples: dict[str, list[Sample]]) -> dict[tuple[int, int], set[str]]:
    """(id of sample, id of the column it was looked up in) -> sampled values found there, over the whole file."""
    owners: dict[str, list[Sample]] = {}
    for sample in (s for group in samples.values() for s in group):
        for value in sample.counts:
            owners.setdefault(value, []).append(sample)
    found: dict[tuple[int, int], set[str]] = {}
    for table in tables:
        position = {c.name: i for i, c in enumerate(table.columns)}
        columns = [(position[s.column], s) for s in samples[table.id]]
        for row in table_files.rows(project_id, table.id):
            for index, target in columns:
                if index >= len(row) or not row[index]:
                    continue
                value = clean(row[index])
                for owner in owners.get(value, ()):
                    if owner.table != target.table:
                        found.setdefault((id(owner), id(target)), set()).add(value)
    return found


def _link(a: Sample, b: Sample, found: dict[tuple[int, int], set[str]], source: str) -> tuple[TableLink, int]:
    """Measured from the side that matches best: usually the smaller table."""
    options = [(100 * len(hits) / max(1, len(s.counts)), len(hits), hits) for s, t in ((a, b), (b, a)) for hits in [found.get((id(s), id(t)), set())]]
    percent, shared, hits = max(options, key=lambda o: o[:2])
    zeros = any(a.raw.get(v, "").upper() != b.raw.get(v, "").upper() for v in hits if v in a.raw and v in b.raw and v.isdigit())
    return TableLink(left=ColumnRef(table=a.table, column=a.column), right=ColumnRef(table=b.table, column=b.column),
                     match_percent=round(percent, 1), ignore_zeros=zeros, source=source), shared


def _same_columns(a: TableVersion, b: TableVersion) -> bool:
    """Two extracts of one table, for example two periods: they are stacked, not joined."""
    return len(a.columns) > 1 and {c.name.lower() for c in a.columns} == {c.name.lower() for c in b.columns}


def _cache_path(project_id: str):
    return project_store.project_dir(project_id) / "data_analytics" / "links.json"


def find(project_id: str, tables: list[TableVersion]) -> list[TableLink]:
    """The links between these tables. Only pairs not seen before are compared."""
    cache: dict[str, list] = project_store.file_store.read_json(_cache_path(project_id), {})
    pairs = {"|".join(sorted((a.id, b.id))): (a, b) for a, b in combinations(tables, 2)}
    todo = {k: p for k, p in pairs.items() if k not in cache and all(table_files.is_stored(project_id, t.id) for t in p)}
    if todo:
        needed = list({t.id: t for p in todo.values() for t in p}.values())
        samples = {t.id: _samples(project_id, t) for t in needed}
        found = _matches(project_id, needed, samples)
        fresh: dict[str, list] = {}
        for key, (a, b) in todo.items():
            links = []
            if _same_columns(a, b):
                links.append(TableLink(kind="same_columns", left=ColumnRef(table=a.id, column=""), right=ColumnRef(table=b.id, column="")))
            else:
                scored = []
                for x in samples[a.id]:
                    for y in samples[b.id]:
                        if (id(x), id(y)) not in found and (id(y), id(x)) not in found:
                            continue
                        link, shared = _link(x, y, found, "found")
                        if _is_key(x, y, shared, link.match_percent):
                            scored.append(((words(x.column) == words(y.column), x.unique or y.unique, link.match_percent, shared), link))
                links = [link for _, link in sorted(scored, key=lambda s: s[0], reverse=True)[:LINKS_PER_PAIR]]
            fresh[key] = [link.model_dump() for link in links]
        cache = {**project_store.file_store.read_json(_cache_path(project_id), {}), **fresh}
        project_store.file_store.write_json(_cache_path(project_id), cache)
    return [TableLink.model_validate(link) for key in pairs for link in cache.get(key, [])]


def measure(project_id: str, left: ColumnRef, right: ColumnRef, tables: dict[str, TableVersion]) -> TableLink:
    """A link the auditor names. A low match is accepted, but columns without any equal value cannot join tables."""
    if not all(table_files.is_stored(project_id, r.table) for r in (left, right)):
        raise ValueError("The link cannot be checked: a file is no longer stored.")
    pair = [tables[left.table], tables[right.table]]
    samples = {ref.table: _samples(project_id, tables[ref.table], {ref.column}) for ref in (left, right)}
    found = _matches(project_id, pair, samples)
    link = _link(samples[left.table][0], samples[right.table][0], found, "auditor")[0]
    if not link.match_percent:
        raise ValueError(f"“{left.column}” and “{right.column}” have no values in common, so they cannot link the tables.")
    return link


# Using the links

def path(used: list[str], links: list[TableLink]) -> tuple[list[TableLink], list[tuple[str, str]]]:
    """The links that join the used tables, and the pairs that stay apart. A table in between may help, but only when
    it is entered and left by different columns: two lists that merely share a country or company code are not joined."""
    if len(used) < 2:
        return [], []
    joined, chosen, apart = [used[0]], [], []
    waiting = used[1:]
    while waiting:
        queue: deque[tuple[str, str, list[TableLink]]] = deque((t, "", []) for t in joined)
        seen, hit = set(), None
        while queue and not hit:
            table, entered, trail = queue.popleft()
            for link in links:
                for here, there in ((link.left, link.right), (link.right, link.left)):
                    if here.table != table or (trail and link.kind == "key" and here.column == entered) or (there.table, there.column) in seen:
                        continue
                    seen.add((there.table, there.column))
                    if there.table in waiting:
                        hit = (there.table, [*trail, link])
                        break
                    if there.table not in used:
                        queue.append((there.table, there.column, [*trail, link]))
                if hit:
                    break
        if hit:
            waiting.remove(hit[0])
            joined.append(hit[0])
            chosen += [link for link in hit[1] if link not in chosen]
        else:
            apart.append((used[0], waiting[0]))
            joined.append(waiting.pop(0))  # reported once; the tables linked to it still count
    return chosen, apart


def used_tables(body: ItemContent, tables: dict[str, TableVersion]) -> list[str]:
    return [t for t in dict.fromkeys(c.table for c in body.columns) if t in tables]


def with_links(body: ItemContent, tables: dict[str, TableVersion], links: list[TableLink]) -> ItemContent:
    """A check across tables that cannot be joined is at most partial; the key is listed as missing.
    Once the tables can be joined, that entry goes, and a check that missed nothing else is feasible."""
    _, apart = path(used_tables(body, tables), links)
    others = [m for m in body.missing if not m.startswith(KEY_GAP)]
    gaps = [f"{KEY_GAP}{tables[a].name} and {tables[b].name}" for a, b in apart]
    status = body.status
    if gaps and status == "feasible":
        status = "partial"
    elif not gaps and not others and body.missing and status == "partial":
        status = "feasible"
    return body.model_copy(update={"missing": others + gaps, "status": status})


def key_gaps(body: ItemContent) -> list[str]:
    return [m for m in body.missing if m.startswith(KEY_GAP)]


def key_request(gap: str, bodies: dict[str, ItemContent]) -> ItemContent:
    """The request for a missing key, for all checks (id -> content) that wait for it."""
    return ItemContent(
        title=gap, action_type="add_columns", test_ids=list(dict.fromkeys(t for b in bodies.values() for t in b.test_ids)), for_ids=list(bodies),
        fields="A column with the same identifiers in both tables (for example a document or vendor number), or a table that links them",
        rationale="The tables have no identifiers in common, so they cannot be used together yet.")
