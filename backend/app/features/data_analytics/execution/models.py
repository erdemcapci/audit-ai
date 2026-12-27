"""Contracts of Analysis Execution. A workflow is a list of SQL steps; the last one is the result."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.features.data_analytics.models import Handoff

RunStatus = Literal["running", "completed", "failed", "cancelled"]
State = Literal["to_prepare", "to_approve", "ready", "running", "failed", "check_result", "accepted"]


class SourceTable(BaseModel):
    name: str  # as used in the SQL
    id: str  # the table version: the hash of the file
    file: str


class Step(BaseModel):
    """One read-only query. `inputs` and `columns` are worked out by code from the query itself, not stated by the AI."""

    name: str
    title: str
    summary: str
    sql: str
    inputs: list[str] = Field(default_factory=list)
    columns: list[str] = Field(default_factory=list)


class Workflow(BaseModel):
    analytic_revision: int
    tables: list[SourceTable]
    text_columns: list[list[str]] = Field(default_factory=list)  # [table name, column]: join keys, always read as text
    steps: list[Step]
    population: str  # the table or step whose rows are the records checked
    result: Literal["exceptions", "list"] = "exceptions"
    explanation: str = ""
    assumptions: list[str] = Field(default_factory=list)
    hash: str = ""  # of everything above: an approval counts for exactly this content
    created_at: str = ""
    model: str = ""


class Approval(BaseModel):
    hash: str
    at: str
    by: str


class Proposal(BaseModel):
    """A change the auditor asked for. Nothing changes until it is accepted."""

    request: str
    change: str
    workflow: Workflow


class SourceNote(BaseModel):
    """How the values of a file were read, when that matters for the result."""

    file: str
    text: str


class Run(BaseModel):
    id: str
    status: RunStatus = "running"
    workflow: Workflow
    approval: Approval
    started_at: str
    finished_at: str = ""
    step: str = ""  # the step being calculated, or the one that failed
    error: str = ""
    counts: dict[str, int] = Field(default_factory=dict)  # rows of every table and step
    notes: list[SourceNote] = Field(default_factory=list)
    table_id: str = ""  # of the result; never reused
    engine: str = ""


class Analysis(BaseModel):
    id: str  # of the check in Coverage Assessment
    version: int = 0
    workflow: Workflow | None = None
    earlier: list[Workflow] = Field(default_factory=list)
    approval: Approval | None = None
    proposal: Proposal | None = None
    reply: str = ""  # the AI's answer to a request that needed no change
    runs: list[Run] = Field(default_factory=list)  # newest last
    accepted_run_id: str = ""
    accepted_at: str = ""


class AnalysisView(Analysis):
    definition: Handoff
    state: State
    check_changed: bool = False  # the check was sent again after these steps were written


class Rows(BaseModel):
    columns: list[str]
    rows: list[list[str | int | float | None]]
    total: int


class Write(BaseModel):
    version: int


class Ask(Write):
    request: str = Field(min_length=3, max_length=2000)


class Decide(Write):
    accept: bool


class Approve(Write):
    hash: str  # of the steps the auditor saw
    run: bool = False


class Accept(Write):
    run_id: str
    accepted: bool = True
