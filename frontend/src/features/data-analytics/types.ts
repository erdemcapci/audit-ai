/* Contracts of Data Analytics 3A (Coverage Assessment), as the backend sends them. */

export type Kind = "scope" | "requirement" | "analytic" | "procedure" | "action";
export type Feasibility = "feasible" | "partial" | "blocked" | "uncertain" | "";
export type RequestStatus = "pending" | "resolved" | "not_needed" | "";
export type ActionType = "add_columns" | "extend_period" | "new_table" | "clarify_rule" | "question" | "document" | "interview" | "inspection" | "";
export type TestState = "not_assessed" | "not_analytics" | "no_data" | "partly" | "covered";
export type Support = "data" | "partial" | "manual" | "gap";

export type ColumnInfo = { name: string; type: string; blank_percent: number; distinct: number; examples: string[] };
export type TableVersion = { id: string; name: string; rows: number; columns: ColumnInfo[]; profiled_rows: number; added_at: string };
export type LibraryTable = { id: string; name: string; rows: number; column_count: number; stored: boolean; added_at: string };
export type ColumnRef = { table: string; column: string };

export type ItemContent = {
  test_ids: string[];
  title: string;
  text: string;
  rationale: string;
  relevance: "analytics" | "not_analytics" | "";
  status: Feasibility;
  requirement_ids: string[];
  columns: ColumnRef[];
  missing: string[];
  evidence: string;
  priority: "high" | "medium" | "low" | "";
  procedure_type: "manual" | "follow_up" | "";
  after_id: string;
  action_type: ActionType;
  for_ids: string[];
  fields: string;
  period: string;
  conditional: boolean;
};

export type ItemRevision = { revision: number; op: "ADD" | "UPDATE" | "RETIRE"; source: "ai" | "auditor"; reason: string; at: string; content: ItemContent };

export type Item = ItemContent & {
  id: string;
  kind: Kind;
  revision: number;
  approved_revision: number;
  approved_at: string;
  retired: boolean;
  source: "ai" | "auditor";
  request_status: RequestStatus;
  history: ItemRevision[];
};

export type Change = { id: string; op: "ADD" | "UPDATE" | "RETIRE"; kind: Kind; item_id: string; base_revision: number; content: ItemContent | null; reason: string };
export type PlanTestView = { id: string; title: string; path: string; workstream: string; in_plan: boolean };
export type TestCoverage = {
  test_id: string;
  state: TestState;
  requirements: { requirement_id: string; support: Support }[];
  supported: number;
  partial: number;
  manual: number;
  gaps: number;
  total: number;
  approved: boolean;
  changed: boolean;
};
export type Totals = {
  tests: number; analytics_relevant: number; not_analytics: number; not_assessed: number; requirements: number; supported: number;
  partial: number; feasible_analytics: number; additional: number; open_actions: number; approved_tests: number;
};

export type Assessment = {
  id: string;
  created_at: string;
  updated_at: string;
  version: number;
  table_ids: string[];
  test_ids: string[];
  context: string;
  items: Item[];
  pending: Change[];
  pending_source: string;
  pending_summary: string;
  provider: string;
  model: string;
  demo: boolean;
  summary: string;
  events: { at: string; op: string; summary: string }[];
  tables: TableVersion[];
  missing_table_ids: string[];
  tests: PlanTestView[];
  coverage: TestCoverage[];
  totals: Totals;
  stale: boolean;
  affected_ids: string[];
  handed_off: Record<string, number>;
  archived: number;
};

export const EMPTY_CONTENT: ItemContent = {
  test_ids: [], title: "", text: "", rationale: "", relevance: "", status: "", requirement_ids: [], columns: [], missing: [], evidence: "",
  priority: "", procedure_type: "", after_id: "", action_type: "", for_ids: [], fields: "", period: "", conditional: false
};
