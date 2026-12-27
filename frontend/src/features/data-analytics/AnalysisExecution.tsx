import { useEffect, useState } from "react";
import { Badge } from "../../components/Badge";
import { AnalysisDetail } from "./AnalysisDetail";
import { executionApi } from "./executionApi";
import { EXECUTION_STATE, byTest, resultText, shownRun } from "./executionModel";
import type { Analysis } from "./executionTypes";
import { useSessionState } from "./session";

/** Analysis Execution: the checks sent from Coverage Assessment, and one of them at a time. */
export function AnalysisExecution({ projectId, canWrite, aiMessage, onCoverage }: { projectId: string; canWrite: boolean; aiMessage: string; onCoverage: () => void }) {
  const [analyses, setAnalyses] = useState<Analysis[] | null>(null);
  const [open, setOpen] = useSessionState<string>(`da:${projectId}:analysis`, "");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  const message = (err: unknown) => setError(err instanceof Error ? err.message : "The action could not be completed.");
  const load = () => executionApi.list(projectId).then(setAnalyses).catch(message);
  // Never lets a slow answer replace a newer state.
  const put = (next: Analysis) => setAnalyses((list) => list?.map((a) => (a.id === next.id && next.version >= a.version ? next : a)) ?? null);
  useEffect(() => { void load(); }, [projectId]);

  const running = (analyses ?? []).filter((a) => a.state === "running").map((a) => a.id).join();
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => running.split(",").forEach((id) => void executionApi.get(projectId, id).then(put).catch(message)), 800);
    return () => window.clearInterval(timer);
  }, [projectId, running]);

  async function act(label: string, call: () => Promise<Analysis>): Promise<boolean> {
    setBusy(label);
    setError("");
    try {
      put(await call());
      return true;
    } catch (err) {
      message(err);
      return false;
    } finally {
      setBusy("");
    }
  }

  const banner = error ? <div className="error-banner">{error}{error.includes("Reload") ? <> <button className="da-link" onClick={() => { setError(""); void load(); }}>Reload</button></> : null}</div> : null;
  if (!analyses) return banner ?? <p className="muted">Loading…</p>;
  if (!analyses.length) {
    return (
      <div className="da-empty">
        <strong>No checks here yet.</strong>
        <span className="muted">In Coverage Assessment, approve a test, open “Ready to run” and choose “Proceed to Analysis”.</span>
        <div><button className="da-btn da-btn-primary" onClick={onCoverage}>Go to Coverage Assessment</button></div>
      </div>
    );
  }
  const current = analyses.find((a) => a.id === open);
  if (current) return <>{banner}<AnalysisDetail key={current.id} projectId={projectId} analysis={current} canWrite={canWrite} aiMessage={aiMessage} busy={busy} act={act} onBack={() => { setError(""); setOpen(""); }} /></>;

  const accepted = analyses.filter((a) => a.state === "accepted").length;
  return (
    <div className="da-view">
      {banner}
      <p className="da-headline">{accepted} of {analyses.length} check{analyses.length === 1 ? "" : "s"} done.</p>
      <table className="da-table">
        <thead><tr><th>Check</th><th>Result</th><th>Status</th></tr></thead>
        {byTest(analyses).map((group) => (
          <tbody key={group.id}>
            <tr className="da-group"><th colSpan={3} scope="rowgroup">{group.title}</th></tr>
            {group.analyses.map((a) => {
              const run = shownRun(a);
              return (
                <tr key={a.id}>
                  <td>
                    <button className="da-link" onClick={() => setOpen(a.id)}>{a.definition.title}</button>
                    {a.definition.tests.length > 1 ? <div className="muted da-hint">Also for: {a.definition.tests.slice(1).map((t) => t.title).join("; ")}</div> : null}
                  </td>
                  <td>{run && run.workflow.hash === a.workflow?.hash ? resultText(run) : ""}</td>
                  <td><Badge tone={EXECUTION_STATE[a.state].tone}>{EXECUTION_STATE[a.state].label}</Badge></td>
                </tr>
              );
            })}
          </tbody>
        ))}
      </table>
    </div>
  );
}
