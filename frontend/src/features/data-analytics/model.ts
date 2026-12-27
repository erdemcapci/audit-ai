import type { ActionType, Assessment, Change, Feasibility, Item, ItemRevision, Support, TableLink, TestState } from "./types";

/* Pure helpers: labels, the graph layout and the request text. No React here. */

export type Tone = "neutral" | "blue" | "amber" | "green" | "red" | "purple";

export const STATE: Record<TestState, { label: string; tone: Tone }> = {
  covered: { label: "Covered", tone: "green" },
  partly: { label: "Partly covered", tone: "amber" },
  no_data: { label: "Needs data", tone: "red" },
  not_analytics: { label: "Not for data analytics", tone: "neutral" },
  not_assessed: { label: "Not assessed", tone: "neutral" }
};
export const FEASIBILITY: Record<Exclude<Feasibility, "">, { label: string; tone: Tone; icon: string }> = {
  feasible: { label: "Possible now", tone: "green", icon: "✓" },
  partial: { label: "Partly possible", tone: "amber", icon: "◐" },
  blocked: { label: "Needs data", tone: "red", icon: "✕" },
  uncertain: { label: "Unclear", tone: "neutral", icon: "?" }
};
export const SUPPORT: Record<Support, { label: string; tone: Tone }> = {
  data: { label: "With data", tone: "green" },
  partial: { label: "Partly", tone: "amber" },
  gap: { label: "Gap", tone: "red" }
};
export const ACTION_TYPE: Record<Exclude<ActionType, "">, string> = {
  add_columns: "Add columns", extend_period: "Extend the period", new_table: "New table", clarify_rule: "Clarify a rule", question: "Question"
};
export const DATA_ACTIONS: ActionType[] = ["add_columns", "extend_period", "new_table", "clarify_rule"];
export const REQUEST_STATUS = { pending: "Pending", resolved: "Received", not_needed: "Not needed" } as const;

export const live = (items: Item[]) => items.filter((i) => !i.retired);
export const isApproved = (item: Item) => item.approved_revision === item.revision;

/* The map: one row (lane) per audit test, read from left to right. A check used by several tests is shown in each
   of them with the same number, so no line ever leaves its row. */

export type Filter = "all" | TestState;
export type MapKind = "test" | "data" | "check" | "need" | "note";
export type MapNode = {
  id: string; kind: MapKind; col: 0 | 1 | 2 | 3; y: number; num: string; title: string; text: string; tone: Tone;
  badge?: string; approval?: { label: string; tone: Tone }; tables?: string[]; warn?: string;
  select: string; // what a click opens
  itemId?: string; // the item shown, to find its repeats
};
export type MapEdge = { id: string; source: string; target: string };
export type CoverageMap = { nodes: MapNode[]; edges: MapEdge[]; lanes: { id: string; y: number; height: number }[] };

export const COLUMNS = ["Audit test", "Data", "Check", "Still needed"];
export const COL_WIDTH = [236, 196, 330, 236];
export const COL_X = [0, 280, 520, 894];
export const MAP_WIDTH = 1130;
export const CARD_H = 92;
const ROW = 104;
const LANE_GAP = 22;

/** Tests the data covers come first, those without data last. */
const ORDER: Record<TestState, number> = { covered: 0, partly: 1, no_data: 2, not_assessed: 3, not_analytics: 4 };
const RANK: Record<string, number> = { feasible: 0, partial: 1, uncertain: 2, blocked: 3 };

/** A selection is "test", "test/item" or "test/data:tables"; "/item" when it was opened from a list. */
export function parseSelection(selected: string | null): { testId: string; itemId: string; tableIds: string[] } {
  const [testId = "", rest = ""] = (selected ?? "").split("/");
  return rest.startsWith("data:") ? { testId, itemId: "", tableIds: rest.slice(5).split(",") } : { testId, itemId: rest, tableIds: [] };
}

/** Short numbers: T for tests, A for analytics, R for requests. Removed items keep theirs, so numbers never shift. */
export function numbers(a: Assessment): Map<string, string> {
  const result = new Map(a.test_ids.map((id, i) => [id, `T${i + 1}`]));
  const count = { A: 0, R: 0 };
  for (const item of a.items) {
    const letter = item.kind === "analytic" ? "A" : item.kind === "action" ? "R" : null;
    if (letter) result.set(item.id, `${letter}${++count[letter]}`);
  }
  return result;
}

export const isOpenRequest = (i: Item) => i.kind === "action" && !i.retired && (i.request_status || "pending") === "pending";

/** After a removal: what went, including the requests that only served it. */
export function removedText(a: Assessment): string {
  const now = new Map(a.items.map((i) => [i.id, i]));
  const gone = a.undo.filter((i) => !i.retired && now.get(i.id)?.retired);
  const main = gone.find((i) => i.kind === "analytic") ?? gone[0];
  if (!main) return "";
  return `Removed “${main.title || "this item"}”${gone.length > 1 ? ` and ${gone.length - 1} linked item${gone.length > 2 ? "s" : ""}` : ""}.`;
}

/** The whole assessment in one sentence. */
export function headline(a: Assessment): string {
  const shown = a.coverage.filter((c) => c.state !== "not_analytics").length;
  if (!shown) return "Data analytics does not help with any of these audit tests.";
  const n = (state: TestState) => a.coverage.filter((c) => c.state === state).length;
  const parts = [n("covered") ? `fully cover ${n("covered")}` : "", n("partly") ? `partly cover ${n("partly")}` : ""].filter(Boolean);
  const total = `${shown} audit test${shown === 1 ? "" : "s"}`;
  return parts.length ? `Your data can ${parts.join(" and ")} of ${total}.` : `Your data cannot cover any of ${total} yet.`;
}

/** Tests data analytics cannot help with are not on the map; they are only named below it. */
export function visibleTests(a: Assessment, filter: Filter, search = ""): string[] {
  const state = new Map(a.coverage.map((c) => [c.test_id, c.state]));
  const title = new Map(a.tests.map((t) => [t.id, `${t.title} ${t.path}`.toLowerCase()]));
  const num = numbers(a);
  const words = search.trim().toLowerCase();
  return a.test_ids.filter((t) => state.get(t) !== "not_analytics" && (filter === "all" || (state.get(t) ?? "not_assessed") === filter)
    && (!words || num.get(t)?.toLowerCase() === words || (title.get(t) ?? "").includes(words)))
    .sort((p, q) => ORDER[state.get(p) ?? "not_assessed"] - ORDER[state.get(q) ?? "not_assessed"]);
}

export function buildMap(a: Assessment, filter: Filter, search = ""): CoverageMap {
  const items = live(a.items);
  const num = numbers(a);
  const tableName = new Map(a.tables.map((t) => [t.id, t.name]));
  const order = a.tables.map((t) => t.id);
  const gone = new Set(a.missing_table_ids);
  const warnings = new Map<string, string>([...a.unlinked_ids.map((id) => [id, "Tables not linked"]), ...a.affected_ids.map((id) => [id, "Table no longer selected"])] as [string, string][]);
  const nodes: MapNode[] = [];
  const edges: MapEdge[] = [];
  const lanes: CoverageMap["lanes"] = [];
  const join = (source: string, target: string) => edges.push({ id: `${source}>${target}`, source, target });
  let y = 0;

  for (const testId of visibleTests(a, filter, search)) {
    const test = a.tests.find((t) => t.id === testId);
    const cov = a.coverage.find((c) => c.test_id === testId);
    const state = STATE[cov?.state ?? "not_assessed"];
    const linked = items.filter((i) => i.test_ids.includes(testId));
    const top = y;
    nodes.push({ id: testId, kind: "test", col: 0, y, num: num.get(testId) ?? "", title: test?.title ?? "Test", text: "", tone: state.tone, badge: state.label, select: testId,
      approval: newDataMayHelp(a, testId) ? { label: "✓ New data", tone: "purple" } : cov?.approved ? { label: "✓ Approved", tone: "green" } : cov?.changed ? { label: "Changed", tone: "amber" } : undefined,
      warn: test && !test.in_plan ? "Not in the plan" : undefined });

    const rank = (i: Item) => RANK[i.status || "uncertain"];
    const checks = linked.filter((i) => i.kind === "analytic").sort((p, q) => rank(p) - rank(q));
    // Checks on the same tables share one data card. Rows run from possible now to needs data.
    const groups = new Map<string, Item[]>();
    for (const check of checks) {
      const key = order.filter((t) => check.columns.some((c) => c.table === t)).join(",");
      groups.set(key, [...(groups.get(key) ?? []), check]);
    }
    const shown = new Set(checks.map((c) => c.id));
    const requests = linked.filter((i) => i.kind === "action" && i.request_status !== "not_needed");

    for (const [key, group] of [...groups].sort(([p], [q]) => Number(!p) - Number(!q))) {
      const dataId = `${testId}/data:${key}`;
      if (key) {
        const ids = key.split(",");
        nodes.push({ id: dataId, kind: "data", col: 1, y, num: "", title: "", text: "", tone: "neutral", tables: ids.map((t) => tableName.get(t) ?? "Unknown table"), select: dataId,
          warn: ids.some((t) => gone.has(t)) ? "File not stored" : undefined });
        join(testId, dataId);
      }
      for (const check of group) {
        const id = `${testId}/${check.id}`;
        const f = FEASIBILITY[check.status || "uncertain"];
        nodes.push({ id, kind: "check", col: 2, y, num: num.get(check.id) ?? "", title: check.title, text: check.text, tone: f.tone, badge: `${f.icon} ${f.label}`, select: id, itemId: check.id, warn: warnings.get(check.id) });
        join(key ? dataId : testId, id);
        const needs = requests.filter((r) => r.for_ids.includes(check.id));
        needs.forEach((r, i) => {
          const needId = `${id}/${r.id}`;
          nodes.push(needNode(r, needId, testId, y + i * ROW, num));
          join(id, needId);
        });
        if (!needs.length && check.missing.length) {
          nodes.push({ id: `${id}/missing`, kind: "note", col: 3, y, num: "", title: "Missing", text: check.missing.join(", "), tone: "amber", select: id });
          join(id, `${id}/missing`);
        }
        y += Math.max(1, needs.length) * ROW;
      }
    }
    for (const r of requests.filter((i) => !i.for_ids.some((f) => shown.has(f)))) {
      const needId = `${testId}/loose/${r.id}`;
      nodes.push(needNode(r, needId, testId, y, num));
      join(testId, needId);
      y += ROW;
    }
    if (y === top) {
      const text = linked.some((i) => i.kind === "scope") ? "No check yet. Ask the AI or add one." : "Run again to include this test.";
      nodes.push({ id: `${testId}/none`, kind: "note", col: 2, y, num: "", title: "Nothing here yet", text, tone: "neutral", select: testId });
      join(testId, `${testId}/none`);
      y += ROW;
    }
    lanes.push({ id: testId, y: top, height: y - top - (ROW - CARD_H) });
    y += LANE_GAP;
  }
  return { nodes, edges, lanes };
}

function needNode(r: Item, id: string, testId: string, y: number, num: Map<string, string>): MapNode {
  const done = r.request_status === "resolved";
  return { id, kind: "need", col: 3, y, num: num.get(r.id) ?? "", title: r.title, text: "", tone: done ? "green" : "amber",
    badge: done ? "✓ Received" : DATA_ACTIONS.includes(r.action_type) ? "Ask for data" : ACTION_TYPE[r.action_type || "question"], select: `${testId}/${r.id}`, itemId: r.id };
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
    if (tests.length && tests.length <= 3) lines.push(`   For: ${tests.join("; ")}`);
    (DATA_ACTIONS.includes(first.action_type) ? data : other).push(lines.join("\n"));
  }
  const numbered = (list: string[], start: number) => list.map((text, i) => `${start + i}. ${text}`).join("\n\n");
  const parts = ["Hello,", "", "For our audit we would need the following. Please let us know if anything is unclear.", ""];
  if (data.length) parts.push("Data", "", numbered(data, 1), "");
  if (other.length) parts.push("Questions", "", numbered(other, data.length + 1), "");
  parts.push("Thank you.");
  return parts.join("\n");
}

/** Titles of linked items, each once. Requirements are kept per test, so a shared analytic can link several with the same wording. */
export function linkedTitles(a: Assessment, ids: string[]): string[] {
  const counts = new Map<string, number>();
  for (const id of ids) {
    const found = a.items.find((i) => i.id === id && !i.retired);
    if (found?.title) counts.set(found.title, (counts.get(found.title) ?? 0) + 1);
  }
  return [...counts].map(([title, tests]) => (tests > 1 ? `${title} (${tests} tests)` : title));
}

/** One link in words, for example "EKKO.csv › EBELN = EKPO.csv › EBELN (98% match)". */
export function linkText(a: Assessment, link: TableLink): string {
  const name = (id: string) => a.tables.find((t) => t.id === id)?.name ?? "Unknown table";
  if (link.kind === "same_columns") return `${name(link.left.table)} and ${name(link.right.table)} have the same columns and can be stacked`;
  return `${name(link.left.table)} › ${link.left.column} = ${name(link.right.table)} › ${link.right.column} (${Math.round(link.match_percent)}% match${link.ignore_zeros ? ", ignoring leading zeros" : ""})`;
}

/** Selected tables without a link to any other. */
export function unlinkedTables(a: Assessment): string[] {
  const linked = new Set(a.table_links.flatMap((l) => [l.left.table, l.right.table]));
  return a.tables.filter((t) => !linked.has(t.id)).map((t) => t.name);
}

/** Approved tests with an open gap that were left alone when tables were added. */
export function newDataMayHelp(a: Assessment, testId: string): boolean {
  const c = a.coverage.find((x) => x.test_id === testId);
  return Boolean(c?.approved && (c.state === "partly" || c.state === "no_data") && a.new_data_ids.includes(testId));
}

/** Approved checks that can run on the selected data. */
export function readyAnalytics(a: Assessment): Item[] {
  const blocked = new Set([...a.affected_ids, ...a.unlinked_ids]);
  return live(a.items).filter((i) => i.kind === "analytic" && i.status === "feasible" && isApproved(i) && !blocked.has(i.id));
}

/** "T2, T5, T9 and 4 more" */
export function testNumbers(num: Map<string, string>, ids: string[], limit = 8): string {
  const list = ids.map((id) => num.get(id)).filter(Boolean);
  return list.slice(0, limit).join(", ") + (list.length > limit ? ` and ${list.length - limit} more` : "");
}

/** One line of an item's history: when, what, and by whom, with the AI model. */
export function revisionText(h: ItemRevision): string {
  const at = new Date(h.at).toLocaleString("en-GB", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
  const by = h.source === "auditor" ? "auditor" : h.model === "deterministic-demo" ? "demo mode (no AI)" : h.model ? `AI (${h.model})` : "AI";
  return `${at} · ${{ ADD: "Added", UPDATE: "Changed", RETIRE: "Removed" }[h.op]} by ${by}`;
}

/** One line of the suggested changes: a check with the requests that only serve it, or a change that stands alone. */
export type ChangeRow = { change: Change; requests: Change[] };

/** What the auditor decides on, apart from the bookkeeping around it (what to show, wording), which follows the decision. */
export function changeRows(a: Pick<Assessment, "pending" | "items">): { rows: ChangeRow[]; background: Change[] } {
  const current = new Map(a.items.map((i) => [i.id, i]));
  const checks = a.pending.filter((c) => c.kind === "analytic");
  const servedBy = (c: Change) => c.content?.for_ids ?? current.get(c.item_id)?.for_ids ?? [];
  const attached = (c: Change) => c.kind === "action" && checks.some((check) => servedBy(c).includes(check.item_id));
  const small = (c: Change) => (c.kind === "scope" && (c.op === "ADD" || c.content?.relevance === current.get(c.item_id)?.relevance)) || (c.kind === "requirement" && c.op !== "RETIRE" && checks.length > 0);
  const main = a.pending.filter((c) => !attached(c) && !small(c));
  if (!main.length) return { rows: a.pending.map((change) => ({ change, requests: [] })), background: [] };
  return {
    rows: main.map((change) => ({ change, requests: a.pending.filter((c) => attached(c) && servedBy(c).includes(change.item_id)) })),
    background: a.pending.filter(small),
  };
}

/** Every change to accept when these rows are ticked. A thing to show goes with the checks that show it. */
export function acceptedChanges(a: Pick<Assessment, "pending" | "items">, ticked: string[]): string[] {
  const { rows, background } = changeRows(a);
  const accepted = rows.filter((r) => ticked.includes(r.change.id));
  const result = new Set(accepted.flatMap((r) => [r.change.id, ...r.requests.map((c) => c.id)]));
  for (const c of background) {
    const users = rows.filter((r) => r.change.content?.requirement_ids.includes(c.item_id));
    if ((users.length ? users : rows).some((r) => accepted.includes(r))) result.add(c.id);
  }
  return a.pending.map((c) => c.id).filter((id) => result.has(id));
}

/** "3 (latest) · 26 Dec, 19:43 · 6 tables" */
export function versionLabel(run: { number: number; created_at: string; tables: number }, latest: boolean): string {
  const at = new Date(run.created_at).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  return `${run.number}${latest ? " (latest)" : ""} · ${at} · ${run.tables} table${run.tables === 1 ? "" : "s"}`;
}
