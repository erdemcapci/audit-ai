"""Contracts of Data Analytics 3A (Coverage Assessment). Imports pydantic and typing only."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Kind = Literal["scope", "requirement", "analytic", "procedure", "action"]
Relevance = Literal["analytics", "not_analytics", ""]
Feasibility = Literal["feasible", "partial", "blocked", "uncertain", ""]
ProcedureType = Literal["manual", "follow_up", ""]
ActionType = Literal["add_columns", "extend_period", "new_table", "clarify_rule", "question", "document", "interview", "inspection", ""]
RequestStatus = Literal["pending", "resolved", "not_needed", ""]
Priority = Literal["high", "medium", "low", ""]

FEASIBILITY = ("feasible", "partial", "blocked", "uncertain")
ACTION_TYPES = ("add_columns", "extend_period", "new_table", "clarify_rule", "question", "document", "interview", "inspection")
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
    # procedure
    procedure_type: ProcedureType = ""
    after_id: str = ""
    # action
    action_type: ActionType = ""
    for_ids: list[str] = Field(default_factory=list)
    fields: str = ""
    period: str = ""
    conditional: bool = False


class ItemRevision(BaseModel):
    revision: int
    op: Literal["ADD", "UPDATE", "RETIRE"]
    source: Literal["ai", "auditor"]
    reason: str = ""
    at: str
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


class Event(BaseModel):
    at: str
    op: str
    summary: str


class Assessment(BaseModel):
    id: str
    created_at: str
    updated_at: str
    version: int = 1
    plan_fingerprint: str = ""
    table_ids: list[str] = Field(default_factory=list)
    test_ids: list[str] = Field(default_factory=list)
    context: str = ""
    items: list[Item] = Field(default_factory=list)
    pending: list[Change] = Field(default_factory=list)
    pending_source: str = ""
    pending_summary: str = ""
    provider: str = ""
    model: str = ""
    demo: bool = False
    summary: str = ""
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
    created_at: str


class PlanTestView(BaseModel):
    id: str
    title: str
    path: str
    workstream: str
    in_plan: bool = True


class RequirementSupport(BaseModel):
    requirement_id: str
    support: Literal["data", "partial", "manual", "gap"]


class TestCoverage(BaseModel):
    test_id: str
    state: Literal["not_assessed", "not_analytics", "no_data", "partly", "covered"]
    requirements: list[RequirementSupport] = Field(default_factory=list)
    supported: int = 0
    partial: int = 0
    manual: int = 0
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


class AssessmentView(Assessment):
    tables: list[TableVersion] = Field(default_factory=list)
    missing_table_ids: list[str] = Field(default_factory=list)
    tests: list[PlanTestView] = Field(default_factory=list)
    coverage: list[TestCoverage] = Field(default_factory=list)
    totals: Totals = Field(default_factory=Totals)
    stale: bool = False
    affected_ids: list[str] = Field(default_factory=list)
    handed_off: dict[str, int] = Field(default_factory=dict)
    archived: int = 0


# Request bodies

class Versioned(BaseModel):
    version: int


class AssessCreate(BaseModel):
    table_ids: list[str] = Field(min_length=1, max_length=10)
    test_ids: list[str] = Field(default_factory=list, max_length=200)  # empty: every test of the plan
    context: str = Field(default="", max_length=2000)
    fresh: bool = False


class Reassess(Versioned):
    table_ids: list[str] = Field(min_length=1, max_length=10)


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


class StatusUpdate(Versioned):
    status: Literal["pending", "resolved", "not_needed"]


class HandoffCreate(Versioned):
    analytic_ids: list[str] = Field(min_length=1)
