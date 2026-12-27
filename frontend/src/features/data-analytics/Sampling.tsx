import { useEffect, useState } from "react";
import { Badge } from "../../components/Badge";
import { byTest } from "./executionModel";
import { SampleDetail } from "./SampleDetail";
import { samplingApi, type Sampling as Result } from "./samplingApi";
import { useSessionState } from "./session";

/** Sampling: the accepted results of Analysis Execution, and one of them at a time. */
export function Sampling({ projectId, canWrite, aiMessage, onExecution }: { projectId: string; canWrite: boolean; aiMessage: string; onExecution: () => void }) {
  const [results, setResults] = useState<Result[] | null>(null);
  const [open, setOpen] = useSessionState<string>(`da:${projectId}:sampling`, "");
  const [error, setError] = useState("");
  useEffect(() => {
    if (!open) samplingApi.list(projectId).then(setResults).catch((err) => setError(err instanceof Error ? err.message : "The results could not be loaded."));
  }, [projectId, open]);

  if (open) return <SampleDetail key={open} projectId={projectId} id={open} canWrite={canWrite} aiMessage={aiMessage} onBack={() => { setError(""); setOpen(""); }} />;
  if (error) return <div className="error-banner">{error}</div>;
  if (!results) return <p className="muted">Loading…</p>;
  if (!results.length) {
    return (
      <div className="da-empty">
        <strong>No results to sample yet.</strong>
        <span className="muted">Accept a result in Analysis Execution, then choose here which records to look at.</span>
        <div><button className="da-btn da-btn-primary" onClick={onExecution}>Go to Analysis Execution</button></div>
      </div>
    );
  }
  return (
    <div className="da-view">
      <p className="da-headline">Choose which records to look at.</p>
      <table className="da-table">
        <thead><tr><th>Accepted result</th><th>Records</th><th>Sample</th></tr></thead>
        {byTest(results).map((group) => (
          <tbody key={group.id}>
            <tr className="da-group"><th colSpan={3} scope="rowgroup">{group.title}</th></tr>
            {group.items.map((r) => {
              const last = r.samples[r.samples.length - 1];
              return (
                <tr key={r.id}>
                  <td><button className="da-link" onClick={() => setOpen(r.id)}>{r.title}</button></td>
                  <td>{r.run_id ? r.records.toLocaleString("en-US") : "–"}</td>
                  <td>{last ? last.run_id === r.run_id ? <Badge tone="green">{`✓ ${last.plan.size.toLocaleString("en-US")} selected`}</Badge> : <Badge tone="amber">Result changed</Badge>
                    : <Badge tone="neutral">{r.records ? "No sample yet" : "Nothing to sample"}</Badge>}</td>
                </tr>
              );
            })}
          </tbody>
        ))}
      </table>
    </div>
  );
}
