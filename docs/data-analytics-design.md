# Data Analytics — Design

Status: **3A Coverage Assessment** is implemented in
`frontend/src/features/data-analytics/` and `backend/app/features/data_analytics/`.
3B Analysis Execution and 3C Sampling & Sample Review are shown as disabled tabs.

## 1. Goal

Before any analysis is run, the auditor sees for each audit test of the plan:
what the selected data lets them test, what must be done another way, and which
data or answers they still need. The result is a reviewed set of analytics that
Analysis Execution can run later.

## 2. Flow

1. **Data.** Tables come from one project library: files uploaded here plus the
   stored source files of Data Quality runs (same storage, one entry per file
   hash). Data Quality testing is optional and its scores are not shown.
2. **Scope.** All tests of the audit plan, or one test, plus optional business
   context.
3. **Assess.** The AI receives column profiles (name, type, blank %, distinct
   count, up to three common values) and the test list. It never sees rows and
   writes no code. Demo mode uses fixed rules from column names and test keywords.
4. **Review.** A five-column graph: available data → audit tests → available
   analytics → additional procedures → information & actions. Clicking a box
   opens a details drawer; a test can be shown alone.
5. **Change.** The auditor edits, adds and removes items directly. AI help
   (Ask AI on a test, Reassess with new data) arrives as a change proposal
   (ADD / UPDATE / RETIRE; unchanged items are kept) that the auditor accepts or
   rejects line by line.
6. **Approve** per test or all at once.
7. **Request.** Selected requests become one editable text to copy or download.
8. **Hand-off.** Approved feasible analytics are saved as definitions for 3B.

## 3. Model

Items are flat, each with a `kind` (scope, requirement, analytic, procedure,
action), links by id (`test_ids`, `requirement_ids`, `after_id`, `for_ids`) and a
`revision`. An item is approved when `approved_revision == revision`; any change
makes it "changed since approval". Removed items are retired, not deleted, and
every revision is kept in `history`.

Coverage is computed by code, never by the AI: each requirement of a test is
supported by data (a feasible analytic), partly (a partial one), manually (a
procedure) or a gap. The headline is "X of Y requirements supported by data";
partial support is shown apart and never as a fraction. All requirements weigh
the same.

Storage: `<project>/data_analytics/assessment.json` (current),
`archive/<id>.json` (after Start fresh), `handoffs.json` and `tables.json`.

## 4. Decisions

| # | Decision | Why |
|---|---|---|
| D1 | The AI sees column profiles only, never rows. | Enough to judge feasibility; nothing to mask or leak. |
| D2 | The AI writes no code; 3A only describes analytics. | Execution belongs to 3B with deterministic code. |
| D3 | Coverage numbers are computed by code from requirements. | Reproducible and explainable; the AI cannot inflate them. |
| D4 | The AI references tables, tests and items by short aliases, mapped back to ids. | Shorter prompts; invented ids are rejected. |
| D5 | Columns the AI names that are not in the file become "missing", and the status is lowered. | A feasible analytic must use real columns. |
| D6 | AI changes after the first assessment are proposals; nothing changes until accepted. | Approved work is never overwritten silently. |
| D7 | A proposal against an outdated revision is skipped. | The auditor's later edit wins. |
| D8 | Every write carries the version it was based on (409 on conflict); AI calls run outside the lock. | Two tabs or users cannot overwrite each other. |
| D9 | Data Quality is read through one adapter (`tables.py`); the features import nothing else from each other. | Either can change without breaking the other. |
| D10 | Partial is amber, as the status colours follow feasible / partial / blocked / manual / uncertain. | Status always shows a label too, never colour alone. |
| D11 | Requests are drafted, never sent. | The auditor owns the communication. |
| D12 | Start fresh archives the previous assessment. | Nothing approved is lost. |
| D13 | Only approved, feasible analytics not affected by a removed table can be handed off, once per revision. | 3B gets only reviewed work. |
