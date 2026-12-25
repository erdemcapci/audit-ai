import { useState } from "react";
import { Badge } from "../../components/Badge";
import { FEASIBILITY, acceptedChanges, changeRows } from "./model";
import type { Assessment, Change, ItemContent } from "./types";

const OP = { ADD: { label: "New", tone: "green" }, UPDATE: { label: "Changed", tone: "amber" }, RETIRE: { label: "Remove", tone: "red" } } as const;
const KIND = { scope: "use of data", requirement: "thing to show", analytic: "check", action: "request" } as const;

/** The AI's suggestions: one short entry per check. Nothing changes until the auditor accepts. */
export function Changes({ assessment, busy, canWrite, onDecide }: {
  assessment: Assessment;
  busy: boolean;
  canWrite: boolean;
  onDecide: (accept: string[], reject: string[]) => void;
}) {
  const { rows, background } = changeRows(assessment);
  const [ticked, setTicked] = useState<string[]>(rows.map((r) => r.change.id));
  const items = new Map(assessment.items.map((i) => [i.id, i]));
  const tests = new Map(assessment.tests.map((t) => [t.id, t.title]));
  const toggle = (id: string) => setTicked((list) => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]));
  const test = assessment.pending_source.startsWith("request:") ? tests.get(assessment.pending_source.slice(8)) : undefined;
  const title = (c: Change) => c.content?.title || items.get(c.item_id)?.title || c.content?.text || "Item";
  const several = rows.length > 1;
  const summary = assessment.demo ? "" : assessment.pending_summary;

  function accept() {
    const accepted = acceptedChanges(assessment, ticked);
    onDecide(accepted, assessment.pending.map((c) => c.id).filter((id) => !accepted.includes(id)));
  }

  return (
    <section className="da-changes">
      <div className="da-section-head">
        <h4>{test ? `Suggested for “${test}”` : "Suggested by the AI"}</h4>
        {canWrite ? (
          <div className="da-actions">
            <button className="da-btn da-btn-primary" disabled={busy || !ticked.length} onClick={accept}>
              {!several ? "Accept" : ticked.length === rows.length ? "Accept all" : `Accept ${ticked.length}, reject the rest`}
            </button>
            <button className="da-btn" disabled={busy} onClick={() => onDecide([], assessment.pending.map((c) => c.id))}>{several ? "Reject all" : "Reject"}</button>
          </div>
        ) : null}
      </div>
      <ul className="da-change-list">
        {rows.map(({ change, requests }) => {
          const status = change.kind === "analytic" && change.op !== "RETIRE" && change.content?.status ? FEASIBILITY[change.content.status] : null;
          return (
            <li key={change.id}>
              <label>
                {several ? <input type="checkbox" checked={ticked.includes(change.id)} onChange={() => toggle(change.id)} disabled={!canWrite} /> : null}
                <Badge tone={OP[change.op].tone}>{`${OP[change.op].label} ${KIND[change.kind]}`}</Badge>
                <strong>{title(change)}</strong>
                {status ? <Badge tone={status.tone}>{`${status.icon} ${status.label}`}</Badge> : null}
              </label>
              <div className={several ? "da-change-detail" : "da-change-detail da-change-single"}>
                {diff(change, items.get(change.item_id)).map((line) => <span key={line}>{line}</span>)}
                {requests.map((r) => <span key={r.id}>{r.op === "RETIRE" ? "Request no longer needed" : "Request"}: {title(r)}</span>)}
              </div>
            </li>
          );
        })}
      </ul>
      <details className="da-change-more">
        <summary>Details</summary>
        {summary ? <p>{summary}</p> : null}
        {rows.map(({ change }) => change.content?.text && change.content.text !== title(change) ? <p key={change.id}><strong>{title(change)}:</strong> {change.content.text}</p> : null)}
        {background.map((c) => <p key={c.id}><strong>{c.kind === "requirement" ? "To show" : "How data helps"}:</strong> {title(c)}</p>)}
      </details>
    </section>
  );
}

/** What an UPDATE changes, in words. */
function diff(change: Change, current?: ItemContent): string[] {
  if (change.op !== "UPDATE" || !change.content || !current) return [];
  const next = change.content;
  const lines: string[] = [];
  if (current.status !== next.status && next.status) lines.push(`Was: ${FEASIBILITY[current.status || "uncertain"].label}`);
  if (current.title !== next.title) lines.push(`Was called “${current.title}”`);
  if (current.relevance !== next.relevance) lines.push(next.relevance === "analytics" ? "Data can now help with this test" : "Data does not help with this test");
  const gone = current.missing.filter((m) => !next.missing.includes(m));
  const added = next.missing.filter((m) => !current.missing.includes(m));
  if (gone.length) lines.push(`No longer missing: ${gone.join(", ")}`);
  if (added.length) lines.push(`Now missing: ${added.join(", ")}`);
  if (!lines.length) lines.push(JSON.stringify(current.columns) !== JSON.stringify(next.columns) ? "Uses other columns" : "Small changes in the wording");
  return lines;
}
