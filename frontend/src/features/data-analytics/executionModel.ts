import type { Analysis, ExecutionState, Run, Workflow } from "./executionTypes";

export const EXECUTION_STATE: Record<ExecutionState, { label: string; tone: "neutral" | "blue" | "amber" | "green" | "red" | "purple" }> = {
  to_prepare: { label: "Not started", tone: "neutral" },
  to_approve: { label: "Approve the steps", tone: "amber" },
  ready: { label: "Ready to run", tone: "blue" },
  running: { label: "Running", tone: "blue" },
  failed: { label: "Run failed", tone: "red" },
  check_result: { label: "Check the result", tone: "purple" },
  accepted: { label: "✓ Accepted", tone: "green" }
};

const count = (n: number) => n.toLocaleString("en-US");
export const plural = (n: number, word: string) => `${count(n)} ${word}${n === 1 ? "" : "s"}`;

type Test = { id: string; title: string };

/** Each check once, under its first audit test. */
export function byTest<T extends { tests?: Test[]; definition?: { tests: Test[] } }>(items: T[]): { id: string; title: string; items: T[] }[] {
  const groups = new Map<string, { id: string; title: string; items: T[] }>();
  for (const item of items) {
    const test = (item.tests ?? item.definition?.tests ?? [])[0] ?? { id: "", title: "Other checks" };
    if (!groups.has(test.id)) groups.set(test.id, { id: test.id, title: test.title, items: [] });
    groups.get(test.id)!.items.push(item);
  }
  return [...groups.values()];
}

/** The run to show: the accepted one, otherwise the latest that finished. */
export function shownRun(a: Analysis): Run | null {
  return a.runs.find((r) => r.id === a.accepted_run_id) ?? [...a.runs].reverse().find((r) => r.status === "completed") ?? null;
}

export const resultRows = (run: Run) => run.counts[run.workflow.steps[run.workflow.steps.length - 1].name] ?? 0;

/** The result in one sentence. "Possible": only the auditor can say that something is an exception. */
export function resultText(run: Run): string {
  const rows = resultRows(run);
  const population = run.counts[run.workflow.population] ?? 0;
  const checked = plural(population, "record");
  if (run.workflow.result === "list") return rows === population ? `${checked} listed` : `${plural(rows, "row")} from ${checked}`;
  return rows ? `${plural(rows, "possible exception")} in ${checked} checked` : `No exceptions in ${checked} checked`;
}

/** A short label for everything the steps read: files are A, B, C…, steps are 1, 2, 3… */
export function stepLabels(workflow: Workflow): Map<string, { label: string; title: string }> {
  const letter = (i: number): string => (i >= 26 ? letter(Math.floor(i / 26) - 1) : "") + String.fromCharCode(65 + (i % 26));
  return new Map([
    ...workflow.tables.map((t, i) => [t.name, { label: letter(i), title: t.file }] as const),
    ...workflow.steps.map((s, i) => [s.name, { label: String(i + 1), title: s.title }] as const)
  ]);
}

/** SQL written on one line, laid out for reading. Only the space between words changes; SQL that already has lines stays as it is. */
export function sqlLayout(sql: string): string {
  if (sql.trim().includes("\n")) return sql;
  const tokens = [...sql.trim().matchAll(/(\s*)('(?:[^']|'')*'|"(?:[^"]|"")*"|`[^`]*`|\[[^\]]*\]|--.*|\/\*.*?\*\/|\w+|[^\s\w])/g)].map((m) => ({ gap: m[1] ? " " : "", text: m[2], word: m[2].toUpperCase() }));
  // One frame per open bracket. Lines break only in a query, never inside a function call or a list of values.
  type Frame = { query: boolean; clause: string; indent: number; cases: number; between: boolean };
  const query = (indent: number): Frame => ({ query: true, clause: "", indent, cases: 0, between: false });
  const frames: Frame[] = [query(0)];
  let out = "";
  let fresh = true; // at the start of a line
  tokens.forEach(({ gap, text, word }, i) => {
    const frame = frames[frames.length - 1];
    const before = tokens[i - 1]?.word ?? "";
    const line = (indent: number) => { if (!fresh) { out += `\n${"  ".repeat(indent)}`; fresh = true; } };
    if (word === ")" && frames.length > 1) {
      frames.pop();
      if (frame.query) line(frame.indent - 1);
    } else if (frame.query) {
      const joined = /^(LEFT|RIGHT|FULL|INNER|CROSS|NATURAL|OUTER)$/;
      if (word === "CASE") frame.cases += 1;
      else if (frame.cases) {
        if (word === "WHEN" || word === "ELSE") line(frame.indent + 1 + frame.cases);
        if (word === "END") { line(frame.indent + frame.cases); frame.cases -= 1; }
      } else if (/^(WITH|SELECT|FROM|WHERE|GROUP|HAVING|WINDOW|ORDER|LIMIT|UNION|INTERSECT|EXCEPT|VALUES)$/.test(word) && !(word === "FROM" && before === "DISTINCT")) {
        line(frame.indent);
        frame.clause = word;
      } else if ((joined.test(word) || word === "JOIN") && !joined.test(before)) line(frame.indent);
      else if (word === "BETWEEN") frame.between = true;
      else if (word === "AND" && frame.between) frame.between = false;
      else if (word === "AND" || word === "OR") line(frame.indent + 1);
    }
    out += (fresh ? "" : gap) + text;
    fresh = false;
    if (word === "(") {
      const inner = /^(SELECT|WITH|VALUES)$/.test(tokens[i + 1]?.word ?? "");
      const base = frame.indent + (frame.query && frame.clause !== "WITH" && before !== "FROM" && before !== "JOIN" ? 1 : 0);
      frames.push(inner ? query(base + 1) : { ...query(base), query: false });
      if (inner) { out += `\n${"  ".repeat(base + 1)}`; fresh = true; }
    } else if (frame.query && !frame.cases && ((word === "SELECT" && tokens[i + 1]?.word !== "DISTINCT") || (word === "DISTINCT" && before === "SELECT") || (word === "," && frame.clause === "SELECT"))) {
      out += `\n${"  ".repeat(frame.indent + 1)}`;
      fresh = true;
    } else if (word === "," && frame.query && frame.clause === "WITH") {
      out += `\n${"  ".repeat(frame.indent)}`;
      fresh = true;
    }
  });
  return out;
}

export type SqlPart = { text: string; table?: string; read?: boolean; inside?: boolean };

/** The SQL cut at the tables it names. `read`: the place where a table is opened. `inside`: a helper table made within this SQL. */
export function sqlParts(sql: string, inputs: string[]): SqlPart[] {
  const helpers = new Set([...sql.matchAll(/(?:\bWITH(?:\s+RECURSIVE)?|,)\s*"?(\w+)"?\s*(?:\([^()]*\)\s*)?AS\s*\(/gi)].map((m) => m[1].toLowerCase()));
  const known = new Map(inputs.map((i) => [i.toLowerCase(), i]));
  const parts: SqlPart[] = [];
  let from = 0;
  // Texts and comments come first, so that a table name inside them is left alone.
  for (const m of sql.matchAll(/'(?:[^']|'')*'|--[^\n]*|\/\*[\s\S]*?\*\/|"[^"]+"|\w+/g)) {
    const key = m[0].replace(/^"|"$/g, "").toLowerCase();
    const inside = helpers.has(key);
    if (!inside && !known.has(key)) continue;
    const before = sql.slice(0, m.index);
    const read = /\b(?:FROM|JOIN)\s+$/i.test(before);
    if (!read && (/\.\s*$/.test(before) || !/^\s*\./.test(sql.slice(m.index + m[0].length)))) continue;
    if (m.index > from) parts.push({ text: sql.slice(from, m.index) });
    parts.push({ text: m[0], table: known.get(key) ?? key, read, inside });
    from = m.index + m[0].length;
  }
  if (from < sql.length) parts.push({ text: sql.slice(from) });
  return parts;
}

export type StepNode = { id: string; label: string; uses: string; title: string; text: string; count: number | null; kind: "data" | "step" | "result"; mark: "" | "New" | "Changed"; x: number; y: number };
export const STEP_W = 210;
export const STEP_H = 116;
const GAP_X = 56;
const GAP_Y = 18;

/** The result on the right; everything else one column before the first step that reads it, so that lines do not run behind other cards. */
export function stepMap(workflow: Workflow, counts: Record<string, number> = {}, before?: Workflow | null): { nodes: StepNode[]; edges: { id: string; source: string; target: string }[]; width: number; height: number } {
  const toEnd = new Map<string, number>();
  for (const s of [...workflow.steps].reverse()) for (const i of s.inputs) toEnd.set(i, Math.max(toEnd.get(i) ?? 0, (toEnd.get(s.name) ?? 0) + 1));
  const first = Math.max(0, ...toEnd.values());
  const column = new Map([...workflow.tables, ...workflow.steps].map((n) => [n.name, first - (toEnd.get(n.name) ?? 0)]));
  const filled: number[] = [];
  const place = (id: string) => {
    const c = column.get(id) ?? 0;
    const row = filled[c] ?? 0;
    filled[c] = row + 1;
    return { c, row };
  };
  const last = workflow.steps[workflow.steps.length - 1]?.name;
  const labels = stepLabels(workflow);
  const placed = [
    ...workflow.tables.map((t) => ({ id: t.name, title: t.file, text: "", kind: "data" as const, mark: "" as const, ...place(t.name) })),
    ...workflow.steps.map((s) => ({ id: s.name, title: s.title, text: s.summary, kind: s.name === last ? "result" as const : "step" as const, mark: stepChange(s.name, workflow, before), ...place(s.name) }))
  ];
  const tallest = Math.max(1, ...filled.map((n) => n ?? 0));
  const height = tallest * (STEP_H + GAP_Y) - GAP_Y;
  return {
    nodes: placed.map(({ c, row, ...n }) => ({ ...n, label: labels.get(n.id)?.label ?? "", uses: (workflow.steps.find((s) => s.name === n.id)?.inputs ?? []).map((i) => labels.get(i)?.label).join(", "), count: counts[n.id] ?? null, x: c * (STEP_W + GAP_X), y: (height - (filled[c] * (STEP_H + GAP_Y) - GAP_Y)) / 2 + row * (STEP_H + GAP_Y) })),
    edges: workflow.steps.flatMap((s) => s.inputs.map((i) => ({ id: `${i}>${s.name}`, source: i, target: s.name }))),
    width: filled.length * (STEP_W + GAP_X) - GAP_X,
    height
  };
}

/** What a suggestion does to a step, worked out from the steps themselves. */
export function stepChange(name: string, next: Workflow, before?: Workflow | null): "" | "New" | "Changed" {
  if (!before) return "";
  const now = next.steps.find((s) => s.name === name);
  const old = before.steps.find((s) => s.name === name);
  if (!old) return "New";
  return now && (now.sql !== old.sql || now.summary !== old.summary || now.title !== old.title) ? "Changed" : "";
}

export function changeList(next: Workflow, before: Workflow): string[] {
  const lines = next.steps.map((s) => ({ mark: stepChange(s.name, next, before), title: s.title })).filter((s) => s.mark).map((s) => `${s.mark}: ${s.title}`);
  return [...lines, ...before.steps.filter((s) => !next.steps.some((n) => n.name === s.name)).map((s) => `Removed: ${s.title}`)];
}
