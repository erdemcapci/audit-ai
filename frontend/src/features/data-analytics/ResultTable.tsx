import { useEffect, useState } from "react";
import { executionApi } from "./executionApi";
import type { Rows } from "./executionTypes";
import { samplingApi } from "./samplingApi";

const PAGE = 50;

/** One page of a saved result at a time. `step` shows the first rows of an earlier step instead, `sampleId` a sample of the result. */
export function ResultTable({ projectId, analysisId, runId = "", step = "", sampleId = "", size = PAGE }: { projectId: string; analysisId: string; runId?: string; step?: string; sampleId?: string; size?: number }) {
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<Rows | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let current = true;
    (sampleId ? samplingApi.rows(projectId, analysisId, sampleId, offset, size) : executionApi.rows(projectId, analysisId, runId, step, offset, size))
      .then((rows) => { if (current) { setData(rows); setError(""); } })
      .catch((err) => { if (current) setError(err instanceof Error ? err.message : "The rows could not be loaded."); });
    return () => { current = false; };
  }, [projectId, analysisId, runId, step, sampleId, offset, size]);

  if (error) return <div className="error-banner">{error}</div>;
  if (!data) return <p className="muted">Loading…</p>;
  if (!data.total) return <p className="muted">No rows.</p>;
  return (
    <div className="da-result">
      <div className="da-result-scroll" tabIndex={0} role="region" aria-label="Rows">
        <table className="da-table">
          <thead><tr>{data.columns.map((c, i) => <th key={c}>{!step && i === 0 ? "#" : c}</th>)}</tr></thead>
          <tbody>{data.rows.map((row, i) => <tr key={offset + i}>{row.map((v, j) => <td key={j} className={typeof v === "number" ? "da-number" : ""} title={!step && j === 0 ? `${data.columns[0]}: ${v}` : undefined}>{!step && j === 0 ? offset + i + 1 : v === null ? <span className="muted">–</span> : v}</td>)}</tr>)}</tbody>
        </table>
      </div>
      {!step && data.total > size ? (
        <div className="da-actions">
          <button className="da-btn" disabled={!offset} onClick={() => setOffset(Math.max(0, offset - size))}>Previous</button>
          <span className="muted da-hint">{(offset + 1).toLocaleString("en-US")}–{Math.min(offset + size, data.total).toLocaleString("en-US")} of {data.total.toLocaleString("en-US")}</span>
          <button className="da-btn" disabled={offset + size >= data.total} onClick={() => setOffset(offset + size)}>Next</button>
        </div>
      ) : null}
    </div>
  );
}
