import { useEffect, useState } from "react";
import { Badge } from "../../components/Badge";
import { dataAnalyticsApi } from "./api";
import { Changes } from "./Changes";
import { CoverageGraph, Legend } from "./CoverageGraph";
import { Details, type Act } from "./Details";
import { STATE, type Filter } from "./model";
import { ReadyForAnalysis } from "./ReadyForAnalysis";
import { Requests } from "./Requests";
import { Setup } from "./Setup";
import { TablePicker } from "./TablePicker";
import type { Assessment } from "./types";

/** Keeps a small piece of view state (filter, focus, selection) for the session, per project. */
function useSessionState<T>(key: string, initial: T): [T, (value: T) => void] {
  const [value, setValue] = useState<T>(() => {
    const saved = sessionStorage.getItem(key);
    return saved ? (JSON.parse(saved) as T) : initial;
  });
  return [value, (next: T) => { setValue(next); sessionStorage.setItem(key, JSON.stringify(next)); }];
}

export function CoverageAssessment({ projectId, canWrite, aiMessage }: { projectId: string; canWrite: boolean; aiMessage: string }) {
  const [assessment, setAssessment] = useState<Assessment | null | undefined>(undefined);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [mode, setMode] = useState<"view" | "fresh" | "data">("view");
  const [dataSelection, setDataSelection] = useState<string[]>([]);
  const [filter, setFilter] = useSessionState<Filter>(`da:${projectId}:filter`, "relevant");
  const [focus, setFocus] = useSessionState<string | null>(`da:${projectId}:focus`, null);
  const [selected, setSelected] = useSessionState<string | null>(`da:${projectId}:selected`, null);

  const load = () => dataAnalyticsApi.get(projectId).then(setAssessment).catch((err) => setError(err instanceof Error ? err.message : "Unable to load the assessment."));
  useEffect(() => { void load(); }, [projectId]);

  async function run(label: string, call: () => Promise<Assessment>): Promise<boolean> {
    setBusy(label);
    setError("");
    try {
      setAssessment(await call());
      return true;
    } catch (err) {
      setError(err instanceof Error ? err.message : "The action could not be completed.");
      return false;
    } finally {
      setBusy("");
    }
  }

  if (assessment === undefined) return error ? <div className="error-banner">{error}</div> : <p className="muted">Loading…</p>;
  if (assessment === null || mode === "fresh") {
    if (!canWrite) return <div className="da-empty"><strong>No coverage assessment yet.</strong></div>;
    return (
      <>
        {error ? <div className="error-banner">{error}</div> : null}
        <Setup projectId={projectId} initialTables={assessment?.table_ids ?? []} fresh={Boolean(assessment)} busy={Boolean(busy)} aiMessage={aiMessage}
          onCancel={assessment ? () => setMode("view") : undefined}
          onAssess={(body) => void run("Assessing coverage…", () => dataAnalyticsApi.assess(projectId, body)).then((ok) => { if (ok) { setMode("view"); setFocus(null); setSelected(null); } })} />
      </>
    );
  }

  const a = assessment;
  const v = a.version;
  const pending = a.pending.length > 0;
  const toApprove = a.coverage.filter((c) => !c.approved && c.state !== "not_assessed").map((c) => c.test_id);
  const act: Act = {
    approve: (testIds) => void run("Approving…", () => dataAnalyticsApi.approve(projectId, v, testIds)),
    save: (kind, content, itemId) => run("Saving…", () => itemId ? dataAnalyticsApi.updateItem(projectId, v, itemId, content) : dataAnalyticsApi.addItem(projectId, v, kind, content)),
    remove: (itemId) => void run("Removing…", () => dataAnalyticsApi.removeItem(projectId, v, itemId)).then((ok) => ok && setSelected(null)),
    setStatus: (itemId, status) => void run("Saving…", () => dataAnalyticsApi.setStatus(projectId, v, itemId, status)),
    ask: (testId, request) => run("Asking the AI…", () => dataAnalyticsApi.ask(projectId, v, testId, request))
  };
  const t = a.totals;

  return (
    <div className="da-view">
      <div className="da-strip">
        <div className="da-counters">
          <div><strong>{t.analytics_relevant}</strong><span>of {t.tests} tests can use data</span></div>
          <div><strong>{t.supported}<small> / {t.requirements}</small></strong><span>requirements supported by data{t.partial ? ` (${t.partial} more partly)` : ""}</span></div>
          <div><strong>{t.feasible_analytics}</strong><span>available analytics</span></div>
          <div><strong>{t.additional}</strong><span>additional procedures</span></div>
          <div><strong>{t.open_actions}</strong><span>open requests</span></div>
          <div><strong>{t.approved_tests}<small> / {t.tests - t.not_assessed}</small></strong><span>tests approved</span></div>
        </div>
        {a.summary ? <p className="da-summary">{a.summary}</p> : null}
        <p className="muted da-hint">Coverage shows what the data could support. It is not audit work done or assurance given. Counts are calculated by code from the requirements{t.approved_tests < t.tests - t.not_assessed ? "; until approved they are provisional" : ""}.</p>
      </div>

      {a.demo ? <div className="da-banner">Demo mode: fixed rules instead of an AI model. Column meanings are guessed from names and tests are matched by keywords.</div> : null}
      {a.stale ? <div className="da-banner da-banner-warn">The audit plan changed after this assessment. Check the affected tests, or reassess.</div> : null}
      {a.missing_table_ids.length ? <div className="da-banner da-banner-warn">{a.missing_table_ids.length} selected file{a.missing_table_ids.length === 1 ? " is" : "s are"} no longer stored. Their column lists are kept.</div> : null}
      {a.affected_ids.length ? <div className="da-banner da-banner-warn">{a.affected_ids.length} analytic{a.affected_ids.length === 1 ? " uses" : "s use"} a table that is no longer selected. They are marked in the graph.</div> : null}
      {error ? <div className="error-banner">{error}{error.includes("changed") ? <> <button className="da-link" onClick={() => { setError(""); void load(); }}>Reload</button></> : null}</div> : null}
      {busy ? <div className="da-busy">{busy}</div> : null}

      <div className="da-databar">
        <span><strong>Data:</strong> {a.tables.map((tb) => tb.name).join(", ")}</span>
        {canWrite && mode !== "data" ? (
          <>
            <button className="da-btn" disabled={Boolean(busy) || pending} onClick={() => { setDataSelection(a.table_ids); setMode("data"); }}>Change data and reassess</button>
            <button className="da-btn" disabled={Boolean(busy)} onClick={() => setMode("fresh")}>Start fresh</button>
          </>
        ) : null}
        <span className="muted">{a.archived ? `${a.archived} earlier assessment${a.archived === 1 ? "" : "s"} kept · ` : ""}Updated {new Date(a.updated_at).toLocaleString("en-GB")}</span>
      </div>
      {mode === "data" ? (
        <div className="da-reassess">
          <TablePicker projectId={projectId} selected={dataSelection} onChange={setDataSelection} canWrite={canWrite} />
          <div className="da-actions">
            <button className="da-btn da-btn-primary" disabled={!dataSelection.length || Boolean(busy) || Boolean(aiMessage)}
              onClick={() => void run("Reassessing…", () => dataAnalyticsApi.reassess(projectId, v, dataSelection)).then((ok) => ok && setMode("view"))}>Reassess with this data</button>
            <button className="da-btn" onClick={() => setMode("view")}>Cancel</button>
            <span className="muted da-hint">The AI proposes changes only; approved work stays until you accept a change.</span>
          </div>
        </div>
      ) : null}

      {pending ? <Changes key={a.pending.map((c) => c.id).join()} assessment={a} busy={Boolean(busy)} canWrite={canWrite}
        onDecide={(accept, reject) => void run("Applying…", () => dataAnalyticsApi.decide(projectId, v, accept, reject))} /> : null}

      <div className="da-toolbar">
        <div className="da-segmented" role="group" aria-label="Which tests">
          <button className={filter === "relevant" && !focus ? "active" : ""} onClick={() => { setFilter("relevant"); setFocus(null); }}>Analytics-relevant tests</button>
          <button className={filter === "all" && !focus ? "active" : ""} onClick={() => { setFilter("all"); setFocus(null); }}>All tests</button>
        </div>
        <select value={focus ?? ""} onChange={(e) => { setFocus(e.target.value || null); setSelected(e.target.value || null); }} aria-label="Show one test">
          <option value="">Show one test…</option>
          {a.tests.map((test) => {
            const state = a.coverage.find((c) => c.test_id === test.id)?.state ?? "not_assessed";
            return <option key={test.id} value={test.id}>{test.title} · {STATE[state].label}</option>;
          })}
        </select>
        {focus ? <Badge tone="blue">One test</Badge> : null}
        {canWrite && toApprove.length ? (
          <button className="da-btn" disabled={Boolean(busy) || pending}
            onClick={() => { if (window.confirm(`Approve ${toApprove.length} test${toApprove.length === 1 ? "" : "s"} with all their requirements, analytics, procedures and requests as they are now?`)) act.approve(toApprove); }}>
            Approve all ({toApprove.length})
          </button>
        ) : null}
      </div>

      <div className="da-main">
        <CoverageGraph assessment={a} filter={filter} focus={focus} selected={selected} onSelect={setSelected} />
        <Details assessment={a} selected={selected} focus={focus} canWrite={canWrite} aiMessage={aiMessage} busy={Boolean(busy)} act={act}
          onSelect={setSelected} onFocus={setFocus} />
      </div>
      <Legend />

      <Requests assessment={a} canWrite={canWrite} busy={Boolean(busy)} onSelect={setSelected}
        onStatus={(itemId, status) => act.setStatus(itemId, status)} />
      <ReadyForAnalysis assessment={a} canWrite={canWrite} busy={Boolean(busy)}
        onSend={(ids) => void run("Saving…", () => dataAnalyticsApi.handoff(projectId, v, ids))} />
    </div>
  );
}
