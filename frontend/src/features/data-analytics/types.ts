/* Contracts of Data Analytics 3A (Coverage Assessment), as the backend sends them. */

export type Kind = "scope" | "requirement" | "analytic" | "action";
export type Feasibility = "feasible" | "partial" | "blocked" | "uncertain" | "";
export type RequestStatus = "pending" | "resolved" | "not_needed" | "";
export type ActionType = "add_columns" | "extend_period" | "new_table" | "clarify_rule" | "question" | "";
export type TestState = "not_assessed" | "not_analytics" | "no_data" | "partly" | "covered";
export type Support = "data" | "partial" | "gap";

export type ColumnInfo = { name: string; type: string; blank_percent: number; distinct: number; examples: string[] };
export type TableVersion = { id: string; name: string; rows: number; columns: ColumnInfo[]; profiled_rows: number; added_at: string };
export type LibraryTable = { id: string; name: string; rows: number; column_count: number; stored: boolean; added_at: string };
export type ColumnRef = { table: string; column: string };

export type TableLink = { left: ColumnRef; right: ColumnRef; kind: "key" | "same_columns"; match_percent: number; ignore_zeros: boolean; source: "found" | "auditor" };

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
  action_type: ActionType;
  for_ids: string[];
  fields: string;
  period: string;
};

export type ItemRevision = { revision: number; op: "ADD" | "UPDATE" | "RETIRE"; source: "ai" | "auditor"; reason: string; at: string; model?: string; content: ItemContent };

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
  undo: Item[];
  pending: Change[];
  pending_source: string;
  pending_summary: string;
  provider: string;
  model: string;
  demo: boolean;
  summary: string;
  extras: ItemContent[];
  unused: Record<string, string>;
  events: { at: string; op: string; summary: string }[];
  tables: TableVersion[];
  missing_table_ids: string[];
  tests: PlanTestView[];
  coverage: TestCoverage[];
  totals: Totals;
  stale_ids: string[];
  new_data_ids: string[];
  previous_id: string;
  runs: { id: string; number: number; created_at: string; tables: number }[]; // newest first
  affected_ids: string[];
  table_links: TableLink[];
  item_links: Record<string, TableLink[]>;
  unlinked_ids: string[];
  columns_left_out: Record<string, number>;
  handed_off: Record<string, number>;
};

export const EMPTY_CONTENT: ItemContent = {
  test_ids: [], title: "", text: "", rationale: "", relevance: "", status: "", requirement_ids: [], columns: [], missing: [], evidence: "",
  priority: "", action_type: "", for_ids: [], fields: "", period: ""
};
