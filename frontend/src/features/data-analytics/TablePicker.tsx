import { useEffect, useRef, useState } from "react";
import { dataAnalyticsApi } from "./api";
import type { LibraryTable } from "./types";

/** The project's tables (added here or tested in Data Quality) with checkboxes, plus "Add CSV file". */
export function TablePicker({ projectId, selected, onChange, canWrite, unused = {} }: {
  projectId: string;
  selected: string[];
  onChange: (ids: string[]) => void;
  canWrite: boolean;
  unused?: Record<string, string>; // tables the last run used in no check, with the reason
}) {
  const [tables, setTables] = useState<LibraryTable[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    dataAnalyticsApi.listTables(projectId).then((found) => {
      setTables(found);
      const left = selected.filter((id) => found.some((t) => t.id === id)); // a removed table must not be sent unseen
      if (left.length < selected.length) onChange(left);
    }).catch((err) => setError(err instanceof Error ? err.message : "Unable to load the tables."));
  }, [projectId]);

  async function upload(files: File[]) {
    setBusy(true);
    setError("");
    try {
      const added: string[] = [];
      for (const file of files) {
        if (!/\.(csv|tsv|txt)$/i.test(file.name)) throw new Error(`“${file.name}” is not a CSV file. Save it as CSV UTF-8 first.`);
        added.push((await dataAnalyticsApi.uploadTable(projectId, file)).id);
      }
      setTables(await dataAnalyticsApi.listTables(projectId));
      onChange([...new Set([...selected, ...added])]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The file could not be added.");
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  }

  async function remove(table: LibraryTable) {
    if (!window.confirm(`Remove “${table.name}” from this audit? Other audits keep their own copy.`)) return;
    setBusy(true);
    setError("");
    try {
      setTables(await dataAnalyticsApi.removeTable(projectId, table.id));
      onChange(selected.filter((id) => id !== table.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "The table could not be removed.");
    } finally {
      setBusy(false);
    }
  }

  const toggle = (id: string) => onChange(selected.includes(id) ? selected.filter((s) => s !== id) : [...selected, id]);
  return (
    <div className="da-picker">
      {tables === null ? <p className="muted">Loading tables…</p> : tables.length ? (
        <ul>
          {tables.map((t) => (
            <li key={t.id}>
              <label className={selected.includes(t.id) ? "checked" : ""}>
                <input type="checkbox" checked={selected.includes(t.id)} onChange={() => toggle(t.id)} disabled={!t.stored && !selected.includes(t.id)} />
                <span className="da-picker-name">{t.name}</span>
                <span className="muted">{t.rows.toLocaleString("en-US")} rows · {t.column_count} columns</span>
                {t.id in unused ? <span className="da-unused" title={unused[t.id]}>Not used last time</span> : null}
                {t.stored ? <a href={dataAnalyticsApi.tableUrl(projectId, t.id)} onClick={(e) => e.stopPropagation()}>Open</a> : <span className="da-warn">File no longer stored</span>}
                {canWrite ? <button type="button" className="da-link da-hint" disabled={busy} aria-label={`Remove ${t.name}`} onClick={(e) => { e.preventDefault(); void remove(t); }}>Remove</button> : null}
              </label>
            </li>
          ))}
        </ul>
      ) : <p className="muted">No tables yet. Add a CSV file, or test one in Data Quality Tests first.</p>}
      {canWrite ? (
        <div>
          <input ref={input} type="file" accept=".csv,.tsv,.txt,text/csv" multiple hidden onChange={(e) => { const files = Array.from(e.target.files ?? []); if (files.length) void upload(files); }} />
          <button className="da-btn" onClick={() => input.current?.click()} disabled={busy}>{busy ? "Adding…" : "+ Add CSV file"}</button>{" "}
          <span className="muted da-hint"> Kept in this audit only. Data Quality testing is optional.</span>
        </div>
      ) : null}
      {error ? <div className="error-banner">{error}</div> : null}
    </div>
  );
}
