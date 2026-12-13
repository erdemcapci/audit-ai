import { useState } from "react";
import { Badge } from "../../components/Badge";
import { FEASIBILITY } from "./model";
import type { Assessment, Change, ItemContent } from "./types";

const OP = { ADD: { label: "Add", tone: "green" }, UPDATE: { label: "Change", tone: "amber" }, RETIRE: { label: "Remove", tone: "red" } } as const;
const KIND = { scope: "relevance", requirement: "requirement", analytic: "analytic", procedure: "procedure", action: "request" } as const;

/** The AI's proposed changes, one line each. Nothing changes until the auditor accepts. */
export function Changes({ assessment, busy, canWrite, onDecide }: {
  assessment: Assessment;
  busy: boolean;
  canWrite: boolean;
  onDecide: (accept: string[], reject: string[]) => void;
}) {
  const [checked, setChecked] = useState<string[]>(assessment.pending.map((c) => c.id));
  const items = new Map(assessment.items.map((i) => [i.id, i]));
  const tests = new Map(assessment.tests.map((t) => [t.id, t.title]));
  const toggle = (id: string) => setChecked((list) => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]));
  const source = assessment.pending_source.startsWith("request:") ? `your request on “${tests.get(assessment.pending_source.slice(8)) ?? "a test"}”` : "the new data";

  return (
    <section className="da-changes">
      <div className="da-section-head">
        <div>
          <h4>Proposed changes from {source}</h4>
          {assessment.pending_summary ? <p className="muted da-hint">{assessment.pending_summary}</p> : null}
        </div>
        {canWrite ? (
          <div className="da-actions">
            <button className="da-btn da-btn-primary" disabled={busy || !checked.length} onClick={() => onDecide(checked, assessment.pending.filter((c) => !checked.includes(c.id)).map((c) => c.id))}>
              Accept {checked.length} and reject the rest
            </button>
            <button className="da-btn" disabled={busy} onClick={() => onDecide([], assessment.pending.map((c) => c.id))}>Reject all</button>
          </div>
        ) : null}
      </div>
      {assessment.pending.length ? (
        <ul className="da-change-list">
          {assessment.pending.map((change) => (
            <li key={change.id}>
              <label>
                <input type="checkbox" checked={checked.includes(change.id)} onChange={() => toggle(change.id)} disabled={!canWrite} />
                <Badge tone={OP[change.op].tone}>{OP[change.op].label}</Badge>
                <span className="muted">{KIND[change.kind]}</span>
                <strong>{title(change, items.get(change.item_id)?.title)}</strong>
              </label>
              <div className="da-change-detail">
                {diff(change, items.get(change.item_id)).map((line) => <span key={line}>{line}</span>)}
                {change.reason ? <span className="muted">{change.reason}</span> : null}
              </div>
            </li>
          ))}
        </ul>
      ) : <p className="muted">No changes: the current assessment already fits the data.</p>}
    </section>
  );
}

function title(change: Change, current?: string): string {
  return change.content?.title || current || change.content?.text || "Item";
}

/** What an UPDATE changes, in words. */
function diff(change: Change, current?: ItemContent): string[] {
  if (change.op !== "UPDATE" || !change.content || !current) return [];
  const next = change.content;
  const lines: string[] = [];
  if (current.status !== next.status && next.status) lines.push(`Status: ${FEASIBILITY[current.status || "uncertain"].label} → ${FEASIBILITY[next.status].label}`);
  if (current.title !== next.title) lines.push(`Title: “${current.title}” → “${next.title}”`);
  if (current.relevance !== next.relevance) lines.push(`Relevance: ${current.relevance} → ${next.relevance}`);
  const missingNow = next.missing.filter((m) => !current.missing.includes(m));
  const missingGone = current.missing.filter((m) => !next.missing.includes(m));
  if (missingGone.length) lines.push(`No longer missing: ${missingGone.join(", ")}`);
  if (missingNow.length) lines.push(`Now missing: ${missingNow.join(", ")}`);
  if (JSON.stringify(current.columns) !== JSON.stringify(next.columns)) lines.push(`Columns: ${next.columns.map((c) => c.column).join(", ") || "none"}`);
  if (!lines.length) lines.push("Wording or links");
  return lines;
}
