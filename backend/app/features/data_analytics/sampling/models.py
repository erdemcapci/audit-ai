"""Contracts of Sampling. A sample is a list of record ids of one accepted result, with the plan that selected them."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

Method = Literal["random", "highest", "groups", "all"]


class Plan(BaseModel):
    method: Method
    size: int = Field(ge=1)
    columns: list[str] = Field(default_factory=list)  # highest: the amounts, taken in turn; groups: every combination of their values is a group
    share: Literal["proportional", "equal"] = "proportional"
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)  # random and groups; chosen by the app when empty

    @model_validator(mode="before")
    @classmethod
    def _one_column(cls, data: Any) -> Any:
        """Samples from before several columns were possible hold one `column`."""
        if isinstance(data, dict) and "columns" not in data and data.get("column"):
            return {**data, "columns": [data["column"]]}
        return data


class Suggestion(BaseModel):
    run_id: str
    plan: Plan
    reason: str
    model: str
    at: str


class Group(BaseModel):
    value: str
    records: int
    selected: int


class SampleInfo(BaseModel):
    id: str
    number: int  # 1 is the first sample of this check
    run_id: str
    table_id: str  # of the result
    result: str  # the title of the check at that time
    plan: Plan
    algorithm: str
    reason: str = ""  # the AI's, when its plan was used unchanged
    model: str = ""
    population: int
    groups: list[Group] = Field(default_factory=list)
    created_at: str
    by: str


class Sample(SampleInfo):
    record_ids: list[str]


class Sampling(BaseModel):
    id: str  # of the check
    version: int = 0
    suggestion: Suggestion | None = None
    samples: list[Sample] = Field(default_factory=list)  # newest last; never changed


class ColumnSummary(BaseModel):
    name: str
    number: bool
    filled: int
    distinct: int
    lowest: float | None = None
    highest: float | None = None
    total: float | None = None
    groups: list[Group] = Field(default_factory=list)  # only when the column can group the records


class SamplingView(BaseModel):
    id: str
    version: int
    title: str
    intent: str
    tests: list[dict[str, str]]
    kind: Literal["exceptions", "list"]
    run_id: str  # the accepted result; empty when it was withdrawn
    records: int
    columns: list[ColumnSummary] = Field(default_factory=list)  # not in the list of all results
    suggestion: Suggestion | None = None
    samples: list[SampleInfo]


class Write(BaseModel):
    version: int
    run_id: str = Field(max_length=80)  # the result the auditor saw


class Create(Write):
    plan: Plan
