import type { Assessment, ItemContent } from "./types";

/** Under the map: checks the data allows that no test of the plan asks for. Added to a test, one becomes a normal check. */
export function Extras({ assessment, canWrite, busy, onAdd }: {
  assessment: Assessment;
  canWrite: boolean;
  busy: boolean;
  onAdd: (content: ItemContent) => void;
}) {
  const name = new Map(assessment.tables.map((t) => [t.id, t.name]));
  if (!assessment.extras.length) return null;
  return (
    <section className="da-requests">
      <div>
        <h4>More checks your data allows</h4>
        <p className="muted da-hint">No test in the audit plan asks for these. Add one to a test if you want to use it.</p>
      </div>
      <table className="da-table">
        <thead><tr><th>Check</th><th>Uses</th>{canWrite ? <th /> : null}</tr></thead>
        <tbody>
          {assessment.extras.map((x) => (
            <tr key={x.title}>
              <td><strong>{x.title}</strong><div className="muted da-hint">{x.text}</div></td>
              <td>{[...new Set(x.columns.map((c) => name.get(c.table) ?? "a removed table"))].map((n) => <div key={n}>{n}</div>)}</td>
              {canWrite ? (
                <td>
                  <select className="da-add" aria-label={`Add “${x.title}” to a test`} value="" disabled={busy} onChange={(e) => onAdd({ ...x, test_ids: [e.target.value] })}>
                    <option value="" disabled>Add to a test…</option>
                    {assessment.tests.filter((t) => t.in_plan).map((t) => <option key={t.id} value={t.id}>{t.title}</option>)}
                  </select>
                </td>
              ) : null}
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
