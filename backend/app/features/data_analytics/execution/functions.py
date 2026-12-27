"""Our own functions for the SQL steps: what auditors need and SQLite does not have. They only calculate."""
from __future__ import annotations

import re
import sqlite3
import statistics
import unicodedata
from datetime import date
from difflib import SequenceMatcher

HELP = """clean_id(x): identifier in CAPITAL letters without spaces, punctuation and leading zeros; to compare two identifiers
clean_name(x): name in lower case without accents, punctuation and double spaces; to compare two names
  Compare a column with a fixed text by lower(trim(x)) = 'text in lower case', not with these two.
similarity(a, b): how alike two texts are, 0 to 100
days_between(a, b): days from date a to date b (time of day ignored)
is_weekend(d): 1 on Saturday and Sunday, otherwise 0
median(x), stdev(x), percentile(x, p): aggregates over a group; p is 0 to 100"""


def clean_id(value) -> str | None:
    if value is None:
        return None
    text = re.sub(r"[\W_]+", "", str(value)).upper()
    return text.lstrip("0") or text[:1] or None


def clean_name(value) -> str | None:
    if value is None:
        return None
    text = "".join(c for c in unicodedata.normalize("NFKD", str(value).casefold()) if not unicodedata.combining(c))
    return re.sub(r"[\W_]+", " ", text).strip() or None


_CLEANED = r"\b(clean_id|clean_name)\s*\((?:[^()']|\([^()']*\))*\)"
_TEXT = r"'(?:[^']|'')*'"
_AFTER = re.compile(rf"{_CLEANED}\s*(?:==?|<>|!=|(?:NOT\s+)?IN\s*\()\s*({_TEXT}(?:\s*,\s*{_TEXT})*)", re.IGNORECASE)
_BEFORE = re.compile(rf"({_TEXT})\s*(?:==?|<>|!=)\s*{_CLEANED}", re.IGNORECASE)


def never_equal(sql: str) -> tuple[str, str] | None:
    """A cleaned value compared with a text it can never be, such as clean_id(x) = 'eur': true for no record, without an error."""
    found = [(m[1], m[2]) for m in _AFTER.finditer(sql)] + [(m[2], m[1]) for m in _BEFORE.finditer(sql)]
    for name, texts in found:
        clean = clean_id if name.lower() == "clean_id" else clean_name
        for text in re.findall(_TEXT, texts):
            value = text[1:-1].replace("''", "'")
            if clean(value) != value:
                return name.lower(), value
    return None


def similarity(a, b) -> float | None:
    if a is None or b is None:
        return None
    return round(100 * SequenceMatcher(None, str(a)[:200], str(b)[:200], autojunk=False).ratio(), 1)


def _day(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def days_between(a, b) -> int | None:
    first, second = _day(a), _day(b)
    return (second - first).days if first and second else None


def is_weekend(value) -> int | None:
    day = _day(value)
    return int(day.weekday() >= 5) if day else None


class _Numbers:
    def __init__(self) -> None:
        self.values: list[float] = []

    def step(self, value) -> None:
        if isinstance(value, (int, float)):
            self.values.append(value)


class Median(_Numbers):
    def finalize(self):
        return statistics.median(self.values) if self.values else None


class Stdev(_Numbers):
    def finalize(self):
        return statistics.stdev(self.values) if len(self.values) > 1 else None


class Percentile(_Numbers):
    share = 50.0

    def step(self, value, share) -> None:
        super().step(value)
        self.share = min(100.0, max(0.0, float(share or 0)))

    def finalize(self):
        if not self.values:
            return None
        ordered = sorted(self.values)
        place = (len(ordered) - 1) * self.share / 100
        low = int(place)
        high = min(low + 1, len(ordered) - 1)
        return ordered[low] + (ordered[high] - ordered[low]) * (place - low)


def register(connection: sqlite3.Connection) -> None:
    for name, count, call in (("clean_id", 1, clean_id), ("clean_name", 1, clean_name), ("similarity", 2, similarity),
                              ("days_between", 2, days_between), ("is_weekend", 1, is_weekend)):
        connection.create_function(name, count, call, deterministic=True)
    connection.create_aggregate("median", 1, Median)
    connection.create_aggregate("stdev", 1, Stdev)
    connection.create_aggregate("percentile", 2, Percentile)
