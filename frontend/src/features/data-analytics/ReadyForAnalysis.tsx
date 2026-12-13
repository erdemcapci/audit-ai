import { useState } from "react";
import { isApproved, live } from "./model";
import type { Assessment } from "./types";

/** Approved feasible analytics, to send to Analysis Execution as definitions (no code). */
export function ReadyForAnalysis({ assessment, canWrite, busy, onSend }: {
  assessment: Assessment;
  canWrite: boolean;
  busy: boolean;
  onSend: (ids: string[]) => void;
}) {
  const tests = new Map(assessment.tests.map((t) => [t.id, t.title]));
  const affected = new Set(assessment.affected_ids);
  const ready = live(assessment.items).filter((i) => i.kind === "analytic" && i.status === "feasible" && isApproved(i) && !affected.has(i.id));
  const [checked, setChecked] = useState<string[]>([]);
  const toggle = (id: string) => setChecked((list) => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]));
  const sent = (id: string, revision: number) => assessment.handed_off[id] === revision;

  return (
    <section className="da-ready">
      <div className="da-section-head">
        <div>
          <h4>Ready for analysis</h4>
          <p className="muted da-hint">Approved, feasible analytics. Gaps do not need to be closed first.</p>
        </div>
        {canWrite ? <button className="da-btn da-btn-primary" disabled={busy || !checked.length} onClick={() => { onSend(checked); setChecked([]); }}>Proceed to Analysis ({checked.length})</button> : null}
      </div>
      {ready.length ? (
        <ul className="da-list">
          {ready.map((a) => (
            <li key={a.id}>
              <label className="da-inline">
                <input type="checkbox" checked={checked.includes(a.id)} onChange={() => toggle(a.id)} disabled={sent(a.id, a.revision)} />
                <strong>{a.title}</strong> <span className="muted">· {a.test_ids.map((t) => tests.get(t)).filter(Boolean).join("; ")}</span>
                {sent(a.id, a.revision) ? <span className="badge badge-purple">Sent</span> : null}
              </label>
            </li>
          ))}
        </ul>
      ) : <p className="muted">Approve a test with feasible analytics to send them on.</p>}
      {Object.keys(assessment.handed_off).length ? <p className="muted da-hint">Sent analytics wait for Analysis Execution, which is not built yet.</p> : null}
    </section>
  );
}
