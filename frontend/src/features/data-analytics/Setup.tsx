import { useEffect, useState } from "react";
import { apiRequest } from "../../api/client";
import type { PlanningState } from "../../types";
import { TablePicker } from "./TablePicker";

type PlanTest = { id: string; title: string; workstream: string };

/** Choose tables and tests, then Assess coverage. Used for the first assessment and for Start fresh. */
export function Setup({ projectId, initialTables, fresh, busy, aiMessage, onAssess, onCancel }: {
  projectId: string;
  initialTables: string[];
  fresh: boolean;
  busy: boolean;
  aiMessage: string;
  onAssess: (body: { table_ids: string[]; test_ids: string[]; context: string; fresh: boolean }) => void;
  onCancel?: () => void;
}) {
  const [tables, setTables] = useState<string[]>(initialTables);
  const [tests, setTests] = useState<PlanTest[] | null>(null);
  const [scope, setScope] = useState<"all" | string>("all");
  const [context, setContext] = useState("");

  useEffect(() => {
    apiRequest<PlanningState>(`/api/projects/${encodeURIComponent(projectId)}/planning`)
      .then((plan) => setTests(plan.workstreams.flatMap((w) => w.objectives.flatMap((o) => o.risks.flatMap((r) => r.tests.map((t) => ({ id: t.id, title: t.title, workstream: w.name })))))))
      .catch(() => setTests([]));
  }, [projectId]);

  const ready = tables.length > 0 && Boolean(tests?.length) && !aiMessage && !busy;
  return (
    <div className="da-setup">
      {fresh ? <div className="da-banner">A fresh assessment replaces the current one on screen. The current one is kept in the project's history, and analytics already sent to Analysis Execution stay as they are.</div> : null}
      <section>
        <h4>1. Data</h4>
        <p className="muted da-hint">Select one or more tables. Combinations matter: orders, invoices and a vendor list together allow more than each alone.</p>
        <TablePicker projectId={projectId} selected={tables} onChange={setTables} canWrite />
      </section>
      <section>
        <h4>2. Audit tests</h4>
        {tests === null ? <p className="muted">Loading the audit plan…</p> : tests.length ? (
          <div className="da-scope">
            <label><input type="radio" checked={scope === "all"} onChange={() => setScope("all")} /> All {tests.length} tests of the audit plan</label>
            <label>
              <input type="radio" checked={scope !== "all"} onChange={() => setScope(tests[0].id)} /> One test:
              <select value={scope === "all" ? "" : scope} onChange={(e) => setScope(e.target.value)} disabled={scope === "all"}>
                {scope === "all" ? <option value="">Choose a test</option> : null}
                {tests.map((t) => <option key={t.id} value={t.id}>{t.workstream} · {t.title}</option>)}
              </select>
            </label>
          </div>
        ) : <p className="da-warn">The audit plan has no tests yet. Create them in Audit Planning first.</p>}
      </section>
      <section>
        <h4>3. Business context <span className="muted">(optional)</span></h4>
        <textarea rows={2} maxLength={2000} value={context} onChange={(e) => setContext(e.target.value)}
          placeholder="For example: approval limits are 10,000 and 50,000; payments run twice a week." />
      </section>
      <div className="da-actions">
        <button className="da-btn da-btn-primary" disabled={!ready} onClick={() => onAssess({ table_ids: tables, test_ids: scope === "all" ? [] : [scope], context, fresh })}>
          {busy ? "Assessing…" : "Assess coverage"}
        </button>
        {onCancel ? <button className="da-btn" onClick={onCancel} disabled={busy}>Cancel</button> : null}
        <span className="muted da-hint">The AI sees column names, types and up to three common values per column. It never sees the rows. No code is written or run.</span>
      </div>
      {aiMessage ? <p className="da-warn">{aiMessage}</p> : null}
    </div>
  );
}
