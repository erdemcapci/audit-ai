import type { RuntimeSettings } from "../../api/settingsApi";
import { AnalysisExecution } from "./AnalysisExecution";
import { CoverageAssessment } from "./CoverageAssessment";
import { useSessionState } from "./session";
import "./data-analytics.css";

type Tab = "coverage" | "execution" | "sampling";
const TABS: { id: Tab; label: string; ready: boolean }[] = [
  { id: "coverage", label: "Coverage Assessment", ready: true },
  { id: "execution", label: "Analysis Execution", ready: true },
  { id: "sampling", label: "Sampling & Sample Review", ready: false }
];

/** Data Analytics workspace. Sampling is not built yet and says so instead of pretending. */
export function DataAnalyticsScreen({ projectId, runtime, locked }: { projectId: string; runtime: RuntimeSettings | null; locked: boolean }) {
  const [tab, setTab] = useSessionState<Tab>(`da:${projectId}:tab`, "coverage");
  const hosted = runtime?.deploymentMode === "hosted";
  const canWrite = !hosted || Boolean(runtime?.isAdmin) || !locked;
  const aiMessage = runtime?.agentExecutionEnabled ? "" : hosted ? "AI agent execution is disabled in this hosted showcase." : "No AI provider is configured for agent execution.";
  return (
    <section className="screen-panel da-screen">
      <div className="screen-header">
        <h2>Data Analytics</h2>
      </div>
      <div className="da-tabs" role="tablist">
        {TABS.map((t) => (
          <button key={t.id} role="tab" aria-selected={tab === t.id} className={tab === t.id ? "active" : ""} onClick={() => setTab(t.id)}>
            {t.label}{t.ready ? "" : <span className="da-soon">Not available yet</span>}
          </button>
        ))}
      </div>
      {tab === "coverage" ? <CoverageAssessment projectId={projectId} canWrite={canWrite} aiMessage={aiMessage} onExecution={() => setTab("execution")} />
        : tab === "execution" ? <AnalysisExecution projectId={projectId} canWrite={canWrite} aiMessage={aiMessage} onCoverage={() => setTab("coverage")} /> : (
        <div className="da-empty">
          <strong>{TABS.find((t) => t.id === tab)?.label} is not built yet.</strong>
          <span className="muted">Sampling will work on the results you accept in Analysis Execution.</span>
        </div>
      )}
    </section>
  );
}
