# Data Analytics — Design

Status: **3A Coverage Assessment** and the first versions of **3B Analysis Execution** and **3C Sampling** are implemented in
`frontend/src/features/data-analytics/` and `backend/app/features/data_analytics/` (3B in `execution/`, 3C in `sampling/`).

## 1. Goal

Before any analysis is run, the auditor sees for each audit test of the plan:
what data analytics can test with the selected data, what it could test with more
data, and which data or answers to ask for. The result is a reviewed set of analytics that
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
4. **Review.** One sentence says how many tests the data covers. The map has one row
   per audit test: audit test → data → check → still needed. Clicking a card opens a
   short panel: Edit and Remove, what it does, what you get, what it uses. History and
   background sit under More; table links under Advanced.
5. **Change.** The auditor edits, adds and removes items directly. AI help
   (Ask AI on a test) arrives as a change proposal (ADD / UPDATE / RETIRE; unchanged
   items are kept) that the auditor accepts or rejects line by line.
   **Run again**, for example with new data, starts from zero: the AI does not see the
   earlier result. Approved tests are not part of the run and stay as they are; with one
   test chosen, all others stay. Every run is kept and can be
   opened again under **Run version**. When tables were added, an approved test with an open gap is marked
   "New data"; undo its approval to include it in the next run.
6. **Approve** per test or all at once.
7. **Request.** The list sits under the map. Open requests are ticked already and become one editable text to copy or download.
8. **Hand-off.** Approved feasible analytics are saved as definitions for 3B.

## 3. Model

Items are flat, each with a `kind` (scope, requirement, analytic,
action), links by id (`test_ids`, `requirement_ids`, `for_ids`) and a
`revision`. An item is approved when `approved_revision == revision`; any change
makes it "changed since approval". Removed items are retired, not deleted, and
every revision is kept in `history`, with its time and the AI model that wrote it.

Coverage is computed by code, never by the AI: each requirement of a test is
supported by data (a feasible analytic), partly (a partial one) or a gap. The
headline counts the tests data analytics can help with; partial support is shown
apart and never as a fraction. All requirements weigh
the same.

Storage: `<project>/data_analytics/assessment.json` (current),
`archive/<id>.json` (replaced runs), `handoffs.json`, `tables.json` and `links.json`.

### Links between tables

Several tables together can cover a test that none covers alone, but only when
they can be joined. `links.py` finds the keys from the values of the whole file:

- Two columns are a link when at least 30% of the identifiers on one side appear on
  the other, and one side is unique or both have the same identifier name. Dates,
  amounts, short counters and client or company codes do not count.
- Values are compared without leading zeros and case. Up to 2,000 distinct values
  per column are sampled; results are cached per pair of tables in `links.json`.
- Two extracts with the same columns (for example two periods) can be stacked.
- A table in between may join two others, but only through different columns: two
  lists that merely share a company code are not joined.
- The auditor can add a link that is too weak to be found by itself. Columns without
  any equal value are refused.

An analytic across tables that are not linked is at most partial. The key is listed
as missing and becomes a request; both go once the tables can be joined.

## 4. Decisions

| # | Decision | Why |
|---|---|---|
| D1 | The AI sees column profiles only, never rows. | Enough to judge feasibility; nothing to mask or leak. |
| D2 | The AI writes no code; 3A only describes analytics. | Execution belongs to 3B with deterministic code. |
| D3 | Coverage numbers are computed by code from requirements. | Reproducible and explainable; the AI cannot inflate them. |
| D4 | The AI references tables, tests and items by short aliases, mapped back to ids. | Shorter prompts; invented ids are rejected. |
| D5 | Columns the AI names that are not in the file become "missing", and the status is lowered. | A feasible analytic must use real columns. |
| D6 | AI changes to an existing test (Ask AI) are proposals; nothing changes until accepted. | Approved work is never overwritten silently. |
| D7 | A proposal against an outdated revision is skipped. | The auditor's later edit wins. |
| D8 | Every write carries the version it was based on (409 on conflict); AI calls run outside the lock. | Two tabs or users cannot overwrite each other. |
| D9 | Data Quality is read through one adapter (`tables.py`); the features import nothing else from each other. | Either can change without breaking the other. |
| D10 | Partial is amber, as the status colours follow feasible / partial / blocked / uncertain. | Status always shows a label too, never colour alone. |
| D11 | Requests are drafted, never sent. | The auditor owns the communication. |
| D12 | Every run starts from zero for tests that are not approved and leaves approved ones alone; the replaced run can be put back. | A change list against a weak earlier result was long and biased by it; approval is what fixes a result. |
| D13 | Only approved, feasible analytics not affected by a removed table can be handed off, once per revision. | 3B gets only reviewed work. |
| D14 | Code finds the links between tables from their values; the AI only receives them. | Real columns in unrelated tables looked feasible; the AI cannot verify a join from column names. |
| D15 | Unlinked tables lower an analytic to partial, for the AI, demo mode and the auditor alike. | One rule everywhere; the auditor overrides it by naming the link, so the reason is recorded. |
| D16 | The AI sees up to 150 filled columns per table; empty ones are sent by name and the rest is reported on screen. | Wide SAP tables are mostly empty, and nothing is left out silently. |
| D17 | The map repeats a check in every test that uses it, with the same number (T, A, R). | Shared cards needed crossing lines that nobody could follow; a row reads on its own. |
| D18 | Tables a check uses together share one card in its row. | It answers "which data do I need for this test". |
| D19 | Data analytics only: what the data can test, and what it could test with more data. No work by hand, no document requests, in the prompt, the model or on screen. Tests no records can answer are only named below the map. Work by hand in earlier files is left out when they are read. | It blurred the two questions this step answers; planning manual work belongs elsewhere. |
| D20 | A link without any equal value is refused, also for the auditor. | A wrong pick made a check look possible. |
| D21 | The four sample tables (suppliers, bank-detail changes, orders with receipts, invoices with payments) are made for Data Analytics and link by `supplier_id` and `purchase_order`. They hold raw records with a few hidden exceptions, never the result of a check. Only credit notes and refunds are missing. A second set of six tables covers employee expenses; there the employee records are missing: reporting lines, employment dates and registered bank accounts. They are added like any other file: a table belongs to one audit, so no button offers the tables of another. | A demo shows mostly possible checks and one real gap. The Data Quality samples were made for other tests and left most of the plan uncovered. |
| D22 | In demo mode a check may be optional: it is proposed only when the data allows it. | A check nobody asked for should not appear as a gap. |
| D23 | Remove takes one click and can be undone until the next change. What only served the removed check goes with it. | Clearing out unwanted checks must be quick; orphaned requests would ask for data nobody needs. |
| D24 | A check is possible now when it can run on the columns there and find real exceptions. Nice-to-have details (tolerances, authorization lists, a second log, line numbers) are not missing. A partial check without a missing field counts as possible. The map lists covered tests first. | Asking for perfect evidence turned nearly every test into a gap, although the data was usable. |
| D25 | The AI never asks for the result of somebody else's check (alerts, flags, exception reports, their resolution). It finds the exceptions in raw records, and asks only for raw records that are absent, such as credit notes. | The analysis is our work. Asking the auditee for its results confused the auditor and made the audit depend on the control it tests. |
| D26 | The AI first goes through every table and lists its risks; each risk that matters gets its own check. The prompt never names a table or a specific check. | Starting from the tests alone left whole tables and telling columns unused. |
| D27 | Checks that fit no test are kept apart in `extras` and shown under the map; the auditor can add one to a test. Tables that serve no check are shown with the reason (`table_notes`). | They were dropped silently, so the auditor could not see what else the data allows or why a table was ignored. Forcing them onto a test would falsify coverage. |
| D28 | One audit test covers one subject, with a design step and an operation step (test type "Design and Operation"). Data Analytics judges the operation step only. | The Test Generator wrote a design test and a detailed test per risk. They looked like duplicates, and half of the plan could never be answered with data. |
| D29 | Suggested changes show one entry per check, with the data it needs. What must be shown and wording changes sit under Details and follow the decision on the check. | Four entries for one idea made the auditor read the bookkeeping. |

## 5. Analysis Execution

1. **Prepare.** For one handed-off check the AI writes up to 12 SQL steps with a title and a summary in
   plain words. Code tries them on empty tables and gives problems back to the AI (three attempts).
2. **Approve.** The approval holds the hash of the whole workflow: tables, SQL, words, assumptions. The
   hash is calculated again before every run.
3. **Run.** The files are read into a temporary SQLite database, each step runs over all records and its
   rows are kept for the next one. The result goes to its own file with a table ID and a record ID per row.
4. **Change.** Ask AI returns a complete new workflow as a proposal; code works out what changed.
5. **Accept.** One run of the current steps is the official result. New steps withdraw the approval and the
   acceptance; old runs and their results stay.

Storage: `<project>/data_analytics/analyses/<check>.json` and `<check>/<run>.db`.

Not built yet: editing steps by hand, running up to one step, preparing several checks at once.

| # | Decision | Why |
|---|---|---|
| E1 | The AI writes SQL for SQLite, not Python. | SQLite asks our code before every action, so a query can be limited to reading; Python cannot be locked in reliably. It needs no installation. |
| E2 | A step may only read the tables it was approved with. This is checked with SQLite's authorizer and with the query plan. | The authorizer does not report every table of a join. |
| E3 | The map is drawn from what the queries read, never from what the AI says. | The picture cannot differ from the calculation. |
| E4 | Time, rows and memory are limited, and the result must be repeatable: no random values, no current date. | A wrong join must not block the computer, and an auditor must get the same result again. |
| E5 | Numbers and dates get one form when a file is read; identifiers, join keys and values with leading zeros stay text. Unreadable values count as blank and are reported. | Otherwise SQL compares them wrongly without a warning. |
| E6 | What SQLite lacks (similar texts, clean identifiers, median) are our own tested functions. | Flexible without letting the AI write other code. |
| E7 | The AI sees column profiles, and for a change also the first 10 rows of the result. | Enough to refine a result; the full data stays on the computer. |
| E8 | A period without fixed dates counts back from the latest date in the records. | Checks prepared on different days would otherwise cover different periods. |
| E9 | A step that compares a cleaned value with a text it can never be (`clean_id(x) = 'eur'`) is sent back to the AI. | It gives no error, only a wrong result. |
| E10 | Columns that a step cleans to join tables get an index first. | Without it every row is compared with every other: 6,000 approvals took over two minutes, now under a second. |

## 6. Sampling

1. **Suggest (optional).** The AI gets the check and a summary per column (filled, distinct, lowest, highest, total, largest
   groups), never the records. It proposes a method, its columns, a size and a reason. The suggestion is saved, so it is paid for once.
2. **Select.** The auditor's click on the plan on screen is the approval. Code selects: random, highest values, spread over
   groups, or all.
3. **Look.** Size, method, seed, records per group and the records. A new plan makes a new version; a sample never changes.
4. **Excel.** The records with Table ID, Record ID and three empty review columns, and a sheet on how they were selected.

Storage: `<project>/data_analytics/samples/<check>.json` with the record ids; the rows stay in the result file.

| # | Decision | Why |
|---|---|---|
| S1 | Chance comes from the order of `sha256(seed:record number)`. | Same records on every computer and Python version, also when the same result is calculated again. |
| S2 | In groups, every group gets one record while there are enough; then the group furthest behind its share. Blanks are a group. | Small groups are often the interesting ones and would vanish in a proportional share. |
| S3 | A sample belongs to one run. A new accepted result does not change it; the screen says so. | Work already done stays traceable. |
| S4 | No statistical sample size, and the AI may not claim one. | It needs parameters nobody asked for yet; a number without them would mislead. |
| S5 | The Excel file is written without a library, with every text as text. | Two simple sheets need little XML; no formula can come from the data. |
| S6 | Several columns: for highest values they take turns, each adding its highest record not chosen yet; for groups every combination that occurs is a group, at most 50 and half the records. | Amounts of different kinds cannot be added up, and one column must not crowd out the other. |

Not built yet: assigning records to auditors, loading the filled-in file back, filtering before sampling, statistical sample sizes.
