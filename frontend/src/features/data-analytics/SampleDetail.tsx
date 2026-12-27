import { useEffect, useState } from "react";
import { plural } from "./executionModel";
import { ResultTable } from "./ResultTable";
import { samplingApi, type SamplePlan, type Sampling } from "./samplingApi";
import { METHODS, columnsFor, planProblem, planText, startPlan, withColumn } from "./samplingModel";

/** One accepted result: how to select records, then the records selected. */
export function SampleDetail({ projectId, id, canWrite, aiMessage, onBack }: { projectId: string; id: string; canWrite: boolean; aiMessage: string; onBack: () => void }) {
  const [s, setS] = useState<Sampling | null>(null);
  const [plan, setPlan] = useState<SamplePlan | null>(null);
  const [editing, setEditing] = useState(false);
  const [shown, setShown] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  const load = () => samplingApi.get(projectId, id).then((next) => { setS(next); setPlan(startPlan(next)); setError(""); }).catch(fail);
  const fail = (err: unknown) => setError(err instanceof Error ? err.message : "The action could not be completed.");
  useEffect(() => { void load(); }, [projectId, id]);

  async function act(label: string, call: () => Promise<Sampling>, done: (next: Sampling) => void) {
    setBusy(label);
    setError("");
    try {
      const next = await call();
      setS(next);
      done(next);
    } catch (err) {
      fail(err);
    } finally {
      setBusy("");
    }
  }

  const back = <button className="da-link da-hint" onClick={onBack}>← All results</button>;
  const banner = error ? <div className="error-banner">{error}{error.includes("Reload") ? <> <button className="da-link" onClick={() => void load()}>Reload</button></> : null}</div> : null;
  if (!s || !plan) return <div className="da-view"><div>{back}</div>{banner ?? <p className="muted">Loading…</p>}</div>;

  const latest = s.samples[s.samples.length - 1];
  const sample = s.samples.find((x) => x.id === shown) ?? latest;
  const form = canWrite && Boolean(s.run_id && s.records) && (editing || !latest);
  const columns = columnsFor(s, plan.method);
  const problem = planProblem(s, plan);
  const change = (next: Partial<SamplePlan>) => setPlan({ ...plan, ...next });
  const suggested = s.suggestion;
  const unchanged = suggested && (["method", "size", "columns", "share"] as const).every((k) => String(suggested.plan[k]) === String(plan[k]));

  return (
    <div className="da-view">
      <div className="da-top">
        <div>
          {back}
          <p className="da-headline">{s.title}</p>
          <p className="muted da-hint">{s.run_id ? `${plural(s.records, s.kind === "exceptions" ? "possible exception" : "record")} in the accepted result.` : "The result is no longer accepted in Analysis Execution."}</p>
        </div>
      </div>
      {banner}
      {busy ? <div className="da-busy" role="status">{busy}</div> : null}
      {s.run_id && !s.records ? <div className="da-empty"><strong>The result has no records, so there is nothing to sample.</strong></div> : null}

      {form ? (
        <section className="da-card da-editor">
          <div className="da-section-head">
            <h4>How to select the records</h4>
            <button className="da-btn" disabled={Boolean(busy || aiMessage)} title={aiMessage || undefined} onClick={() => void act("Asking the AI…", () => samplingApi.suggest(projectId, s), (next) => setPlan(startPlan(next)))}>Suggest with AI</button>
          </div>
          {suggested && unchanged ? <div className="da-banner"><strong>Suggested:</strong> {suggested.reason}</div>
            : suggested ? <p className="da-hint">You changed the suggestion. <button className="da-link" onClick={() => setPlan(startPlan(s))}>Use it again</button></p> : null}
          <fieldset disabled={Boolean(busy)}>
            <legend>Method</legend>
            {METHODS.map((m) => {
              const usable = m.id === "random" || m.id === "all" || columnsFor(s, m.id).length > 0;
              return (
                <label key={m.id} className="da-inline da-method">
                  <input type="radio" name="method" checked={plan.method === m.id} disabled={!usable} onChange={() => change({ method: m.id, columns: plan.columns.filter((c) => columnsFor(s, m.id).includes(c)) })} />
                  <span><strong>{m.label}</strong> <span className="muted">{usable ? m.hint : "No column in this result fits."}</span></span>
                </label>
              );
            })}
          </fieldset>
          {plan.method !== "all" ? (
            <div className="da-plan">
              <label>Records
                <input type="number" min={1} max={s.records} value={plan.size || ""} disabled={Boolean(busy)} onChange={(e) => change({ size: Number(e.target.value) })} />
              </label>
              {[...plan.columns, ""].slice(0, columns.length).map((column, i) => (
                <label key={i}>{i ? "and" : plan.method === "highest" ? "Highest values of" : "Groups of"}
                  <select value={column} disabled={Boolean(busy)} onChange={(e) => setPlan(withColumn(plan, i, e.target.value))}>
                    <option value="">{!plan.columns.length ? "Choose…" : column ? "Remove" : "Add a column…"}</option>
                    {columns.filter((c) => c === column || !plan.columns.includes(c)).map((c) => <option key={c}>{c}</option>)}
                  </select>
                </label>
              ))}
              {plan.method === "groups" ? (
                <label>From each group
                  <select value={plan.share} disabled={Boolean(busy)} onChange={(e) => change({ share: e.target.value as SamplePlan["share"] })}>
                    <option value="proportional">In proportion to its size</option>
                    <option value="equal">The same number</option>
                  </select>
                </label>
              ) : null}
            </div>
          ) : null}
          {plan.columns.length > 1 && plan.method === "highest" ? <p className="da-hint">The columns take turns, each adding its next highest record.</p> : null}
          {plan.columns.length > 1 && plan.method === "groups" ? <p className="da-hint">Every combination of the values is a group.</p> : null}
          <div className="da-actions">
            <button className="da-btn da-btn-primary" disabled={Boolean(busy || problem)} onClick={() => void act("Selecting…", () => samplingApi.create(projectId, s, plan), () => { setEditing(false); setShown(""); })}>
              {plan.method === "all" ? `Select all ${s.records.toLocaleString("en-US")} records` : "Select records"}
            </button>
            {latest ? <button className="da-btn" disabled={Boolean(busy)} onClick={() => { setEditing(false); setPlan(startPlan(s)); }}>Cancel</button> : null}
            <span className="muted da-hint">{problem || aiMessage}</span>
          </div>
        </section>
      ) : null}

      {sample && !form ? (
        <section className="da-card">
          <div className="da-section-head">
            <h4>{sample.plan.size.toLocaleString("en-US")} of {plural(sample.population, "record")} selected</h4>
            <div className="da-actions">
              {s.samples.length > 1 ? (
                <label className="da-version">Version
                  <select value={sample.id} onChange={(e) => setShown(e.target.value)}>
                    {[...s.samples].reverse().map((x) => <option key={x.id} value={x.id}>{x.number}{x === latest ? " (latest)" : ""} · {plural(x.plan.size, "record")}</option>)}
                  </select>
                </label>
              ) : null}
              {canWrite && s.run_id && s.records ? <button className="da-btn" disabled={Boolean(busy)} onClick={() => setEditing(true)}>Select again</button> : null}
              <a className="da-btn da-btn-primary" href={samplingApi.fileUrl(projectId, s.id, sample.id)}>Download Excel</a>
            </div>
          </div>
          {s.run_id && sample.run_id !== s.run_id ? <div className="da-banner da-banner-warn">This sample comes from an earlier result, not from the one accepted now.</div> : null}
          <p>{planText(sample.plan)} <span className="muted">{sample.reason}</span></p>
          {sample.groups.length ? (
            <details>
              <summary>{sample.groups.filter((g) => g.selected).length} of {plural(sample.groups.length, "group")} in the sample</summary>
              <table className="da-table da-groups">
                <thead><tr><th>{sample.plan.columns.join(" · ")}</th><th className="da-number">Selected</th><th className="da-number">In the result</th></tr></thead>
                <tbody>{sample.groups.map((g) => <tr key={g.value}><td>{g.value}</td><td className="da-number">{g.selected.toLocaleString("en-US")}</td><td className="da-number">{g.records.toLocaleString("en-US")}</td></tr>)}</tbody>
              </table>
            </details>
          ) : null}
          <ResultTable key={sample.id} projectId={projectId} analysisId={s.id} sampleId={sample.id} />
        </section>
      ) : null}
    </div>
  );
}
