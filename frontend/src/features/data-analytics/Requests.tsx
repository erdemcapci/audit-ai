import { useState } from "react";
import { ACTION_TYPE, REQUEST_STATUS, draftRequest, live } from "./model";
import type { Assessment } from "./types";

/** Requests and actions across tests. Select some, draft one plain-language request, copy or download it. Nothing is sent. */
export function Requests({ assessment, canWrite, busy, onStatus, onSelect }: {
  assessment: Assessment;
  canWrite: boolean;
  busy: boolean;
  onStatus: (itemId: string, status: "pending" | "resolved" | "not_needed") => void;
  onSelect: (itemId: string) => void;
}) {
  const [showClosed, setShowClosed] = useState(false);
  const [checked, setChecked] = useState<string[]>([]);
  const [draft, setDraft] = useState("");
  const [copied, setCopied] = useState(false);
  const tests = new Map(assessment.tests.map((t) => [t.id, t.title]));
  const actions = live(assessment.items).filter((i) => i.kind === "action" && (showClosed || (i.request_status || "pending") === "pending"));
  const picked = checked.filter((id) => actions.some((a) => a.id === id));
  const toggle = (id: string) => setChecked((list) => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]));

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
        <h4>Information & actions</h4>
        <div className="da-actions">
          <label className="da-inline"><input type="checkbox" checked={showClosed} onChange={(e) => setShowClosed(e.target.checked)} /> Show resolved</label>
          <button className="da-btn da-btn-primary" disabled={!picked.length} onClick={() => setDraft(draftRequest(assessment, picked))}>Draft request ({picked.length})</button>
        </div>
      </div>
      {actions.length ? (
        <table className="da-table">
          <thead><tr><th /><th>Request</th><th>Type</th><th>Audit tests</th><th>When</th><th>Status</th></tr></thead>
          <tbody>
            {actions.map((a) => (
              <tr key={a.id}>
                <td><input type="checkbox" aria-label={`Select ${a.title}`} checked={checked.includes(a.id)} onChange={() => toggle(a.id)} /></td>
                <td><button className="da-link" onClick={() => onSelect(a.id)}>{a.title}</button>{a.fields ? <div className="muted da-hint">{a.fields}</div> : null}</td>
                <td>{ACTION_TYPE[a.action_type || "question"]}</td>
                <td>{a.test_ids.map((t) => tests.get(t)).filter(Boolean).join("; ")}</td>
                <td>{a.conditional ? "Only if exceptions" : "Now"}</td>
                <td>
                  <select value={a.request_status || "pending"} disabled={!canWrite || busy} onChange={(e) => onStatus(a.id, e.target.value as "pending" | "resolved" | "not_needed")}>
                    {Object.entries(REQUEST_STATUS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                  </select>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : <p className="muted">No open requests.</p>}
      {draft ? (
        <div className="da-draft">
          <textarea rows={12} value={draft} onChange={(e) => setDraft(e.target.value)} />
          <div className="da-actions">
            <button className="da-btn" onClick={() => void copy()}>{copied ? "Copied" : "Copy"}</button>
            <button className="da-btn" onClick={download}>Download</button>
            <button className="da-btn" onClick={() => setDraft("")}>Close</button>
            <span className="muted da-hint">Edit the text as you like. AssureNode does not send anything.</span>
          </div>
        </div>
      ) : null}
    </section>
  );
}
