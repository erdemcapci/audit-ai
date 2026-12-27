import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { after, before, test } from "node:test";
import { createServer } from "vite";

/* Data Analytics 3A: the graph layout and filters, the request text, and the feature's import boundary. */

let server, model;
before(async () => {
  server = await createServer({ configFile: false, logLevel: "silent", optimizeDeps: { noDiscovery: true, entries: [] }, server: { middlewareMode: true, ws: false }, appType: "custom" });
  model = await server.ssrLoadModule("/src/features/data-analytics/model.ts");
});
after(async () => { await server?.close(); });

const blank = { test_ids: [], title: "", text: "", rationale: "", relevance: "", status: "", requirement_ids: [], columns: [], missing: [], evidence: "", priority: "", action_type: "", for_ids: [], fields: "", period: "" };
const item = (id, kind, fields) => ({ ...blank, id, kind, revision: 1, approved_revision: 0, approved_at: "", retired: false, source: "ai", request_status: kind === "action" ? "pending" : "", history: [], ...fields });
const cov = (test_id, state, extra = {}) => ({ test_id, state, requirements: [], supported: 0, partial: 0, gaps: 0, total: 0, approved: false, changed: false, ...extra });
const assessment = {
  id: "as", created_at: "", updated_at: "", version: 3, table_ids: ["D1", "D2"], test_ids: ["t1", "t2", "t3"], context: "", pending: [], pending_source: "", pending_summary: "",
  provider: "demo", model: "", demo: true, summary: "", extras: [], unused: {}, events: [], missing_table_ids: ["D2"], stale_ids: [], new_data_ids: [], previous_id: "", runs: [], affected_ids: [], table_links: [], item_links: {}, unlinked_ids: [], columns_left_out: {}, handed_off: {},
  totals: {},
  tables: [{ id: "D1", name: "invoices.csv", rows: 10, columns: [], profiled_rows: 10, added_at: "" }, { id: "D2", name: "vendors.csv", rows: 5, columns: [], profiled_rows: 5, added_at: "" }],
  tests: [{ id: "t1", title: "Duplicates", path: "AP › Valid › Fraud", workstream: "AP", in_plan: true }, { id: "t2", title: "Approval limits", path: "", workstream: "AP", in_plan: true },
    { id: "t3", title: "Walkthrough", path: "", workstream: "AP", in_plan: true }],
  coverage: [cov("t1", "covered", { supported: 1, total: 1 }), cov("t2", "partly", { supported: 1, partial: 1, gaps: 1, total: 3 }), cov("t3", "not_analytics")],
  items: [
    item("s1", "scope", { test_ids: ["t1"], relevance: "analytics" }),
    item("a1", "analytic", { test_ids: ["t1", "t2"], title: "Duplicate invoices", status: "feasible", columns: [{ table: "D1", column: "amount" }, { table: "D2", column: "vendor" }] }),
    item("a2", "analytic", { test_ids: ["t2"], title: "Approver check", status: "blocked", missing: ["approver"] }),
    item("q1", "action", { test_ids: ["t2"], title: "Approval matrix", action_type: "new_table", fields: "approver, limit", for_ids: ["a2"], rationale: "Needed for the approver check." }),
    item("q2", "action", { test_ids: ["t1"], title: "Approval matrix", action_type: "new_table", fields: "approver, limit" }),
    item("q3", "action", { test_ids: ["t1"], title: "Was it paid twice?", action_type: "question", for_ids: ["a1"] }),
    item("x1", "analytic", { test_ids: ["t1"], title: "Old check", status: "feasible", retired: true })
  ]
};

const row = (map, test) => map.nodes.filter((n) => n.id === test || n.id.startsWith(`${test}/`));

test("each test has its own row: test, data, check, still needed; no line leaves the row", () => {
  const map = model.buildMap(assessment, "all");
  assert.deepEqual(row(map, "t2").map((n) => [n.kind, n.col, n.id]), [
    ["test", 0, "t2"], ["data", 1, "t2/data:D1,D2"], ["check", 2, "t2/a1"], ["check", 2, "t2/a2"], ["need", 3, "t2/a2/q1"]]);
  assert.deepEqual(map.nodes.find((n) => n.id === "t2/data:D1,D2").tables, ["invoices.csv", "vendors.csv"]); // two tables, one card
  for (const e of map.edges) assert.equal(e.source.split("/")[0], e.target.split("/")[0]);
  // The blocked check has no data of its own, so it hangs on the test.
  assert.ok(map.edges.some((e) => e.source === "t2" && e.target === "t2/a2"));
  assert.ok(map.edges.some((e) => e.source === "t2/a2" && e.target === "t2/a2/q1"));
  assert.equal(map.nodes.find((n) => n.id === "t1/data:D1,D2").warn, "File not stored");
});

test("an approved test with an open gap says when tables were added after it", () => {
  const coverage = assessment.coverage.map((c) => ({ ...c, approved: true }));
  const label = (id, extra) => model.buildMap({ ...assessment, coverage, ...extra }, "all").nodes.find((n) => n.id === id).approval.label;
  assert.equal(label("t2", {}), "✓ Approved");
  assert.equal(label("t2", { new_data_ids: ["t1", "t2"] }), "✓ New data");
  assert.equal(label("t1", { new_data_ids: ["t1", "t2"] }), "✓ Approved"); // already covered
});

test("cards never overlap", () => {
  const { nodes, lanes } = model.buildMap(assessment, "all");
  for (const col of [0, 1, 2, 3]) {
    const ys = nodes.filter((n) => n.col === col).map((n) => n.y).sort((p, q) => p - q);
    ys.slice(1).forEach((y, i) => assert.ok(y - ys[i] >= model.CARD_H));
  }
  lanes.slice(1).forEach((l, i) => assert.ok(l.y > lanes[i].y + lanes[i].height));
});

test("a check used by several tests is repeated with the same number, and removed items keep theirs", () => {
  const map = model.buildMap(assessment, "all");
  assert.deepEqual(map.nodes.filter((n) => n.itemId === "a1").map((n) => [n.id, n.num]), [["t1/a1", "A1"], ["t2/a1", "A1"]]);
  const num = model.numbers({ ...assessment, items: assessment.items.map((i) => (i.id === "a1" ? { ...i, retired: true } : i)) });
  assert.equal(num.get("a2"), "A2");
  assert.equal(num.get("t3"), "T3");
  assert.equal(model.testNumbers(num, ["t1", "t2", "t3"], 2), "T1, T2 and 1 more");
});

test("a request without a check still shows", () => {
  assert.ok(model.buildMap(assessment, "all").nodes.some((n) => n.id === "t1/loose/q2"));
});

test("a missing field without a request is still shown, and a test data analytics cannot help with is not", () => {
  const items = assessment.items.filter((i) => i.id !== "q1");
  const map = model.buildMap({ ...assessment, items }, "all");
  assert.equal(map.nodes.find((n) => n.id === "t2/a2/missing").text, "approver");
  assert.deepEqual(map.lanes.map((l) => l.id), ["t1", "t2"]);
});

test("tests are filtered by state, name or number", () => {
  assert.deepEqual(model.visibleTests(assessment, "all"), ["t1", "t2"]);
  assert.deepEqual(model.visibleTests(assessment, "partly"), ["t2"]);
  const worse = { ...assessment, coverage: [cov("t1", "no_data"), cov("t2", "partly"), cov("t3", "covered")] };
  assert.deepEqual(model.visibleTests(worse, "all"), ["t3", "t2", "t1"]); // what works comes first
  assert.deepEqual(model.visibleTests(assessment, "all", "limits"), ["t2"]);
  assert.deepEqual(model.visibleTests(assessment, "all", "T2"), ["t2"]);
});

test("the headline says it in one sentence", () => {
  assert.equal(model.headline(assessment), "Your data can fully cover 1 and partly cover 1 of 2 audit tests.");
  assert.equal(model.headline({ ...assessment, items: [], coverage: [cov("t3", "no_data")] }), "Your data cannot cover any of 1 audit test yet.");
});

test("a click is read back as a test, an item or tables", () => {
  assert.deepEqual(model.parseSelection("t1/a1"), { testId: "t1", itemId: "a1", tableIds: [] });
  assert.deepEqual(model.parseSelection("/q1"), { testId: "", itemId: "q1", tableIds: [] });
  assert.deepEqual(model.parseSelection("t1/data:D1,D2"), { testId: "t1", itemId: "", tableIds: ["D1", "D2"] });
});

test("only approved possible checks on fitting tables are ready to run", () => {
  const ok = { ...assessment, items: assessment.items.map((i) => (i.id === "a1" ? { ...i, approved_revision: 1 } : i)) };
  assert.deepEqual(model.readyAnalytics(assessment), []);
  assert.deepEqual(model.readyAnalytics(ok).map((i) => i.id), ["a1"]);
  assert.deepEqual(model.readyAnalytics({ ...ok, unlinked_ids: ["a1"] }), []);
});

test("the request text merges equal requests across tests and splits data from questions", () => {
  const text = model.draftRequest(assessment, ["q1", "q2", "q3"]);
  assert.equal(text.match(/Approval matrix/g).length, 1);
  assert.match(text, /For: Approval limits; Duplicates/);
  assert.match(text, /Data\n\n1\. Approval matrix\n   Fields: approver, limit/);
  assert.match(text, /Questions\n\n2\. Was it paid twice\?/);
});

test("after a removal, the note names the check and counts what went with it", () => {
  const gone = ["a1", "q3"];
  const a = { ...assessment, undo: assessment.items.filter((i) => gone.includes(i.id) || i.id === "q1"), items: assessment.items.map((i) => (gone.includes(i.id) ? { ...i, retired: true } : i)) };
  assert.equal(model.removedText(a), "Removed “Duplicate invoices” and 1 linked item.");
  assert.equal(model.removedText({ ...assessment, undo: [] }), "");
});

test("linked titles are listed once, with how many tests share the wording", () => {
  const a = { ...assessment, items: [...assessment.items,
    item("r1", "requirement", { test_ids: ["t1"], title: "Recorded in the right period" }),
    item("r2", "requirement", { test_ids: ["t2"], title: "Recorded in the right period" }),
    item("r3", "requirement", { test_ids: ["t2"], title: "Approved by an authorised person" })] };
  assert.deepEqual(model.linkedTitles(a, ["r1", "r2", "r3"]), ["Recorded in the right period (2 tests)", "Approved by an authorised person"]);
  assert.deepEqual(model.linkedTitles(a, ["a1", "x1"]), ["Duplicate invoices"]);
});

test("links between tables are shown in words, and tables without one are named", () => {
  const link = { left: { table: "D1", column: "vendor_id" }, right: { table: "D2", column: "id" }, kind: "key", match_percent: 97.6, ignore_zeros: true, source: "found" };
  assert.equal(model.linkText(assessment, link), "invoices.csv › vendor_id = vendors.csv › id (98% match, ignoring leading zeros)");
  assert.match(model.linkText(assessment, { ...link, kind: "same_columns" }), /can be stacked/);
  assert.deepEqual(model.unlinkedTables(assessment), ["invoices.csv", "vendors.csv"]);
  assert.deepEqual(model.unlinkedTables({ ...assessment, table_links: [link] }), []);
  const { nodes } = model.buildMap({ ...assessment, unlinked_ids: ["a1"] }, "all");
  assert.equal(nodes.find((n) => n.id === "t1/a1").warn, "Tables not linked");
});

test("the feature imports no other feature, and only the workspace imports it", () => {
  const src = new URL("../src/", import.meta.url).pathname;
  const files = (dir) => readdirSync(dir).flatMap((name) => statSync(join(dir, name)).isDirectory() ? files(join(dir, name)) : /\.(ts|tsx)$/.test(name) ? [join(dir, name)] : []);
  for (const file of files(src)) {
    const rel = relative(src, file);
    const imports = [...readFileSync(file, "utf8").matchAll(/from\s+"([^"]+)"/g)].map((m) => m[1]);
    if (rel.startsWith("features/data-analytics/")) {
      assert.ok(!imports.some((i) => i.includes("features/") || (i.startsWith("../") && !i.startsWith("../../"))), rel);
    } else if (imports.some((i) => i.includes("data-analytics"))) {
      assert.equal(rel, "screens/AuditWorkspace.tsx");
    }
  }
});

test("the history says when and which model", () => {
  const h = { revision: 1, op: "ADD", source: "ai", reason: "", at: "2026-12-25T14:00:48", content: blank };
  assert.match(model.revisionText({ ...h, model: "gpt-5.6-terra" }), /25 Dec 2026.*14:00 · Added by AI \(gpt-5\.6-terra\)$/);
  assert.match(model.revisionText({ ...h, model: "deterministic-demo" }), /Added by demo mode \(no AI\)$/);
  assert.match(model.revisionText({ ...h, op: "UPDATE", source: "auditor" }), /Changed by auditor$/);
});

test("suggested changes: one row per check, its request inside, the rest follows the decision", () => {
  const change = (id, kind, item_id, fields, op = "ADD") => ({ id, op, kind, item_id, base_revision: 0, reason: "", model: "", content: op === "RETIRE" ? null : { ...blank, ...fields } });
  const a = { items: assessment.items, pending: [
    change("c1", "scope", "s1", { relevance: "analytics", text: "New wording" }, "UPDATE"),
    change("c2", "requirement", "r9", { title: "Show where payments went" }),
    change("c3", "analytic", "a9", { title: "Payments after a change", status: "blocked", requirement_ids: ["r9"] }),
    change("c4", "action", "q9", { title: "Payment accounts", for_ids: ["a9"] }),
    change("c5", "analytic", "a1", {}, "RETIRE"),
    change("c6", "action", "q3", {}, "RETIRE")
  ] };
  const { rows, background } = model.changeRows(a);
  assert.deepEqual(rows.map((r) => [r.change.id, r.requests.map((c) => c.id)]), [["c3", ["c4"]], ["c5", ["c6"]]]);
  assert.deepEqual(background.map((c) => c.id), ["c1", "c2"]);
  assert.deepEqual(model.acceptedChanges(a, ["c3", "c5"]), ["c1", "c2", "c3", "c4", "c5", "c6"]);
  assert.deepEqual(model.acceptedChanges(a, ["c5"]), ["c1", "c5", "c6"]); // the thing to show stays out with its check
  assert.deepEqual(model.acceptedChanges(a, []), []);
  const only = { items: assessment.items, pending: [a.pending[0], a.pending[1]] };
  assert.deepEqual(model.changeRows({ ...only, pending: [a.pending[0]] }).rows.map((r) => r.change.id), ["c1"]); // never an empty panel
  assert.deepEqual(model.acceptedChanges(only, ["c2"]), ["c1", "c2"]);
});

test("analysis execution: the map follows what each step reads, and the result is one sentence", async () => {
  const execution = await server.ssrLoadModule("/src/features/data-analytics/executionModel.ts");
  const step = (name, inputs, sql = name) => ({ name, title: name, summary: "", sql, inputs, columns: [] });
  const w = { hash: "h1", tables: [{ name: "a", id: "1", file: "a.csv" }, { name: "b", id: "2", file: "b.csv" }], steps: [step("joined", ["a", "b"]), step("found", ["joined"])], population: "a", result: "exceptions" };
  const map = execution.stepMap(w, { a: 1200, found: 1 });
  assert.deepEqual(map.nodes.map((n) => [n.id, n.kind, n.count, n.x > 0]), [["a", "data", 1200, false], ["b", "data", null, false], ["joined", "step", null, true], ["found", "result", 1, true]]);
  assert.deepEqual(map.edges.map((e) => e.id), ["a>joined", "b>joined", "joined>found"]);
  assert.deepEqual(map.nodes.map((n) => n.label), ["A", "B", "1", "2"]);
  assert.deepEqual(map.nodes.map((n) => n.uses), ["", "", "A, B", "1"]);
  const late = execution.stepMap({ ...w, steps: [step("side", ["a"]), step("all", ["b"]), step("recent", ["all"]), step("end", ["side", "recent"])] });
  const x = Object.fromEntries(late.nodes.map((n) => [n.id, n.x]));
  assert.ok(x.side === x.recent && x.a === x.all && x.b === 0 && x.end > x.side);
  const parts = execution.sqlParts(`WITH "newest" AS (SELECT 1 FROM b) SELECT 'from a', "a"."a", x.b FROM "a" JOIN newest -- from b`, ["a", "b"]);
  assert.equal(parts.map((p) => p.text).join(""), `WITH "newest" AS (SELECT 1 FROM b) SELECT 'from a', "a"."a", x.b FROM "a" JOIN newest -- from b`);
  assert.deepEqual(parts.filter((p) => p.table).map((p) => [p.table, p.read, p.inside]), [["b", true, false], ["a", false, false], ["a", true, false], ["newest", true, true]]);
  const run = (id, counts, status = "completed", workflow = w) => ({ id, status, workflow, counts });
  assert.equal(execution.resultText(run("r", { a: 1200, found: 1 })), "1 possible exception in 1,200 records checked");
  assert.equal(execution.resultText(run("r", { a: 1200, found: 0 })), "No exceptions in 1,200 records checked");
  assert.equal(execution.resultText(run("r", { a: 5, found: 5 }, "completed", { ...w, result: "list" })), "5 records listed");
  const runs = [run("r1", {}), run("r2", {}), run("r3", {}, "failed")];
  assert.equal(execution.shownRun({ runs, accepted_run_id: "" }).id, "r2");
  assert.equal(execution.shownRun({ runs, accepted_run_id: "r1" }).id, "r1");
  const next = { ...w, steps: [step("joined", ["a", "b"]), step("big", ["joined"]), step("last", ["big"])] };
  assert.deepEqual(execution.changeList(next, w), ["New: big", "New: last", "Removed: found"]);
  const check = (id, tests) => ({ id, definition: { tests } });
  assert.deepEqual(execution.byTest([check("1", [{ id: "t1", title: "T" }]), check("2", [{ id: "t1", title: "T" }, { id: "t2", title: "U" }])]).map((g) => [g.id, g.items.length]), [["t1", 2]]);
});

test("SQL on one line is laid out without changing a word of it", async () => {
  const { sqlLayout } = await server.ssrLoadModule("/src/features/data-analytics/executionModel.ts");
  const sql = `WITH n AS (SELECT MAX(d) AS "x, FROM y" FROM b), k AS (SELECT 1) SELECT a.id AS "Id", ROUND(a.v, 2), CASE WHEN a.v > 1 AND a.w = 'it''s, from' THEN 'x' ELSE 'y' END AS "Kind", (SELECT COUNT(*) FROM b WHERE b.id = a.id) AS "N" FROM a LEFT OUTER JOIN b ON a.id = b.id WHERE a.d BETWEEN 1 AND 2 AND a.w IS DISTINCT FROM 'q' OR a.z IN (1, 2) GROUP BY a.id, a.v ORDER BY 1`;
  assert.equal(sqlLayout(sql), `WITH n AS (
  SELECT
    MAX(d) AS "x, FROM y"
  FROM b
),
k AS (
  SELECT
    1
)
SELECT
  a.id AS "Id",
  ROUND(a.v, 2),
  CASE
    WHEN a.v > 1 AND a.w = 'it''s, from' THEN 'x'
    ELSE 'y'
  END AS "Kind",
  (
    SELECT
      COUNT(*)
    FROM b
    WHERE b.id = a.id
  ) AS "N"
FROM a
LEFT OUTER JOIN b ON a.id = b.id
WHERE a.d BETWEEN 1 AND 2
  AND a.w IS DISTINCT FROM 'q'
  OR a.z IN (1, 2)
GROUP BY a.id, a.v
ORDER BY 1`);
  assert.equal(sqlLayout("SELECT 1\nFROM a"), "SELECT 1\nFROM a");
});

test("a sampling plan offers only columns that fit and says what is missing", async () => {
  const m = await server.ssrLoadModule("/src/features/data-analytics/samplingModel.ts");
  const group = { value: "x", records: 20, selected: 0 };
  const s = { run_id: "r1", records: 40, suggestion: null, samples: [], columns: [
    { name: "Amount", number: true, distinct: 30, groups: [] }, { name: "Constant", number: true, distinct: 1, groups: [] }, { name: "Reason", number: false, distinct: 2, groups: [group, group] }] };
  assert.deepEqual(["random", "highest", "groups"].map((x) => m.columnsFor(s, x)), [[], ["Amount"], ["Reason"]]);
  const start = m.startPlan(s);
  assert.deepEqual([start.method, start.size], ["random", 25]);
  assert.equal(m.planProblem(s, start), "");
  assert.match(m.planProblem(s, { ...start, size: 41 }), /only 40/);
  assert.match(m.planProblem(s, { ...start, size: 0 }), /how many/);
  assert.match(m.planProblem(s, { ...start, method: "highest", columns: ["Reason"] }), /column/);
  const plan = { method: "highest", size: 5, columns: ["Amount"], share: "proportional", seed: 7 };
  assert.deepEqual(m.startPlan({ ...s, samples: [{ run_id: "r1", plan }] }), { ...plan, seed: null });
  const two = m.withColumn(plan, 1, "Late days");
  assert.deepEqual([two.columns, m.withColumn(two, 0, "").columns, m.withColumn(two, 0, "Tax").columns], [["Amount", "Late days"], ["Late days"], ["Tax", "Late days"]]);
  const wide = { ...s, columns: [...s.columns, { name: "Late days", number: true, distinct: 9, groups: [] }] };
  assert.equal(m.planProblem(wide, two), "");
  assert.match(m.planProblem(wide, { ...two, size: 1 }), /at least 2/);
  assert.match(m.planText(two), /“Amount” and “Late days”, taken in turn/);
  assert.equal(m.startPlan({ ...s, samples: [{ run_id: "r0", plan }] }).method, "random");
});
