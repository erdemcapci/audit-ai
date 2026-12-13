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

const blank = { test_ids: [], title: "", text: "", rationale: "", relevance: "", status: "", requirement_ids: [], columns: [], missing: [], evidence: "", priority: "",
  procedure_type: "", after_id: "", action_type: "", for_ids: [], fields: "", period: "", conditional: false };
const item = (id, kind, fields) => ({ ...blank, id, kind, revision: 1, approved_revision: 0, approved_at: "", retired: false, source: "ai", request_status: kind === "action" ? "pending" : "", history: [], ...fields });
const cov = (test_id, state, extra = {}) => ({ test_id, state, requirements: [], supported: 0, partial: 0, manual: 0, gaps: 0, total: 0, approved: false, changed: false, ...extra });
const assessment = {
  id: "as", created_at: "", updated_at: "", version: 3, table_ids: ["D1", "D2"], test_ids: ["t1", "t2", "t3"], context: "", pending: [], pending_source: "", pending_summary: "",
  provider: "demo", model: "", demo: true, summary: "", events: [], missing_table_ids: ["D2"], stale: false, affected_ids: [], handed_off: {}, archived: 0,
  totals: {},
  tables: [{ id: "D1", name: "invoices.csv", rows: 10, columns: [], profiled_rows: 10, added_at: "" }, { id: "D2", name: "vendors.csv", rows: 5, columns: [], profiled_rows: 5, added_at: "" }],
  tests: [{ id: "t1", title: "Duplicates", path: "AP › Valid › Fraud", workstream: "AP", in_plan: true }, { id: "t2", title: "Approval limits", path: "", workstream: "AP", in_plan: true },
    { id: "t3", title: "Walkthrough", path: "", workstream: "AP", in_plan: true }],
  coverage: [cov("t1", "covered", { supported: 1, total: 1 }), cov("t2", "partly", { supported: 1, partial: 1, gaps: 1, total: 3 }), cov("t3", "not_analytics")],
  items: [
    item("s1", "scope", { test_ids: ["t1"], relevance: "analytics" }),
    item("a1", "analytic", { test_ids: ["t1", "t2"], title: "Duplicate invoices", status: "feasible", columns: [{ table: "D1", column: "amount" }, { table: "D2", column: "vendor" }] }),
    item("a2", "analytic", { test_ids: ["t2"], title: "Approver check", status: "blocked", missing: ["approver"] }),
    item("p1", "procedure", { test_ids: ["t1"], title: "Ask AP about duplicates", procedure_type: "follow_up", after_id: "a1" }),
    item("q1", "action", { test_ids: ["t2"], title: "Approval matrix", action_type: "new_table", fields: "approver, limit", for_ids: ["a2"], rationale: "Needed for the approver check." }),
    item("q2", "action", { test_ids: ["t1"], title: "Approval matrix", action_type: "new_table", fields: "approver, limit" }),
    item("q3", "action", { test_ids: ["t1"], title: "Was it paid twice?", action_type: "question", for_ids: ["p1"], conditional: true }),
    item("x1", "analytic", { test_ids: ["t1"], title: "Old check", status: "feasible", retired: true })
  ]
};

test("five columns: feasible analytics in column 3, other work in 4, actions in 5; retired items are left out", () => {
  const { nodes } = model.buildGraph(assessment, "all", null);
  const col = Object.fromEntries(nodes.map((n) => [n.id, n.col]));
  assert.deepEqual(col, { D1: 0, D2: 0, t1: 1, t2: 1, t3: 1, a1: 2, a2: 3, p1: 3, q1: 4, q2: 4, q3: 4 });
  assert.equal(nodes.filter((n) => n.id === "a1").length, 1); // shared by two tests, shown once
  assert.equal(nodes.find((n) => n.id === "D2").warn, "File no longer stored");
  assert.match(nodes.find((n) => n.id === "a2").badges[0].label, /Blocked/);
});

test("edges say what each link means", () => {
  const { edges } = model.buildGraph(assessment, "all", null);
  const kind = (s, t) => edges.find((e) => e.source === s && e.target === t)?.kind;
  assert.equal(kind("D1", "t1"), "data");
  assert.equal(kind("D2", "t2"), "data"); // one analytic, two tables, two tests
  assert.equal(kind("t1", "a1"), "supports");
  assert.equal(kind("t2", "a2"), "additional");
  assert.equal(kind("a1", "p1"), "follow_up");
  assert.equal(kind("a2", "q1"), "requires");
  assert.equal(kind("p1", "q3"), "conditional");
  assert.equal(kind("t1", "q2"), "related");
});

test("the default view shows analytics-relevant tests; one test can be shown alone", () => {
  const tests = (filter, focus) => model.buildGraph(assessment, filter, focus).nodes.filter((n) => n.kind === "test").map((n) => n.id);
  assert.deepEqual(tests("relevant", null), ["t1", "t2"]);
  assert.deepEqual(tests("all", null), ["t1", "t2", "t3"]);
  assert.deepEqual(tests("relevant", "t2"), ["t2"]);
  const focused = model.buildGraph(assessment, "relevant", "t2").nodes.map((n) => n.id);
  assert.ok(focused.includes("a1") && focused.includes("q1") && !focused.includes("p1"));
});

test("selecting a node lights up what it is joined to", () => {
  const { edges } = model.buildGraph(assessment, "all", null);
  assert.equal(model.connected(edges, null), null);
  const lit = model.connected(edges, "a2");
  assert.deepEqual([...lit].sort(), ["a2", "q1", "t2"].concat(["D1", "D2"]).sort());
});

test("coverage text uses counts, with partial support apart", () => {
  assert.equal(model.coverageText(assessment.coverage[1]), "1 of 3 requirements supported by data · 1 partly, 1 gap");
  assert.equal(model.coverageText(assessment.coverage[2]), "Not an analytics test");
  assert.equal(model.coverageText(undefined), "Not assessed");
});

test("the request text merges equal requests across tests and splits data from questions", () => {
  const text = model.draftRequest(assessment, ["q1", "q2", "q3"]);
  assert.equal(text.match(/Approval matrix/g).length, 1);
  assert.match(text, /For: Approval limits; Duplicates/);
  assert.match(text, /Data\n\n1\. Approval matrix\n   Fields: approver, limit/);
  assert.match(text, /Questions, documents and other requests\n\n2\. Was it paid twice\?/);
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
