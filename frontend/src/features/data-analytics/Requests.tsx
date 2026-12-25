import { useState } from "react";
import { REQUEST_STATUS, draftRequest, isOpenRequest, live, numbers, testNumbers } from "./model";
import type { Assessment, Item } from "./types";

/** Under the map: what to ask for, across all tests. Open requests are ticked already: one click drafts the email. Nothing is sent. */
export function Requests({ assessment, canWrite, busy, onStatus, onSelect }: {
  assessment: Assessment;
  canWrite: boolean;
  busy: boolean;
  onStatus: (itemId: string, status: "pending" | "resolved" | "not_needed") => void;
  onSelect: (itemId: string) => void;
}) {
  const [showAll, setShowAll] = useState(false);
  const [changed, setChanged] = useState<string[]>([]); // ticks the auditor turned around
  const [draft, setDraft] = useState("");
  const [copied, setCopied] = useState(false);
  const num = numbers(assessment);
  const all = live(assessment.items).filter((i) => i.kind === "action");
  const actions = all.filter((i) => showAll || isOpenRequest(i));
  const ticked = (i: Item) => isOpenRequest(i) !== changed.includes(i.id);
  const picked = actions.filter((i) => ticked(i)).map((i) => i.id);
  const toggle = (id: string) => setChanged((list) => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]));
  const hidden = all.length - all.filter(isOpenRequest).length;

  async function copy() {
    await navigator.clipboard.writeText(draft).catch(() => undefined);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1500);
  }
  function download() {
    const url = URL.createObjectURL(new Blob([draft], { type: "text/plain" }));
    const link = Object.assign(document.createElement("a"), { href: url, download: "data-request.txt" });
    link.click();
    URL.revokeObjectURL(url);
  }

  return (
    <section className="da-requests">
      <div className="da-section-head">
        <div>
          <h4>What to ask for</h4>
          <p className="muted da-hint">Tick what you need and draft one email. Nothing is sent from here.</p>
        </div>
        <button className="da-btn da-btn-primary" disabled={!picked.length} onClick={() => setDraft(draftRequest(assessment, picked))}>Draft email ({picked.length})</button>
      </div>
      {actions.length ? (
        <table className="da-table">
          <thead><tr><th /><th>Request</th><th>For tests</th><th>Status</th></tr></thead>
          <tbody>
            {actions.map((a) => (
              <tr key={a.id}>
                <td><input type="checkbox" aria-label={`Select ${a.title}`} checked={ticked(a)} onChange={() => toggle(a.id)} /></td>
                <td><button className="da-link" onClick={() => onSelect(a.id)}>{num.get(a.id)} · {a.title}</button>{a.fields ? <div className="muted da-hint">{a.fields}</div> : null}</td>
                <td>{testNumbers(num, a.test_ids)}</td>
                <td>
                  <select aria-label={`Status of ${a.title}`} value={a.request_status || "pending"} disabled={!canWrite || busy} onChange={(e) => onStatus(a.id, e.target.value as "pending" | "resolved" | "not_needed")}>
                    {Object.entries(REQUEST_STATUS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                  </select>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : <p className="muted">No open requests.</p>}
      {hidden ? <button className="da-link da-hint" onClick={() => setShowAll(!showAll)}>{showAll ? "Show only open requests" : `Show ${hidden} closed`}</button> : null}
      {draft ? (
        <div className="da-draft">
          <textarea aria-label="Email text" rows={12} value={draft} onChange={(e) => setDraft(e.target.value)} />
          <div className="da-actions">
            <button className="da-btn" onClick={() => void copy()}>{copied ? "Copied" : "Copy"}</button>
            <button className="da-btn" onClick={download}>Download</button>
            <button className="da-btn" onClick={() => setDraft("")}>Close</button>
          </div>
        </div>
      ) : null}
    </section>
  );
}
