export type ExecutionState = "to_prepare" | "to_approve" | "ready" | "running" | "failed" | "check_result" | "accepted";

export type Step = { name: string; title: string; summary: string; sql: string; inputs: string[]; columns: string[] };

export type Workflow = {
  analytic_revision: number;
  tables: { name: string; id: string; file: string }[];
  steps: Step[];
  population: string;
  result: "exceptions" | "list";
  explanation: string;
  assumptions: string[];
  hash: string;
  created_at: string;
  model: string;
};

export type Run = {
  id: string;
  status: "running" | "completed" | "failed" | "cancelled";
  workflow: Workflow;
  approval: { hash: string; at: string; by: string };
  started_at: string;
  finished_at: string;
  step: string;
  error: string;
  counts: Record<string, number>;
  notes: { file: string; text: string }[];
  table_id: string;
  engine: string;
};

/** One approved check in Analysis Execution: its steps, their approval and every run. */
export type Analysis = {
  id: string;
  version: number;
  workflow: Workflow | null;
  earlier: Workflow[];
  approval: { hash: string; at: string; by: string } | null;
  proposal: { request: string; change: string; workflow: Workflow } | null;
  reply: string;
  runs: Run[];
  accepted_run_id: string;
  accepted_at: string;
  state: ExecutionState;
  check_changed: boolean;
  definition: { analytic_id: string; title: string; intent: string; evidence: string; tests: { id: string; title: string; path: string }[]; tables: { id: string; name: string }[] };
};

export type Rows = { columns: string[]; rows: (string | number | null)[][]; total: number };
