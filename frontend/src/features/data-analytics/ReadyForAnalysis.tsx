import { useState } from "react";
import { Badge } from "../../components/Badge";
import { numbers, readyAnalytics, testNumbers } from "./model";
import type { Assessment } from "./types";

/** Approved checks to send to Analysis Execution as definitions (no code). Everything new is ticked already. */
export function ReadyForAnalysis({ assessment, canWrite, busy, onSend, onSelect, onExecution }: {
  assessment: Assessment;
  canWrite: boolean;
  busy: boolean;
  onSend: (ids: string[]) => void;
  onSelect: (itemId: string) => void;
  onExecution: () => void;
}) {
  const ready = readyAnalytics(assessment);
  const sent = (id: string, revision: number) => assessment.handed_off[id] === revision;
  const [checked, setChecked] = useState<string[]>(ready.filter((i) => !sent(i.id, i.revision)).map((i) => i.id));
  const num = numbers(assessment);
  const toggle = (id: string) => setChecked((list) => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]));

  return (
    <section className="da-ready">
      <div className="da-section-head">
        <p className="muted da-hint">Approved checks your data can run now. You do not need to close the other gaps first.</p>
        {canWrite && ready.length ? <button className="da-btn da-btn-primary" disabled={busy || !checked.length} onClick={() => onSend(checked)}>Proceed to Analysis ({checked.length})</button> : null}
      </div>
      {ready.length ? (
        <table className="da-table">
          <thead><tr><th /><th>Check</th><th>For tests</th><th /></tr></thead>
          <tbody>
            {ready.map((a) => (
              <tr key={a.id}>
                <td><input type="checkbox" aria-label={`Select ${a.title}`} checked={checked.includes(a.id) || sent(a.id, a.revision)} onChange={() => toggle(a.id)} disabled={!canWrite || sent(a.id, a.revision)} /></td>
                <td><button className="da-link" onClick={() => onSelect(a.id)}>{num.get(a.id)} · {a.title}</button><div className="muted da-hint">{a.text}</div></td>
                <td>{testNumbers(num, a.test_ids)}</td>
                <td>{sent(a.id, a.revision) ? <Badge tone="purple">Sent</Badge> : null}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : <p className="muted">Nothing yet. Approve a test on the map; its “Possible now” checks then appear here.</p>}
      {Object.keys(assessment.handed_off).length ? <p className="da-hint"><button className="da-link" onClick={onExecution}>Open Analysis Execution</button></p> : null}
    </section>
  );
}
