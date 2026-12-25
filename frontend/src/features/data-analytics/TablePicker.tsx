import { useEffect, useRef, useState } from "react";
import { dataAnalyticsApi } from "./api";
import type { LibraryTable } from "./types";

/** Sample tables that fit together (frontend/public/sample-data). They cover most of a purchasing audit and leave a gap on purpose. */
const SAMPLES = ["sample_suppliers.csv", "sample_bank_detail_changes.csv", "sample_orders_and_receipts.csv", "sample_invoices_and_payments.csv"];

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
    dataAnalyticsApi.listTables(projectId).then(setTables).catch((err) => setError(err instanceof Error ? err.message : "Unable to load the tables."));
  }, [projectId]);

  async function upload(getFiles: () => Promise<File[]>, only = false) {
    setBusy(true);
    setError("");
    try {
      const added: string[] = [];
      for (const file of await getFiles()) {
        if (!/\.(csv|tsv|txt)$/i.test(file.name)) throw new Error(`“${file.name}” is not a CSV file. Save it as CSV UTF-8 first.`);
        added.push((await dataAnalyticsApi.uploadTable(projectId, file)).id);
      }
      setTables(await dataAnalyticsApi.listTables(projectId));
      onChange([...new Set([...(only ? [] : selected), ...added])]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The file could not be added.");
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  }

  const sampleFiles = (names: string[]) => () => Promise.all(names.map(async (name) => {
    const response = await fetch(`${import.meta.env.BASE_URL}sample-data/${name}`);
    if (!response.ok) throw new Error("The sample tables could not be loaded.");
    return new File([await response.blob()], name, { type: "text/csv" });
  }));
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
              </label>
            </li>
          ))}
        </ul>
      ) : <p className="muted">No tables yet. Add a CSV file, or test one in Data Quality Tests first.</p>}
      {canWrite ? (
        <div>
          <input ref={input} type="file" accept=".csv,.tsv,.txt,text/csv" multiple hidden onChange={(e) => { const files = Array.from(e.target.files ?? []); if (files.length) void upload(async () => files); }} />
          <button className="da-btn" onClick={() => input.current?.click()} disabled={busy}>{busy ? "Adding…" : "+ Add CSV file"}</button>{" "}
          <button className="da-btn" title="Selects only the four sample tables." onClick={() => void upload(sampleFiles(SAMPLES), true)} disabled={busy}>Use sample tables</button>
          <span className="muted da-hint"> Stored once in the project, shared with Data Quality. Data Quality testing is optional.</span>
        </div>
      ) : null}
      {error ? <div className="error-banner">{error}</div> : null}
    </div>
  );
}
