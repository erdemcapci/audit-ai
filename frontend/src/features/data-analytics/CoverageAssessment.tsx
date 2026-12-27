import { useEffect, useRef, useState } from "react";
import { dataAnalyticsApi } from "./api";
import { Changes } from "./Changes";
import { CoverageGraph } from "./CoverageGraph";
import { Details, type Act } from "./Details";
import { Extras } from "./Extras";
import { STATE, headline, isOpenRequest, parseSelection, readyAnalytics, removedText, versionLabel, type Filter } from "./model";
import { ReadyForAnalysis } from "./ReadyForAnalysis";
import { Requests } from "./Requests";
import { useSessionState } from "./session";
import { Setup } from "./Setup";
import { TableLinks } from "./TableLinks";
import type { Assessment, TestState } from "./types";

type View = "map" | "ready";
const STATES: TestState[] = ["covered", "partly", "no_data", "not_assessed"];

export function CoverageAssessment({ projectId, canWrite, aiMessage, onExecution }: { projectId: string; canWrite: boolean; aiMessage: string; onExecution: () => void }) {
  const [assessment, setAssessment] = useState<Assessment | null | undefined>(undefined);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [mode, setMode] = useState<"view" | "run">("view");
  const [view, setView] = useSessionState<View>(`da:${projectId}:view`, "map");
  const [filter, setFilter] = useSessionState<Filter>(`da:${projectId}:show`, "all");
  const [selected, setSelected] = useSessionState<string | null>(`da:${projectId}:open`, null);
  const [search, setSearch] = useState("");
  const [removed, setRemoved] = useState("");
  const main = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLDivElement>(null);

  const load = () => dataAnalyticsApi.get(projectId).then(setAssessment).catch((err) => setError(err instanceof Error ? err.message : "Unable to load the assessment."));
  useEffect(() => { void load(); }, [projectId]);

  async function run(label: string, call: () => Promise<Assessment>): Promise<boolean> {
    setBusy(label);
    setError("");
    setRemoved("");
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
  if (assessment === null || mode === "run") {
    if (!canWrite) return <div className="da-empty"><strong>No coverage assessment yet.</strong></div>;
    return (
      <>
        {error ? <div className="error-banner">{error}</div> : null}
        <Setup projectId={projectId} current={assessment} busy={Boolean(busy)} aiMessage={aiMessage}
          onCancel={assessment ? () => setMode("view") : undefined}
          onAssess={(body) => void run("Assessing coverage…", () => dataAnalyticsApi.assess(projectId, body)).then((ok) => { if (ok) { setMode("view"); setView("map"); setFilter("all"); setSelected(null); } })} />
      </>
    );
  }

  const a = assessment;
  const v = a.version;
  const pending = a.pending.length > 0;
  const earlier = a.runs.length > 0 && a.runs[0].id !== a.id;
  const count = (state: TestState) => a.coverage.filter((c) => c.state === state).length;
  const outside = a.tests.filter((t) => a.coverage.some((c) => c.test_id === t.id && c.state === "not_analytics"));
  const show: Filter = STATES.some((s) => s === filter && count(s)) ? filter : "all"; // the last test of a group may have moved on
  const toApprove = a.coverage.filter((c) => !c.approved && c.state !== "not_assessed" && c.state !== "not_analytics").map((c) => c.test_id);
  const requests = a.items.filter(isOpenRequest).length;
  const ready = readyAnalytics(a).filter((i) => a.handed_off[i.id] !== i.revision).length;
  const unused = a.tables.filter((t) => t.id in a.unused);
  const wide = a.demo ? [] : a.tables.filter((t) => a.columns_left_out[t.id]);
  const warnings = [
    earlier ? "This is an earlier version." : "",
    a.stale_ids.length ? "The audit plan changed after this assessment." : "",
    a.unlinked_ids.length || a.affected_ids.length ? "Some checks no longer fit the selected data. They are marked with ⚠." : "",
    a.missing_table_ids.length ? "A selected file is no longer stored." : ""
  ].filter(Boolean);
  const act: Act = {
    approve: (testIds, approved = true) => void run(approved ? "Approving…" : "Saving…", () => dataAnalyticsApi.approve(projectId, v, testIds, approved)),
    save: (kind, content, itemId) => run("Saving…", () => itemId ? dataAnalyticsApi.updateItem(projectId, v, itemId, content) : dataAnalyticsApi.addItem(projectId, v, kind, content)),
    remove: (itemId) => {
      let text = "";
      void run("Removing…", async () => { const next = await dataAnalyticsApi.removeItem(projectId, v, itemId); text = removedText(next); return next; })
        .then((ok) => { if (ok) { setSelected(null); setRemoved(text); } });
    },
    setStatus: (itemId, status) => void run("Saving…", () => dataAnalyticsApi.setStatus(projectId, v, itemId, status)),
    ask: (testId, request) => run("Asking the AI…", () => dataAnalyticsApi.ask(projectId, v, testId, request))
  };
  const runAgain = () => { setError(""); setMode("run"); };
  const openRun = (id: string) => void run("Opening…", () => dataAnalyticsApi.openRun(projectId, v, id)).then((ok) => { if (ok) { setFilter("all"); setSelected(null); } });
  const showRequests = () => { setView("map"); window.setTimeout(() => list.current?.scrollIntoView({ block: "start" })); };
  const open = parseSelection(selected);

  return (
    <div className="da-view">
      <div className="da-top">
        <div>
          <p className="da-headline">{headline(a)} {requests ? <button className="da-link" onClick={showRequests}>{requests} request{requests === 1 ? "" : "s"} would help close the gaps ↓</button> : null}</p>
          <p className="muted da-hint">{a.demo ? "Demo mode: simple rules instead of AI. " : ""}Based on {a.tables.filter((t) => !(t.id in a.unused)).map((t) => t.name).join(", ") || "no table"}. This shows what is possible, not work already done.</p>
          {unused.length ? (
            <details className="muted da-hint">
              <summary>{unused.length} table{unused.length === 1 ? " is" : "s are"} not used by any check. Why?</summary>
              {unused.map((t) => <p key={t.id}><strong>{t.name}</strong>: {a.unused[t.id] || "no check needs its columns."}</p>)}
            </details>
          ) : null}
        </div>
        {canWrite ? (
          <div className="da-actions">
            {a.runs.length > 1 ? (
              <label className="da-version">Run version
                <select value={a.id} disabled={Boolean(busy)} onChange={(e) => openRun(e.target.value)}>
                  {a.runs.map((r) => <option key={r.id} value={r.id}>{versionLabel(r, r.id === a.runs[0].id)}</option>)}
                </select>
              </label>
            ) : null}
            <button className="da-btn" disabled={Boolean(busy) || pending} onClick={runAgain}>Run again</button>
            {toApprove.length ? (
              <button className="da-btn da-btn-primary" disabled={Boolean(busy) || pending}
                onClick={() => { if (window.confirm(`Approve ${toApprove.length} test${toApprove.length === 1 ? "" : "s"} with the checks and requests as they are now?`)) act.approve(toApprove); }}>
                Approve all ({toApprove.length})
              </button>
            ) : null}
          </div>
        ) : null}
      </div>

      {warnings.length && !pending ? <div className="da-banner da-banner-warn">{warnings.join(" ")} {canWrite && !earlier ? <button className="da-link" onClick={runAgain}>Run again</button> : null}</div> : null}
      {error ? <div className="error-banner">{error}{error.includes("changed") ? <> <button className="da-link" onClick={() => { setError(""); void load(); }}>Reload</button></> : null}</div> : null}
      {busy ? <div className="da-busy">{busy}</div> : null}

      {pending ? <Changes key={a.pending.map((c) => c.id).join()} assessment={a} busy={Boolean(busy)} canWrite={canWrite}
        onDecide={(accept, reject) => void run("Applying…", () => dataAnalyticsApi.decide(projectId, v, accept, reject))} /> : null}

      <div className="da-toolbar">
        <div className="da-segmented" role="group" aria-label="View">
          <button className={view !== "ready" ? "active" : ""} onClick={() => setView("map")}>Map</button>
          <button className={view === "ready" ? "active" : ""} onClick={() => { setView("ready"); setSelected(null); }}>Ready to run ({ready})</button>
        </div>
        {view !== "ready" ? (
          <>
            <div className="da-filters" role="group" aria-label="Show tests">
              <button className={show === "all" ? "active" : ""} onClick={() => setFilter("all")}>All {a.coverage.length - outside.length}</button>
              {STATES.filter(count).map((s) => (
                <button key={s} className={show === s ? "active" : ""} onClick={() => setFilter(s)}><i className={`da-dot da-tone-${STATE[s].tone}`} />{STATE[s].label} {count(s)}</button>
              ))}
            </div>
            <input className="da-search" type="search" placeholder="Find a test" aria-label="Find a test" value={search} onChange={(e) => setSearch(e.target.value)} />
          </>
        ) : null}
      </div>

      <div className="da-main" ref={main}>
        {view !== "ready" ? <CoverageGraph assessment={a} filter={show} search={search} selected={selected} onSelect={setSelected} /> : null}
        {view === "ready" ? <ReadyForAnalysis key={v} assessment={a} canWrite={canWrite} busy={Boolean(busy)} onSelect={(id) => setSelected(`/${id}`)}
          onExecution={onExecution}
          onSend={(ids) => void run("Saving…", () => dataAnalyticsApi.handoff(projectId, v, ids)).then((ok) => { if (ok) onExecution(); })} /> : null}
        {selected ? <Details key={selected} assessment={a} selection={open} canWrite={canWrite} aiMessage={aiMessage} busy={Boolean(busy)} act={act} onSelect={setSelected} /> : null}
        {removed && canWrite ? (
          <div className="da-undo" role="status">{removed} <button onClick={() => void run("Undoing…", () => dataAnalyticsApi.undoRemoval(projectId, v))}>Undo</button></div>
        ) : null}
      </div>

      {view !== "ready" ? (
        <div ref={list}>
          <Requests key={a.id} assessment={a} canWrite={canWrite} busy={Boolean(busy)} onStatus={act.setStatus}
            onSelect={(id) => { setSelected(`/${id}`); main.current?.scrollIntoView({ block: "start" }); }} />
        </div>
      ) : null}

      {view !== "ready" ? <Extras assessment={a} canWrite={canWrite && !pending} busy={Boolean(busy)} onAdd={(content) => void act.save("analytic", content)} /> : null}

      {view !== "ready" && outside.length ? (
        <details className="da-advanced">
          <summary>{outside.length} audit test{outside.length === 1 ? " is" : "s are"} not shown: data analytics cannot answer {outside.length === 1 ? "it" : "them"}</summary>
          {outside.map((t) => <button key={t.id} className="da-link da-block" onClick={() => { setSelected(t.id); main.current?.scrollIntoView({ block: "start" }); }}>{t.title}</button>)}
        </details>
      ) : null}

      <details className="da-advanced">
        <summary>Advanced</summary>
        <TableLinks assessment={a} canWrite={canWrite} busy={Boolean(busy)} onSave={(links) => run("Checking the links…", () => dataAnalyticsApi.setLinks(projectId, v, links))} />
        {wide.length ? <p className="da-hint">Very wide tables: the AI did not see the last {wide.map((t) => `${a.columns_left_out[t.id]} columns of ${t.name}`).join(", ")}. Put important columns first or remove unused ones.</p> : null}
        <p className="muted da-hint">Last updated {new Date(a.updated_at).toLocaleString("en-GB")}</p>
      </details>
    </div>
  );
}
