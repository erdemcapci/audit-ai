import { useState, type ReactNode } from "react";
import { Badge } from "../../components/Badge";
import { ItemEditor } from "./ItemEditor";
import { ACTION_TYPE, FEASIBILITY, REQUEST_STATUS, STATE, SUPPORT, linkText, linkedTitles, live, newDataMayHelp, numbers, revisionText, type parseSelection } from "./model";
import { EMPTY_CONTENT, type Assessment, type Item, type ItemContent, type Kind } from "./types";

export type Act = {
  approve: (testIds: string[], approved?: boolean) => void;
  save: (kind: Kind, content: ItemContent, itemId?: string) => Promise<boolean>;
  remove: (itemId: string) => void;
  setStatus: (itemId: string, status: "pending" | "resolved" | "not_needed") => void;
  ask: (testId: string, request: string) => Promise<boolean>;
};

const contentOf = (item: Item): ItemContent => Object.fromEntries(Object.keys(EMPTY_CONTENT).map((k) => [k, item[k as keyof ItemContent]])) as ItemContent;

/** What the clicked card means, in a few lines. It does not repeat the map; background sits under More. */
export function Details({ assessment, selection, canWrite, aiMessage, busy, act, onSelect }: {
  assessment: Assessment;
  selection: ReturnType<typeof parseSelection>;
  canWrite: boolean;
  aiMessage: string;
  busy: boolean;
  act: Act;
  onSelect: (id: string | null) => void;
}) {
  const [editing, setEditing] = useState<{ kind: Kind; content: ItemContent; itemId?: string } | null>(null);
  const [request, setRequest] = useState("");
  const [newKind, setNewKind] = useState<Kind>("analytic");
  const items = live(assessment.items);
  const num = numbers(assessment);
  const item = items.find((i) => i.id === selection.itemId);
  const test = selection.itemId ? undefined : assessment.tests.find((t) => t.id === selection.testId);
  const tables = assessment.tables.filter((t) => selection.tableIds.includes(t.id));
  const close = <button className="da-close" aria-label="Close" onClick={() => onSelect(null)}>×</button>;

  async function save(content: ItemContent) {
    if (editing && (await act.save(editing.kind, content, editing.itemId))) setEditing(null);
  }
  if (editing) {
    return (
      <aside className="da-details">
        {editing.itemId && editing.content.test_ids.length > 1 ? <p className="muted">Used by {editing.content.test_ids.length} tests. A change applies to all of them.</p> : null}
        <ItemEditor key={editing.itemId ?? editing.kind} assessment={assessment} kind={editing.kind} initial={editing.content} busy={busy} onSave={(c) => void save(c)} onCancel={() => setEditing(null)} />
      </aside>
    );
  }

  if (tables.length) {
    return (
      <aside className="da-details">
        {close}
        <h4>Data</h4>
        {tables.map((t) => (
          <section key={t.id}>
            <strong>{t.name}</strong>
            <span className="muted">{t.rows.toLocaleString("en-US")} rows, {t.columns.length} columns</span>
            {assessment.missing_table_ids.includes(t.id) ? <p className="da-warn">The file is no longer stored.</p> : null}
            <details className="da-more">
              <summary>Columns</summary>
              <table className="da-table"><tbody>{t.columns.map((c) => <tr key={c.name}><td>{c.name}</td><td>{c.type}</td><td>{c.blank_percent ? `${c.blank_percent}% blank` : ""}</td></tr>)}</tbody></table>
            </details>
          </section>
        ))}
      </aside>
    );
  }

  if (test) {
    const coverage = assessment.coverage.find((c) => c.test_id === test.id);
    const state = STATE[coverage?.state ?? "not_assessed"];
    const linked = items.filter((i) => i.test_ids.includes(test.id));
    const scope = linked.find((i) => i.kind === "scope");
    const requirements = linked.filter((i) => i.kind === "requirement");
    const support = new Map(coverage?.requirements.map((r) => [r.requirement_id, r.support]));
    const pending = assessment.pending.length > 0;
    const add = () => setEditing({ kind: newKind, content: { ...EMPTY_CONTENT, test_ids: [test.id], relevance: newKind === "scope" ? "analytics" : "", status: newKind === "analytic" ? "uncertain" : "",
      action_type: newKind === "action" ? "question" : "" } });
    return (
      <aside className="da-details">
        {close}
        <div className="da-badges">
          <Badge>{num.get(test.id) ?? "Test"}</Badge>
          <Badge tone={state.tone}>{state.label}</Badge>
          {coverage?.approved ? <Badge tone="green">✓ Approved</Badge> : coverage?.changed ? <Badge tone="amber">Changed since approval</Badge> : null}
        </div>
        <h4>{test.title}</h4>
        {test.in_plan ? null : <p className="da-warn">Removed from the audit plan.</p>}
        {scope?.relevance === "not_analytics" ? <p>{scope.text || "Data analytics does not help with this test."}</p> : null}
        {requirements.length ? (
          <section>
            <h5>To conclude, you need to show</h5>
            <ul className="da-needs">
              {requirements.map((r) => {
                const s = SUPPORT[support.get(r.id) ?? "gap"];
                return <li key={r.id}><span>{r.title}</span><Badge tone={s.tone}>{s.label}</Badge></li>;
              })}
            </ul>
          </section>
        ) : null}
        {canWrite && linked.length && !coverage?.approved && coverage?.state !== "not_analytics" ? <button className="da-btn da-btn-primary" disabled={busy || pending} onClick={() => act.approve([test.id])}>Approve this test</button> : null}
        {coverage?.approved ? (
          <p className="muted da-hint">
            {newDataMayHelp(assessment, test.id) ? "Tables were added after you approved this test. They may close a gap. " : ""}
            {assessment.stale_ids.includes(test.id) ? "The audit plan changed for this test. " : ""}
            Run again leaves this test as it is.{canWrite ? <> <button className="da-link" disabled={busy || pending} onClick={() => act.approve([test.id], false)}>Undo approval</button></> : null}
          </p>
        ) : null}
        {canWrite ? (
          <section>
            <h5>Ask AI to change something</h5>
            <textarea rows={2} aria-label="Ask AI about this test" maxLength={1000} value={request} onChange={(e) => setRequest(e.target.value)} disabled={Boolean(aiMessage) || busy}
              placeholder="For example: also check payments made at the weekend" />
            <div className="da-actions">
              <button className="da-btn" disabled={busy || pending || Boolean(aiMessage) || request.trim().length < 3}
                onClick={() => void act.ask(test.id, request.trim()).then((ok) => ok && setRequest(""))}>Ask AI</button>
              {pending ? <span className="muted da-hint">Decide on the proposed changes first.</span> : null}
            </div>
            {aiMessage ? <p className="da-warn">{aiMessage}</p> : null}
          </section>
        ) : null}
        <details className="da-more">
          <summary>More</summary>
          {test.path ? <Field label="In the audit plan">{test.path}</Field> : null}
          {scope?.text && scope.relevance === "analytics" ? <Field label="Why data helps">{scope.text}</Field> : null}
          {canWrite ? (
            <>
              {scope || requirements.length ? (
                <Field label="Edit">
                  {scope ? <button className="da-link da-block" onClick={() => setEditing({ kind: "scope", content: contentOf(scope), itemId: scope.id })}>Whether data helps with this test</button> : null}
                  {requirements.map((r) => <button key={r.id} className="da-link da-block" onClick={() => onSelect(`${test.id}/${r.id}`)}>{r.title}</button>)}
                </Field>
              ) : null}
              <Field label="Add yourself">
                <div className="da-actions">
                  <select aria-label="What to add" value={newKind} onChange={(e) => setNewKind(e.target.value as Kind)}>
                    <option value="analytic">Data check</option>
                    <option value="action">Request</option><option value="requirement">Something to show</option>
                    {scope ? null : <option value="scope">Whether data helps</option>}
                  </select>
                  <button className="da-btn" onClick={add}>Add…</button>
                </div>
              </Field>
            </>
          ) : null}
        </details>
      </aside>
    );
  }

  if (!item) return null;
  const f = item.kind === "analytic" ? FEASIBILITY[item.status || "uncertain"] : null;
  const others = item.test_ids.filter((t) => t !== selection.testId);
  const usedFor = assessment.tests.filter((t) => item.test_ids.includes(t.id));
  const byTable = assessment.tables.map((t) => [t.name, item.columns.filter((c) => c.table === t.id).map((c) => c.column)] as const).filter(([, columns]) => columns.length);
  const links = assessment.item_links[item.id] ?? [];
  return (
    <aside className="da-details">
      {close}
      {canWrite ? (
        <div className="da-actions">
          <button className="da-btn" disabled={busy} onClick={() => setEditing({ kind: item.kind, content: contentOf(item), itemId: item.id })}>Edit</button>
          <button className="da-btn da-btn-danger" disabled={busy} onClick={() => act.remove(item.id)}>{item.test_ids.length > 1 ? `Remove from all ${item.test_ids.length} tests` : "Remove"}</button>
        </div>
      ) : null}
      <div className="da-badges">
        {num.get(item.id) ? <Badge>{num.get(item.id)!}</Badge> : null}
        {f ? <Badge tone={f.tone}>{`${f.icon} ${f.label}`}</Badge> : null}
        {item.kind === "action" ? <Badge tone="amber">{ACTION_TYPE[item.action_type || "question"]}</Badge> : null}
        {assessment.handed_off[item.id] === item.revision ? <Badge tone="purple">Sent to analysis</Badge> : null}
      </div>
      <h4>{item.title || item.text}</h4>
      {assessment.affected_ids.includes(item.id) ? <p className="da-warn">Uses a table that is no longer selected.</p> : null}
      {assessment.unlinked_ids.includes(item.id) ? <p className="da-warn">Its tables do not fit together, so it only counts as partly possible.</p> : null}
      {item.text && item.kind !== "scope" ? <p>{item.text}</p> : null}
      {item.kind !== "action" && item.rationale ? <Field label="Why it is worth doing">{item.rationale}</Field> : null}
      {item.evidence ? <Field label="What you get">{item.evidence}</Field> : null}
      {item.missing.length ? <Field label="Missing">{item.missing.join("; ")}</Field> : null}
      {item.fields ? <Field label="What to ask for">{item.fields}</Field> : null}
      {item.kind === "action" && item.rationale ? <Field label="Why">{item.rationale}</Field> : null}
      {others.length && item.kind !== "requirement" ? <Field label="Used for">{usedFor.map((t) => <div key={t.id}>{num.get(t.id) ? `${num.get(t.id)}: ` : ""}{t.title}</div>)}</Field> : null}
      {item.kind === "action" && canWrite ? (
        <label className="da-field"><span>Status</span>
          <select value={item.request_status || "pending"} disabled={busy} onChange={(e) => act.setStatus(item.id, e.target.value as "pending" | "resolved" | "not_needed")}>
            {Object.entries(REQUEST_STATUS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
      ) : null}
      <details className="da-more" open={item.kind === "requirement"}>
        <summary>More</summary>
        {byTable.length ? <Field label="Uses">{byTable.map(([name, columns]) => <div key={name}>{name}: {columns.join(", ")}</div>)}</Field> : null}
        {item.requirement_ids.length ? <Field label="Helps to show">{linkedTitles(assessment, item.requirement_ids).join("; ")}</Field> : null}
        {links.length ? <Field label="Tables linked by">{links.map((l, i) => <div key={i}>{linkText(assessment, l)}</div>)}</Field> : null}
        {item.period ? <Field label="Period">{item.period}</Field> : null}
        <Field label="History">
          {item.history.map((h, i) => <div key={i}>{revisionText(h)}</div>)}
        </Field>
      </details>
    </aside>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return <div className="da-field"><span>{label}</span><div>{children}</div></div>;
}
