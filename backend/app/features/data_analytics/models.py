"""Contracts of Data Analytics 3A (Coverage Assessment). Imports pydantic and typing only."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Kind = Literal["scope", "requirement", "analytic", "action"]
Relevance = Literal["analytics", "not_analytics", ""]
Feasibility = Literal["feasible", "partial", "blocked", "uncertain", ""]
ActionType = Literal["add_columns", "extend_period", "new_table", "clarify_rule", "question", ""]
RequestStatus = Literal["pending", "resolved", "not_needed", ""]
Priority = Literal["high", "medium", "low", ""]

FEASIBILITY = ("feasible", "partial", "blocked", "uncertain")
ACTION_TYPES = ("add_columns", "extend_period", "new_table", "clarify_rule", "question")
DATA_ACTIONS = ("add_columns", "extend_period", "new_table", "clarify_rule")


class ColumnInfo(BaseModel):
    name: str
    type: str = "text"  # number, date, text or empty, guessed from the values
    blank_percent: float = 0
    distinct: int = 0
    examples: list[str] = Field(default_factory=list)


class TableVersion(BaseModel):
    """One CSV file is one table. Its id is the SHA-256 of the content, so a version never changes."""

    id: str
    name: str
    rows: int = 0
    columns: list[ColumnInfo] = Field(default_factory=list)
    profiled_rows: int = 0
    added_at: str = ""
    removed: bool = False  # taken out of the project; the column profile stays for results that used it


class LibraryTable(BaseModel):
    id: str
    name: str
    rows: int = 0
    column_count: int = 0
    stored: bool = True
    added_at: str = ""


class ColumnRef(BaseModel):
    table: str
    column: str


class TableLink(BaseModel):
    """Two columns that hold the same identifiers, or two extracts with the same columns."""

    left: ColumnRef
    right: ColumnRef
    kind: Literal["key", "same_columns"] = "key"
    match_percent: float = 0  # of the identifiers on the side that matches best
    ignore_zeros: bool = False  # the values only match without their leading zeros
    source: Literal["found", "auditor"] = "found"


class ItemContent(BaseModel):
    """Everything an auditor or the AI can change. Fields that do not apply to a kind stay empty."""

    test_ids: list[str] = Field(default_factory=list)
    title: str = ""
    text: str = ""
    rationale: str = ""
    # scope: one per audit test
    relevance: Relevance = ""
    # analytic
    status: Feasibility = ""
    requirement_ids: list[str] = Field(default_factory=list)
    columns: list[ColumnRef] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    evidence: str = ""
    priority: Priority = ""
    # action
    action_type: ActionType = ""
    for_ids: list[str] = Field(default_factory=list)
    fields: str = ""
    period: str = ""


class ItemRevision(BaseModel):
    revision: int
    op: Literal["ADD", "UPDATE", "RETIRE"]
    source: Literal["ai", "auditor"]
    reason: str = ""
    at: str
    model: str = ""  # the AI model that wrote it; empty for the auditor
    content: ItemContent


class Item(ItemContent):
    id: str
    kind: Kind
    revision: int = 1
    approved_revision: int = 0
    approved_at: str = ""
    retired: bool = False
    source: Literal["ai", "auditor"] = "ai"
    request_status: RequestStatus = ""
    history: list[ItemRevision] = Field(default_factory=list)


class Change(BaseModel):
    """A proposed change. Nothing changes until the auditor accepts it."""

    id: str
    op: Literal["ADD", "UPDATE", "RETIRE"]
    kind: Kind
    item_id: str
    base_revision: int = 0
    content: ItemContent | None = None
    reason: str = ""
    model: str = ""


class Event(BaseModel):
    at: str
    op: str
    summary: str


class Assessment(BaseModel):
    id: str
    created_at: str
    updated_at: str
    version: int = 1
    plan_fingerprint: str = ""  # of all tests, in assessments saved before test_fingerprints
    test_fingerprints: dict[str, str] = Field(default_factory=dict)  # the plan text each test was assessed with
    previous_id: str = ""  # the run this one replaced, in the archive
    new_data_ids: list[str] = Field(default_factory=list)  # tests kept as approved while tables were added
    table_ids: list[str] = Field(default_factory=list)
    test_ids: list[str] = Field(default_factory=list)
    context: str = ""
    auditor_links: list[TableLink] = Field(default_factory=list)
    items: list[Item] = Field(default_factory=list)
    undo: list[Item] = Field(default_factory=list)  # items as they were before the last removal; empty after any other change
    pending: list[Change] = Field(default_factory=list)
    pending_source: str = ""
    pending_summary: str = ""
    provider: str = ""
    model: str = ""
    demo: bool = False
    summary: str = ""
    extras: list[ItemContent] = Field(default_factory=list)  # checks the data allows that fit no test of the plan
    table_notes: dict[str, str] = Field(default_factory=dict)  # table -> why the AI used it in no check
    events: list[Event] = Field(default_factory=list)


class Handoff(BaseModel):
    """An approved feasible analytic, handed to Analysis Execution (3B) as a definition. No code."""

    analytic_id: str
    revision: int
    assessment_id: str
    title: str
    intent: str
    evidence: str = ""
    tests: list[dict[str, str]] = Field(default_factory=list)
    requirements: list[str] = Field(default_factory=list)
    tables: list[dict[str, str]] = Field(default_factory=list)
    columns: list[ColumnRef] = Field(default_factory=list)
    links: list[TableLink] = Field(default_factory=list)
    created_at: str


class PlanTestView(BaseModel):
    id: str
    title: str
    path: str
    workstream: str
    in_plan: bool = True


class RequirementSupport(BaseModel):
    requirement_id: str
    support: Literal["data", "partial", "gap"]


class TestCoverage(BaseModel):
    test_id: str
    state: Literal["not_assessed", "not_analytics", "no_data", "partly", "covered"]
    requirements: list[RequirementSupport] = Field(default_factory=list)
    supported: int = 0
    partial: int = 0
    gaps: int = 0
    total: int = 0
    approved: bool = False
    changed: bool = False


class Totals(BaseModel):
    tests: int = 0
    analytics_relevant: int = 0
    not_analytics: int = 0
    not_assessed: int = 0
    requirements: int = 0
    supported: int = 0
    partial: int = 0
    feasible_analytics: int = 0
    additional: int = 0
    open_actions: int = 0
    approved_tests: int = 0


class RunVersion(BaseModel):
    id: str
    number: int  # 1 is the first run
    created_at: str
    tables: int


class AssessmentView(Assessment):
    runs: list[RunVersion] = Field(default_factory=list)  # every run that is kept, newest first
    tables: list[TableVersion] = Field(default_factory=list)
    missing_table_ids: list[str] = Field(default_factory=list)
    tests: list[PlanTestView] = Field(default_factory=list)
    coverage: list[TestCoverage] = Field(default_factory=list)
    totals: Totals = Field(default_factory=Totals)
    stale_ids: list[str] = Field(default_factory=list)  # tests whose plan text changed since they were assessed
    affected_ids: list[str] = Field(default_factory=list)
    table_links: list[TableLink] = Field(default_factory=list)  # found and named by the auditor
    item_links: dict[str, list[TableLink]] = Field(default_factory=dict)  # analytic -> how its tables are joined
    unlinked_ids: list[str] = Field(default_factory=list)  # marked feasible although their tables cannot be joined
    columns_left_out: dict[str, int] = Field(default_factory=dict)  # table -> columns the AI did not see
    handed_off: dict[str, int] = Field(default_factory=dict)
    unused: dict[str, str] = Field(default_factory=dict)  # selected tables that serve no check, with the reason if known


# Request bodies

class Versioned(BaseModel):
    version: int


class OpenRun(Versioned):
    run_id: str = Field(max_length=40)


class AssessCreate(BaseModel):
    table_ids: list[str] = Field(min_length=1, max_length=10)
    test_ids: list[str] = Field(default_factory=list, max_length=200)  # empty: every test of the plan that is not approved
    context: str = Field(default="", max_length=2000)
    version: int | None = None  # the assessment on screen; needed to run again


class LinkInput(BaseModel):
    left: ColumnRef
    right: ColumnRef


class LinksUpdate(Versioned):
    links: list[LinkInput] = Field(default_factory=list, max_length=30)


class AskAi(Versioned):
    test_id: str
    request: str = Field(min_length=3, max_length=1000)


class ChangeDecision(Versioned):
    accept: list[str] = Field(default_factory=list)
    reject: list[str] = Field(default_factory=list)


class ItemCreate(Versioned):
    kind: Kind
    content: ItemContent


class ItemUpdate(Versioned):
    content: ItemContent
    reason: str = Field(default="", max_length=500)


class Approve(Versioned):
    test_ids: list[str] = Field(min_length=1)
    approved: bool = True


class StatusUpdate(Versioned):
    status: Literal["pending", "resolved", "not_needed"]


class HandoffCreate(Versioned):
    analytic_ids: list[str] = Field(min_length=1)
