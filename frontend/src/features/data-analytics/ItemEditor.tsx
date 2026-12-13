import { useState } from "react";
import { ACTION_TYPE, FEASIBILITY, live } from "./model";
import type { Assessment, ColumnRef, ItemContent, Kind } from "./types";

const KIND_LABEL: Record<Kind, string> = { scope: "Relevance", requirement: "Requirement", analytic: "Analytic", procedure: "Procedure", action: "Request or action" };

/** One form for every kind; only the fields that apply are shown. The server checks columns and links again. */
export function ItemEditor({ assessment, kind, initial, busy, onSave, onCancel }: {
  assessment: Assessment;
  kind: Kind;
  initial: ItemContent;
  busy: boolean;
  onSave: (content: ItemContent) => void;
  onCancel: () => void;
}) {
  const [c, setC] = useState<ItemContent>(initial);
  const set = (patch: Partial<ItemContent>) => setC((prev) => ({ ...prev, ...patch }));
  const toggle = (list: string[], id: string) => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);
  const items = live(assessment.items).filter((i) => i.test_ids.some((t) => c.test_ids.includes(t)));
  const titles = new Map(assessment.tests.map((t) => [t.id, t.title]));
  const hasColumn = (ref: ColumnRef) => c.columns.some((x) => x.table === ref.table && x.column === ref.column);
  const multiTest = kind === "analytic" || kind === "procedure" || kind === "action";

  return (
    <form className="da-editor" onSubmit={(e) => { e.preventDefault(); onSave(c); }}>
      <h5>{KIND_LABEL[kind]}</h5>
      {kind === "scope" ? (
        <label>Is data analytics relevant for this test?
          <select value={c.relevance} onChange={(e) => set({ relevance: e.target.value as ItemContent["relevance"] })}>
            <option value="analytics">Yes, data can help</option>
            <option value="not_analytics">No, a manual procedure</option>
          </select>
        </label>
      ) : (
        <label>{kind === "requirement" ? "What must be true" : "Title"}
          <input value={c.title} onChange={(e) => set({ title: e.target.value })} maxLength={300} required />
        </label>
      )}
      {kind !== "requirement" && kind !== "action" ? (
        <label>{kind === "scope" ? "Why" : kind === "analytic" ? "What it checks" : "Description"}
          <textarea rows={2} value={c.text} onChange={(e) => set({ text: e.target.value })} />
        </label>
      ) : null}
      {kind === "analytic" ? (
        <>
          <label>Status
            <select value={c.status || "uncertain"} onChange={(e) => set({ status: e.target.value as ItemContent["status"] })}>
              {Object.entries(FEASIBILITY).map(([value, f]) => <option key={value} value={value}>{f.label}</option>)}
            </select>
          </label>
          <fieldset>
            <legend>Columns used</legend>
            {assessment.tables.map((table) => (
              <div key={table.id} className="da-editor-table">
                <span className="muted">{table.name}</span>
                <div className="da-chips">
                  {table.columns.map((col) => {
                    const ref = { table: table.id, column: col.name };
                    return (
                      <label key={col.name} className={`da-chip${hasColumn(ref) ? " on" : ""}`}>
                        <input type="checkbox" checked={hasColumn(ref)} onChange={() => set({ columns: hasColumn(ref) ? c.columns.filter((x) => !(x.table === ref.table && x.column === ref.column)) : [...c.columns, ref] })} />
                        {col.name}
                      </label>
                    );
                  })}
                </div>
              </div>
            ))}
          </fieldset>
          <label>Missing fields <span className="muted">(one per line)</span>
            <textarea rows={2} value={c.missing.join("\n")} onChange={(e) => set({ missing: e.target.value.split("\n").map((s) => s.trimStart()) })} />
          </label>
          <label>What the result would show
            <input value={c.evidence} onChange={(e) => set({ evidence: e.target.value })} />
          </label>
          <label>Priority
            <select value={c.priority || "medium"} onChange={(e) => set({ priority: e.target.value as ItemContent["priority"] })}>
              <option value="high">High</option><option value="medium">Medium</option><option value="low">Low</option>
            </select>
          </label>
        </>
      ) : null}
      {kind === "procedure" ? (
        <label>Type
          <select value={c.procedure_type || "manual"} onChange={(e) => set({ procedure_type: e.target.value as ItemContent["procedure_type"] })}>
            <option value="manual">Manual procedure</option>
            <option value="follow_up">Follow-up, only if an analytic finds exceptions</option>
          </select>
        </label>
      ) : null}
      {kind === "procedure" && c.procedure_type === "follow_up" ? (
        <label>After which analytic
          <select value={c.after_id} onChange={(e) => set({ after_id: e.target.value })}>
            <option value="">Choose</option>
            {items.filter((i) => i.kind === "analytic").map((i) => <option key={i.id} value={i.id}>{i.title}</option>)}
          </select>
        </label>
      ) : null}
      {kind === "action" ? (
        <>
          <label>Type
            <select value={c.action_type || "question"} onChange={(e) => set({ action_type: e.target.value as ItemContent["action_type"] })}>
              {Object.entries(ACTION_TYPE).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </label>
          <label>Fields and their meaning<input value={c.fields} onChange={(e) => set({ fields: e.target.value })} /></label>
          <label>Period or scope<input value={c.period} onChange={(e) => set({ period: e.target.value })} /></label>
          <label className="da-inline"><input type="checkbox" checked={c.conditional} onChange={(e) => set({ conditional: e.target.checked })} /> Only needed if exceptions are found</label>
          <Checks label="For" options={items.filter((i) => i.kind === "analytic" || i.kind === "procedure").map((i) => [i.id, i.title])} value={c.for_ids} onToggle={(id) => set({ for_ids: toggle(c.for_ids, id) })} />
        </>
      ) : null}
      {kind === "analytic" || kind === "procedure" ? (
        <Checks label="Requirements it supports" options={items.filter((i) => i.kind === "requirement").map((i) => [i.id, i.title])} value={c.requirement_ids}
          onToggle={(id) => set({ requirement_ids: toggle(c.requirement_ids, id) })} />
      ) : null}
      {multiTest ? (
        <Checks label="Audit tests" options={assessment.test_ids.map((t) => [t, titles.get(t) ?? t])} value={c.test_ids} onToggle={(id) => set({ test_ids: toggle(c.test_ids, id) })} />
      ) : null}
      {kind !== "scope" ? (
        <label>{kind === "action" ? "Why it is needed" : "Rationale"}<textarea rows={2} value={c.rationale} onChange={(e) => set({ rationale: e.target.value })} /></label>
      ) : null}
      <div className="da-actions">
        <button type="submit" className="da-btn da-btn-primary" disabled={busy}>Save</button>
        <button type="button" className="da-btn" onClick={onCancel} disabled={busy}>Cancel</button>
      </div>
    </form>
  );
}

function Checks({ label, options, value, onToggle }: { label: string; options: string[][]; value: string[]; onToggle: (id: string) => void }) {
  if (!options.length) return null;
  return (
    <fieldset>
      <legend>{label}</legend>
      {options.map(([id, title]) => (
        <label key={id} className="da-inline"><input type="checkbox" checked={value.includes(id)} onChange={() => onToggle(id)} /> {title}</label>
      ))}
    </fieldset>
  );
}
