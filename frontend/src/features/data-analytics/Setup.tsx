import { useEffect, useState } from "react";
import { apiRequest } from "../../api/client";
import type { PlanningState } from "../../types";
import { TablePicker } from "./TablePicker";
import type { Assessment } from "./types";

type PlanTest = { id: string; title: string; workstream: string };

/** Choose tables and tests, then Assess coverage or Run again. */
export function Setup({ projectId, current, busy, aiMessage, onAssess, onCancel }: {
  projectId: string;
  current: Assessment | null;
  busy: boolean;
  aiMessage: string;
  onAssess: (body: { table_ids: string[]; test_ids: string[]; context: string; version?: number }) => void;
  onCancel?: () => void;
}) {
  const [tables, setTables] = useState<string[]>(current?.table_ids ?? []);
  const [tests, setTests] = useState<PlanTest[] | null>(null);
  const [scope, setScope] = useState<string>("all");
  const [context, setContext] = useState(current?.context ?? "");
  const approved = current?.coverage.filter((c) => c.approved).map((c) => c.test_id) ?? [];

  useEffect(() => {
    apiRequest<PlanningState>(`/api/projects/${encodeURIComponent(projectId)}/planning`)
      .then((plan) => setTests(plan.workstreams.flatMap((w) => w.objectives.flatMap((o) => o.risks.flatMap((r) => r.tests.map((t) => ({ id: t.id, title: t.title, workstream: w.name })))))))
      .catch(() => setTests([]));
  }, [projectId]);

  const open = tests?.filter((t) => !approved.includes(t.id)) ?? []; // approved tests stay as they are
  const ready = tables.length > 0 && open.length > 0 && !aiMessage && !busy;
  return (
    <div className="da-setup">
      {current ? (
        <div className="da-banner">
          The AI starts from zero and does not look at the earlier result. Your own edits to these tests are replaced too.
          {approved.length ? ` ${approved.length} approved test${approved.length === 1 ? " stays" : "s stay"} as ${approved.length === 1 ? "it is" : "they are"}.` : " Approve a test first if you want to keep it as it is."} You can go back to the previous result.
        </div>
      ) : null}
      <section>
        <h4>1. Data</h4>
        <p className="muted da-hint">Select everything you have. Tables that belong together are combined automatically.</p>
        <TablePicker projectId={projectId} selected={tables} onChange={setTables} canWrite unused={current?.unused} />
      </section>
      <section>
        <h4>2. Audit tests</h4>
        {tests === null ? <p className="muted">Loading the audit plan…</p> : open.length ? (
          <div className="da-scope">
            <label><input type="radio" checked={scope === "all"} onChange={() => setScope("all")} /> {approved.length ? `All ${open.length} tests that are not approved` : `All ${open.length} tests of the audit plan`}</label>
            <label>
              <input type="radio" checked={scope !== "all"} onChange={() => setScope(open[0].id)} /> {current ? "Only one test; the others stay:" : "One test:"}
              <select value={scope === "all" ? "" : scope} onChange={(e) => setScope(e.target.value)} disabled={scope === "all"}>
                {scope === "all" ? <option value="">Choose a test</option> : null}
                {open.map((t) => <option key={t.id} value={t.id}>{t.workstream} · {t.title}</option>)}
              </select>
            </label>
          </div>
        ) : <p className="da-warn">{tests.length ? "Every test is approved. Undo the approval of a test to run it again." : "The audit plan has no tests yet. Create them in Audit Planning first."}</p>}
      </section>
      <section>
        <h4>3. Business context <span className="muted">(optional)</span></h4>
        <textarea rows={2} maxLength={2000} value={context} onChange={(e) => setContext(e.target.value)}
          placeholder="For example: approval limits are 10,000 and 50,000; payments run twice a week." />
      </section>
      <div className="da-actions">
        <button className="da-btn da-btn-primary" disabled={!ready} onClick={() => onAssess({ table_ids: tables, test_ids: scope === "all" ? [] : [scope], context, version: current?.version })}>
          {busy ? "Assessing…" : current ? "Run again" : "Assess coverage"}
        </button>
        {onCancel ? <button className="da-btn" onClick={onCancel} disabled={busy}>Cancel</button> : null}
        <span className="muted da-hint">The AI sees the columns and a few example values, never the rows. This can take a few minutes.</span>
      </div>
      {aiMessage ? <p className="da-warn">{aiMessage}</p> : null}
    </div>
  );
}
