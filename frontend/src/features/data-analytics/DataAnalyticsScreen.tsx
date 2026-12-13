import { useState } from "react";
import type { RuntimeSettings } from "../../api/settingsApi";
import { CoverageAssessment } from "./CoverageAssessment";
import "./data-analytics.css";

type Tab = "coverage" | "execution" | "sampling";
const TABS: { id: Tab; label: string; ready: boolean }[] = [
  { id: "coverage", label: "Coverage Assessment", ready: true },
  { id: "execution", label: "Analysis Execution", ready: false },
  { id: "sampling", label: "Sampling & Sample Review", ready: false }
];

/** Data Analytics workspace. Only Coverage Assessment (3A) exists yet; the other tabs say so instead of pretending. */
export function DataAnalyticsScreen({ projectId, runtime, locked }: { projectId: string; runtime: RuntimeSettings | null; locked: boolean }) {
  const [tab, setTab] = useState<Tab>("coverage");
  const hosted = runtime?.deploymentMode === "hosted";
  const canWrite = !hosted || Boolean(runtime?.isAdmin) || !locked;
  const aiMessage = runtime?.agentExecutionEnabled ? "" : hosted ? "AI agent execution is disabled in this hosted showcase." : "No AI provider is configured for agent execution.";
  return (
    <section className="screen-panel da-screen">
      <div className="screen-header">
        <div>
          <h2>Data Analytics</h2>
          <p className="muted">What your data lets you test now, what remains, and what you need to ask for.</p>
        </div>
      </div>
      <div className="da-tabs" role="tablist">
        {TABS.map((t) => (
          <button key={t.id} role="tab" aria-selected={tab === t.id} className={tab === t.id ? "active" : ""} onClick={() => setTab(t.id)}>
            {t.label}{t.ready ? "" : <span className="da-soon">Not available yet</span>}
          </button>
        ))}
      </div>
      {tab === "coverage" ? <CoverageAssessment projectId={projectId} canWrite={canWrite} aiMessage={aiMessage} /> : (
        <div className="da-empty">
          <strong>{TABS.find((t) => t.id === tab)?.label} is not built yet.</strong>
          <span className="muted">
            {tab === "execution"
              ? "Analytics you send with Proceed to Analysis are saved and will be waiting here when this step is built."
              : "Sampling will work on the results of Analysis Execution once both are built."}
          </span>
        </div>
      )}
    </section>
  );
}
