import { useState } from "react";
import { Badge } from "../../components/Badge";
import { ItemEditor } from "./ItemEditor";
import { ACTION_TYPE, FEASIBILITY, REQUEST_STATUS, STATE, SUPPORT, approvalLabel, column, coverageText, live } from "./model";
import { EMPTY_CONTENT, type Assessment, type Item, type ItemContent, type Kind } from "./types";

export type Act = {
  approve: (testIds: string[]) => void;
  save: (kind: Kind, content: ItemContent, itemId?: string) => Promise<boolean>;
  remove: (itemId: string) => void;
  setStatus: (itemId: string, status: "pending" | "resolved" | "not_needed") => void;
  ask: (testId: string, request: string) => Promise<boolean>;
};

const contentOf = (item: Item): ItemContent => Object.fromEntries(Object.keys(EMPTY_CONTENT).map((k) => [k, item[k as keyof ItemContent]])) as ItemContent;

/** The panel beside the graph: what the selected table, test or item is, and what the auditor can do with it. */
export function Details({ assessment, selected, focus, canWrite, aiMessage, busy, act, onSelect, onFocus }: {
  assessment: Assessment;
  selected: string | null;
  focus: string | null;
  canWrite: boolean;
  aiMessage: string;
  busy: boolean;
  act: Act;
  onSelect: (id: string | null) => void;
  onFocus: (testId: string | null) => void;
}) {
  const [editing, setEditing] = useState<{ kind: Kind; content: ItemContent; itemId?: string } | null>(null);
  const [request, setRequest] = useState("");
  const [newKind, setNewKind] = useState<Kind>("analytic");
  const items = live(assessment.items);
  const item = items.find((i) => i.id === selected);
  const table = assessment.tables.find((t) => t.id === selected);
  const test = assessment.tests.find((t) => t.id === selected);
  const tableName = new Map(assessment.tables.map((t) => [t.id, t.name]));
  const testTitle = new Map(assessment.tests.map((t) => [t.id, t.title]));
  const titleOf = (id: string) => items.find((i) => i.id === id)?.title ?? "";

  async function save(content: ItemContent) {
    if (editing && (await act.save(editing.kind, content, editing.itemId))) setEditing(null);
  }
  if (editing) {
    return (
      <aside className="da-details">
        <ItemEditor key={editing.itemId ?? editing.kind} assessment={assessment} kind={editing.kind} initial={editing.content} busy={busy} onSave={(c) => void save(c)} onCancel={() => setEditing(null)} />
      </aside>
    );
  }

  if (table) {
    return (
      <aside className="da-details">
        <button className="da-close" aria-label="Close" onClick={() => onSelect(null)}>×</button>
        <span className="da-kicker">Table</span>
        <h4>{table.name}</h4>
        <p className="muted">{table.rows.toLocaleString("en-US")} rows · {table.columns.length} columns{table.profiled_rows < table.rows ? ` · statistics from the first ${table.profiled_rows.toLocaleString("en-US")} rows` : ""}</p>
        {assessment.missing_table_ids.includes(table.id) ? <p className="da-warn">The file is no longer stored. The column list below is kept.</p> : null}
        <table className="da-table">
          <thead><tr><th>Column</th><th>Type</th><th>Blank</th></tr></thead>
          <tbody>{table.columns.map((c) => <tr key={c.name}><td>{c.name}</td><td>{c.type}</td><td>{c.blank_percent}%</td></tr>)}</tbody>
        </table>
      </aside>
    );
  }

  if (test) {
    const coverage = assessment.coverage.find((c) => c.test_id === test.id);
    const linked = items.filter((i) => i.test_ids.includes(test.id));
    const scope = linked.find((i) => i.kind === "scope");
    const requirements = linked.filter((i) => i.kind === "requirement");
    const support = new Map(coverage?.requirements.map((r) => [r.requirement_id, r.support]));
    const groups: [string, Item[]][] = [
      ["Available analytics", linked.filter((i) => column(i) === 2)],
      ["Additional procedures", linked.filter((i) => column(i) === 3)],
      ["Information & actions", linked.filter((i) => column(i) === 4)]
    ];
    const pending = assessment.pending.length > 0;
    return (
      <aside className="da-details">
        <button className="da-close" aria-label="Close" onClick={() => onSelect(null)}>×</button>
        <span className="da-kicker">Audit test</span>
        <h4>{test.title}</h4>
        {test.path ? <p className="da-path">{test.path}</p> : <p className="da-warn">Removed from the audit plan.</p>}
        <div className="da-badges">
          <Badge tone={STATE[coverage?.state ?? "not_assessed"].tone}>{STATE[coverage?.state ?? "not_assessed"].label}</Badge>
          {linked.length ? <Badge tone={coverage?.approved ? "green" : coverage?.changed ? "amber" : "neutral"}>{coverage?.approved ? "Approved" : coverage?.changed ? "Changed since approval" : "To review"}</Badge> : null}
        </div>
        <p className="da-calc">{coverageText(coverage)}{coverage?.total ? (coverage.approved ? "." : " (provisional until approved).") : ""}</p>
        <div className="da-actions">
          <button className="da-btn" onClick={() => onFocus(focus === test.id ? null : test.id)}>{focus === test.id ? "Show all tests" : "Show only this test"}</button>
          {canWrite && linked.length && !coverage?.approved ? <button className="da-btn da-btn-primary" disabled={busy || pending} onClick={() => act.approve([test.id])}>Approve this test</button> : null}
        </div>
        {scope ? (
          <section>
            <h5>Relevance</h5>
            <p>{scope.relevance === "analytics" ? "Data analytics can help." : "A manual procedure; data analytics do not apply."} {scope.text}</p>
            {canWrite ? <button className="da-link" onClick={() => setEditing({ kind: "scope", content: contentOf(scope), itemId: scope.id })}>Change</button> : null}
          </section>
        ) : <p className="muted">This test has not been assessed.</p>}
        {requirements.length ? (
          <section>
            <h5>Requirements</h5>
            <ul className="da-list">
              {requirements.map((r) => {
                const s = SUPPORT[support.get(r.id) ?? "gap"];
                return <li key={r.id}><button className="da-link" onClick={() => onSelect(r.id)}>{r.title}</button> <Badge tone={s.tone}>{s.label}</Badge></li>;
              })}
            </ul>
          </section>
        ) : null}
        {groups.map(([label, list]) => list.length ? (
          <section key={label}>
            <h5>{label}</h5>
            <ul className="da-list">{list.map((i) => <li key={i.id}><button className="da-link" onClick={() => onSelect(i.id)}>{i.title}</button></li>)}</ul>
          </section>
        ) : null)}
        {canWrite ? (
          <section>
            <h5>Add</h5>
            <div className="da-actions">
              <select value={newKind} onChange={(e) => setNewKind(e.target.value as Kind)}>
                <option value="requirement">Requirement</option><option value="analytic">Analytic</option>
                <option value="procedure">Procedure</option><option value="action">Request or action</option>
                {scope ? null : <option value="scope">Relevance</option>}
              </select>
              <button className="da-btn" onClick={() => setEditing({ kind: newKind, content: { ...EMPTY_CONTENT, test_ids: [test.id], relevance: newKind === "scope" ? "analytics" : "", status: newKind === "analytic" ? "uncertain" : "", procedure_type: newKind === "procedure" ? "manual" : "", action_type: newKind === "action" ? "question" : "" } })}>Add…</button>
            </div>
            <h5>Ask AI about this test</h5>
            <textarea rows={2} maxLength={1000} value={request} onChange={(e) => setRequest(e.target.value)} disabled={Boolean(aiMessage) || busy}
              placeholder="For example: also check payments to vendors created in the same week" />
            <div className="da-actions">
              <button className="da-btn" disabled={busy || pending || Boolean(aiMessage) || request.trim().length < 3}
                onClick={() => void act.ask(test.id, request.trim()).then((ok) => ok && setRequest(""))}>Ask AI</button>
              <span className="muted da-hint">{pending ? "Decide on the proposed changes first." : "The AI proposes changes; you accept or reject them."}</span>
            </div>
            {aiMessage ? <p className="da-warn">{aiMessage}</p> : null}
          </section>
        ) : null}
      </aside>
    );
  }

  if (item) {
    const approval = approvalLabel(item);
    const f = item.kind === "analytic" ? FEASIBILITY[item.status || "uncertain"] : null;
    return (
      <aside className="da-details">
        <button className="da-close" aria-label="Close" onClick={() => onSelect(null)}>×</button>
        <span className="da-kicker">{item.kind === "analytic" ? "Analytic" : item.kind === "procedure" ? (item.procedure_type === "follow_up" ? "Follow-up procedure" : "Manual procedure") : item.kind === "action" ? ACTION_TYPE[item.action_type || "question"] : item.kind === "requirement" ? "Requirement" : "Relevance"}</span>
        <h4>{item.title || item.text}</h4>
        <div className="da-badges">
          {f ? <Badge tone={f.tone}>{`${f.icon} ${f.label}`}</Badge> : null}
          {item.kind !== "action" ? <Badge tone={approval.tone}>{approval.label}</Badge> : null}
          {item.kind === "action" ? <Badge tone={item.conditional ? "purple" : "neutral"}>{item.conditional ? "Only if exceptions are found" : "Needed now"}</Badge> : null}
          {item.source === "auditor" ? <Badge tone="blue">Added by auditor</Badge> : null}
          {assessment.handed_off[item.id] === item.revision ? <Badge tone="purple">Sent to Analysis Execution</Badge> : null}
        </div>
        {assessment.affected_ids.includes(item.id) ? <p className="da-warn">Uses a table that is no longer selected. Review it before relying on it.</p> : null}
        {item.text && item.kind !== "scope" ? <p>{item.text}</p> : null}
        {item.columns.length ? <Field label="Data used">{item.columns.map((c) => `${tableName.get(c.table) ?? "Unknown table"} › ${c.column}`).join("; ")}</Field> : null}
        {item.missing.length ? <Field label="Missing">{item.missing.join("; ")}</Field> : null}
        {item.evidence ? <Field label="What the result would show">{item.evidence}</Field> : null}
        {item.fields ? <Field label="Fields">{item.fields}</Field> : null}
        {item.period ? <Field label="Period">{item.period}</Field> : null}
        {item.requirement_ids.length ? <Field label="Supports">{item.requirement_ids.map(titleOf).join("; ")}</Field> : null}
        {item.after_id ? <Field label="After">{titleOf(item.after_id)}</Field> : null}
        {item.for_ids.length ? <Field label="Needed for">{item.for_ids.map(titleOf).join("; ")}</Field> : null}
        {item.rationale ? <Field label={item.kind === "action" ? "Why" : "Rationale"}>{item.rationale}</Field> : null}
        <Field label="Audit tests">
          {item.test_ids.map((t) => <button key={t} className="da-link da-block" onClick={() => onSelect(t)}>{testTitle.get(t) ?? t}</button>)}
        </Field>
        {item.kind === "action" && canWrite ? (
          <label className="da-field">Status
            <select value={item.request_status || "pending"} disabled={busy} onChange={(e) => act.setStatus(item.id, e.target.value as "pending" | "resolved" | "not_needed")}>
              {Object.entries(REQUEST_STATUS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </label>
        ) : null}
        {canWrite ? (
          <div className="da-actions">
            <button className="da-btn" disabled={busy} onClick={() => setEditing({ kind: item.kind, content: contentOf(item), itemId: item.id })}>Edit</button>
            <button className="da-btn da-btn-danger" disabled={busy} onClick={() => { if (window.confirm(`Remove “${item.title || "this item"}”? It stays in the history.`)) act.remove(item.id); }}>Remove</button>
          </div>
        ) : null}
        <details className="da-history">
          <summary>History · revision {item.revision}{item.approved_revision ? ` · approved revision ${item.approved_revision}` : ""}</summary>
          <ul>{item.history.map((h, i) => <li key={i}>{new Date(h.at).toLocaleString("en-GB")} · {h.op === "ADD" ? "Added" : h.op === "UPDATE" ? "Changed" : "Removed"} by {h.source === "ai" ? "AI" : "auditor"}{h.reason ? ` · ${h.reason}` : ""}</li>)}</ul>
        </details>
      </aside>
    );
  }

  return null;
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return <div className="da-field"><span>{label}</span><div>{children}</div></div>;
}
