import type { ActionType, Assessment, Feasibility, Item, Support, TestCoverage, TestState } from "./types";

/* Pure helpers: labels, the graph layout and the request text. No React here. */

export type Tone = "neutral" | "blue" | "amber" | "green" | "red" | "purple";

export const STATE: Record<TestState, { label: string; tone: Tone }> = {
  covered: { label: "Covered by data", tone: "green" },
  partly: { label: "Partly covered", tone: "amber" },
  no_data: { label: "No data yet", tone: "red" },
  not_analytics: { label: "Not an analytics test", tone: "blue" },
  not_assessed: { label: "Not assessed", tone: "neutral" }
};
export const FEASIBILITY: Record<Exclude<Feasibility, "">, { label: string; tone: Tone; icon: string }> = {
  feasible: { label: "Feasible", tone: "green", icon: "✓" },
  partial: { label: "Partial", tone: "amber", icon: "◐" },
  blocked: { label: "Blocked: data missing", tone: "red", icon: "✕" },
  uncertain: { label: "Uncertain", tone: "neutral", icon: "?" }
};
export const SUPPORT: Record<Support, { label: string; tone: Tone }> = {
  data: { label: "Supported by data", tone: "green" },
  partial: { label: "Partly", tone: "amber" },
  manual: { label: "Manual work", tone: "blue" },
  gap: { label: "Gap", tone: "red" }
};
export const ACTION_TYPE: Record<Exclude<ActionType, "">, string> = {
  add_columns: "Add columns", extend_period: "Extend the period", new_table: "New table", clarify_rule: "Clarify a rule",
  question: "Question", document: "Document", interview: "Interview", inspection: "Inspection"
};
export const DATA_ACTIONS: ActionType[] = ["add_columns", "extend_period", "new_table", "clarify_rule"];
export const REQUEST_STATUS = { pending: "Pending", resolved: "Resolved", not_needed: "No longer needed" } as const;

export const live = (items: Item[]) => items.filter((i) => !i.retired);
export const isApproved = (item: Item) => item.approved_revision === item.revision;

export function approvalLabel(item: Item): { label: string; tone: Tone } {
  if (isApproved(item)) return { label: "Approved", tone: "green" };
  if (item.approved_revision) return { label: "Changed since approval", tone: "amber" };
  return { label: "To review", tone: "neutral" };
}

export function coverageText(c: TestCoverage | undefined): string {
  if (!c) return "Not assessed";
  if (c.state === "not_assessed" || c.state === "not_analytics") return STATE[c.state].label;
  if (!c.total) return "No requirements yet";
  const extra = [c.partial ? `${c.partial} partly` : "", c.manual ? `${c.manual} manual` : "", c.gaps ? `${c.gaps} gap${c.gaps === 1 ? "" : "s"}` : ""].filter(Boolean);
  return `${c.supported} of ${c.total} requirements supported by data${extra.length ? ` · ${extra.join(", ")}` : ""}`;
}

/** Where an item sits: available analytics, additional procedures, or information & actions. */
export function column(item: Item): 2 | 3 | 4 | null {
  if (item.kind === "analytic") return item.status === "feasible" ? 2 : 3;
  if (item.kind === "procedure") return 3;
  if (item.kind === "action") return 4;
  return null;
}

export type NodeKind = "table" | "test" | "analytic" | "procedure" | "action";
export type GraphNode = { id: string; kind: NodeKind; col: number; x: number; y: number; title: string; subtitle: string; badges: { label: string; tone: Tone }[]; warn?: string };
export type EdgeKind = "data" | "supports" | "additional" | "requires" | "conditional" | "follow_up" | "related";
export type GraphEdge = { id: string; source: string; target: string; kind: EdgeKind };
export type Filter = "relevant" | "all";

export const COLUMNS = ["Available data", "Audit tests", "Available analytics", "Additional procedures", "Information & actions"];
export const COL_X = 270;
export const ROW_Y = 104;

const RELEVANT: TestState[] = ["no_data", "partly", "covered"];

export function visibleTests(a: Assessment, filter: Filter, focus: string | null): string[] {
  const state = new Map(a.coverage.map((c) => [c.test_id, c.state]));
  if (focus) return a.test_ids.filter((t) => t === focus);
  return a.test_ids.filter((t) => filter === "all" || RELEVANT.includes(state.get(t) ?? "not_assessed"));
}

export function buildGraph(a: Assessment, filter: Filter, focus: string | null): { nodes: GraphNode[]; edges: GraphEdge[] } {
  const items = live(a.items);
  const byId = new Map(items.map((i) => [i.id, i]));
  const coverage = new Map(a.coverage.map((c) => [c.test_id, c]));
  const tests = new Map(a.tests.map((t) => [t.id, t]));
  const shownTests = visibleTests(a, filter, focus);
  const nodes: GraphNode[] = [];
  const edges: GraphEdge[] = [];
  const placed = new Set<string>();
  const cursor = [0, 0, 0, 0, 0];
  const affected = new Set(a.affected_ids);
  const missingFiles = new Set(a.missing_table_ids);

  const place = (node: Omit<GraphNode, "x" | "y">, top: number) => {
    const y = Math.max(cursor[node.col], top);
    nodes.push({ ...node, x: node.col * COL_X, y });
    cursor[node.col] = y + ROW_Y;
    placed.add(node.id);
  };
  const edge = (source: string, target: string, kind: EdgeKind) => {
    if (!edges.some((e) => e.source === source && e.target === target)) edges.push({ id: `${source}->${target}`, source, target, kind });
  };

  for (const t of a.tables) {
    place({ id: t.id, kind: "table", col: 0, title: t.name, subtitle: `${t.rows.toLocaleString("en-US")} rows · ${t.columns.length} columns`, badges: [],
      warn: missingFiles.has(t.id) ? "File no longer stored" : undefined }, 0);
  }
  for (const testId of shownTests) {
    const test = tests.get(testId);
    const cov = coverage.get(testId);
    const linked = items.filter((i) => i.test_ids.includes(testId) && column(i) !== null);
    const top = Math.max(cursor[1], cursor[2], cursor[3], cursor[4]);
    const testItems = items.filter((i) => i.test_ids.includes(testId));
    const approval = testItems.length ? (cov?.approved ? { label: "Approved", tone: "green" as Tone } : cov?.changed ? { label: "Changed", tone: "amber" as Tone } : { label: "To review", tone: "neutral" as Tone }) : null;
    place({ id: testId, kind: "test", col: 1, title: test?.title ?? "Test", subtitle: coverageText(cov),
      badges: [STATE[cov?.state ?? "not_assessed"], ...(approval ? [approval] : [])], warn: test && !test.in_plan ? "Removed from the audit plan" : undefined }, top);
    for (const item of linked.sort((x, y) => (column(x) ?? 0) - (column(y) ?? 0))) {
      const col = column(item)!;
      if (!placed.has(item.id)) place(itemNode(item, col, affected.has(item.id)), top);
      if (item.kind === "action") {
        const sources = item.for_ids.filter((f) => byId.has(f));
        if (!sources.length) edge(testId, item.id, "related");
      } else if (item.kind === "procedure" && item.procedure_type === "follow_up" && item.after_id && byId.has(item.after_id)) {
        edge(item.after_id, item.id, "follow_up");
      } else {
        edge(testId, item.id, col === 2 ? "supports" : "additional");
      }
      for (const c of item.kind === "analytic" ? item.columns : []) edge(c.table, testId, "data");
    }
  }
  const shown = new Set(nodes.map((n) => n.id));
  for (const item of items) {
    if (item.kind !== "action" || !shown.has(item.id)) continue;
    for (const source of item.for_ids) if (shown.has(source)) edge(source, item.id, item.conditional ? "conditional" : "requires");
  }
  return { nodes, edges: edges.filter((e) => shown.has(e.source) && shown.has(e.target)) };
}

function itemNode(item: Item, col: number, affected: boolean): Omit<GraphNode, "x" | "y"> {
  const approval = approvalLabel(item);
  if (item.kind === "analytic") {
    const f = FEASIBILITY[item.status || "uncertain"];
    return { id: item.id, kind: "analytic", col, title: item.title, subtitle: item.missing.length ? `Missing: ${item.missing.join(", ")}` : item.text,
      badges: [{ label: `${f.icon} ${f.label}`, tone: f.tone }, approval], warn: affected ? "Uses a table that is no longer selected" : undefined };
  }
  if (item.kind === "procedure") {
    const followUp = item.procedure_type === "follow_up";
    return { id: item.id, kind: "procedure", col, title: item.title, subtitle: item.text,
      badges: [followUp ? { label: "↪ Follow-up, if exceptions", tone: "purple" } : { label: "✋ Manual procedure", tone: "blue" }, approval] };
  }
  const status = item.request_status || "pending";
  return { id: item.id, kind: "action", col, title: item.title, subtitle: item.fields || item.rationale,
    badges: [{ label: ACTION_TYPE[item.action_type || "question"], tone: "neutral" },
      { label: item.conditional ? "Only if needed" : REQUEST_STATUS[status], tone: status === "resolved" ? "green" : item.conditional ? "purple" : "red" }] };
}

/** Everything joined to the selected node, following edges forward and backward. */
export function connected(edges: GraphEdge[], selected: string | null): Set<string> | null {
  if (!selected) return null;
  const found = new Set([selected]);
  const walk = (key: string, forward: boolean) => {
    for (const e of edges) {
      const [here, next] = forward ? [e.source, e.target] : [e.target, e.source];
      if (here === key && !found.has(next)) {
        found.add(next);
        walk(next, forward);
      }
    }
  };
  walk(selected, true);
  walk(selected, false);
  return found;
}

/** A plain-language request, one line per distinct request; equal requests across tests are merged. */
export function draftRequest(a: Assessment, ids: string[]): string {
  const titles = new Map(a.tests.map((t) => [t.id, t.title]));
  const groups = new Map<string, Item[]>();
  for (const item of live(a.items).filter((i) => ids.includes(i.id))) {
    const key = `${item.action_type}|${item.title.trim().toLowerCase()}`;
    groups.set(key, [...(groups.get(key) ?? []), item]);
  }
  const data: string[] = [];
  const other: string[] = [];
  for (const group of groups.values()) {
    const first = group[0];
    const tests = [...new Set(group.flatMap((i) => i.test_ids))].map((t) => titles.get(t)).filter(Boolean);
    const lines = [first.title];
    const fields = [...new Set(group.map((i) => i.fields).filter(Boolean))];
    const periods = [...new Set(group.map((i) => i.period).filter(Boolean))];
    if (fields.length) lines.push(`   Fields: ${fields.join("; ")}`);
    if (periods.length) lines.push(`   Period: ${periods.join("; ")}`);
    if (first.rationale) lines.push(`   Why: ${first.rationale}`);
    if (tests.length) lines.push(`   For: ${tests.join("; ")}`);
    (DATA_ACTIONS.includes(first.action_type) ? data : other).push(lines.join("\n"));
  }
  const numbered = (list: string[], start: number) => list.map((text, i) => `${start + i}. ${text}`).join("\n\n");
  const parts = ["Hello,", "", "For our audit we would need the following. Please let us know if anything is unclear.", ""];
  if (data.length) parts.push("Data", "", numbered(data, 1), "");
  if (other.length) parts.push("Questions, documents and other requests", "", numbered(other, data.length + 1), "");
  parts.push("Thank you.");
  return parts.join("\n");
}
