import { useState } from "react";
import { Badge } from "../../components/Badge";
import { executionApi } from "./executionApi";
import { EXECUTION_STATE, changeList, plural, resultText, shownRun, sqlLayout, sqlParts, stepLabels } from "./executionModel";
import type { Analysis, Run } from "./executionTypes";
import { ResultTable } from "./ResultTable";
import { StepMap } from "./StepMap";

const time = (at: string) => new Date(at).toLocaleString("en-GB", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });

/** One check: its result first, then the steps behind it. SQL is there for who wants it. */
export function AnalysisDetail({ projectId, analysis: a, canWrite, aiMessage, busy, act, onBack }: {
  projectId: string;
  analysis: Analysis;
  canWrite: boolean;
  aiMessage: string;
  busy: string;
  act: (label: string, call: () => Promise<Analysis>) => Promise<boolean>;
  onBack: () => void;
}) {
  const [step, setStep] = useState("");
  const [request, setRequest] = useState("");
  const [openRun, setOpenRun] = useState("");
  const running = a.state === "running";
  const locked = Boolean(busy) || running;
  const w = a.proposal?.workflow ?? a.workflow;
  const last = a.runs[a.runs.length - 1];
  const run = a.runs.find((r) => r.id === openRun) ?? shownRun(a);
  const old = Boolean(run && run.workflow.hash !== a.workflow?.hash);
  const counted: Run | undefined = a.proposal ? undefined : [...a.runs].reverse().find((r) => r.workflow.hash === w?.hash);
  const labels = w ? stepLabels(w) : new Map<string, { label: string; title: string }>();
  const chosen = w?.steps.find((s) => s.name === step);
  const approved = Boolean(a.approval && a.approval.hash === a.workflow?.hash);
  const failed = last?.status === "failed" && last.workflow.hash === a.workflow?.hash ? last : null;
  const name = (id: string) => last?.workflow.steps.find((s) => s.name === id)?.title ?? last?.workflow.tables.find((t) => t.name === id)?.file ?? "";
  const ask = (text: string) => void act("Asking the AI…", () => executionApi.ask(projectId, a, text)).then((ok) => { if (ok) { setRequest(""); setStep(""); } });
  const prepare = () => void act("Writing the steps. This can take a minute…", () => executionApi.prepare(projectId, a));

  return (
    <div className="da-view">
      <div className="da-top">
        <div>
          <button className="da-link da-hint" onClick={onBack}>← All checks</button>
          <p className="da-headline">{a.definition.title} <Badge tone={EXECUTION_STATE[a.state].tone}>{EXECUTION_STATE[a.state].label}</Badge></p>
          <p className="muted da-hint">{a.definition.intent}</p>
        </div>
      </div>

      {a.check_changed && canWrite && !running ? <div className="da-banner da-banner-warn">This check changed in Coverage Assessment after the steps were written. <button className="da-link" disabled={locked || Boolean(aiMessage)} onClick={prepare}>Write new steps</button></div> : null}
      {busy && !running ? <div className="da-busy" role="status">{busy}</div> : null}
      {running && last ? (
        <div className="da-busy da-running" role="status">
          <span>Running{name(last.step) ? `: ${name(last.step)}` : ""}…</span>
          {canWrite ? <button className="da-btn" onClick={() => void act("", () => executionApi.cancel(projectId, a))}>Cancel</button> : null}
        </div>
      ) : null}
      {failed && !running ? (
        <div className="error-banner">
          <strong>The run stopped{name(failed.step) ? ` at “${name(failed.step)}”` : ""}.</strong> {failed.error}{" "}
          {canWrite && !a.proposal && !aiMessage ? <button className="da-link" disabled={locked} onClick={() => ask("The last run failed. Correct the steps so that they work, without changing what the check does.")}>Ask AI to fix it</button> : null}
        </div>
      ) : null}
      {last?.status === "cancelled" && !running && last.workflow.hash === a.workflow?.hash ? <div className="da-banner">The last run was cancelled.</div> : null}

      {!w ? (
        <div className="da-empty">
          <strong>The AI writes the steps, you approve them, then they run on your computer.</strong>
          <span className="muted">Nothing runs before you approve it.</span>
          {canWrite ? <div><button className="da-btn da-btn-primary" disabled={locked || Boolean(aiMessage)} onClick={prepare}>Prepare the steps</button></div> : null}
          {aiMessage ? <span className="da-warn">{aiMessage}</span> : null}
        </div>
      ) : null}

      {run && !a.proposal ? (
        <section className="da-card">
          <div className="da-section-head">
            <h4>{resultText(run)}</h4>
            <div className="da-actions">
              <a className="da-btn" href={executionApi.fileUrl(projectId, a.id, run.id)}>Download CSV</a>
              {canWrite && !old ? (run.id === a.accepted_run_id
                ? <button className="da-btn" disabled={locked} onClick={() => void act("Saving…", () => executionApi.accept(projectId, a, run.id, false))}>Undo accept</button>
                : <button className="da-btn da-btn-primary" disabled={locked} onClick={() => void act("Saving…", () => executionApi.accept(projectId, a, run.id, true))}>Accept result</button>) : null}
            </div>
          </div>
          {old ? <div className="da-banner da-banner-warn">This result comes from earlier steps, not from the ones below.</div> : null}
          {run.notes.length ? (
            <details className="da-hint">
              <summary>⚠ {plural(run.notes.length, "note")} on how the files were read</summary>
              {run.notes.map((n) => <p key={n.file + n.text}><strong>{n.file}</strong>: {n.text}</p>)}
            </details>
          ) : null}
          <ResultTable key={run.id} projectId={projectId} analysisId={a.id} runId={run.id} />
        </section>
      ) : null}

      {a.proposal && a.workflow ? (
        <section className="da-changes">
          <div className="da-section-head">
            <h4>Suggested change</h4>
            {canWrite ? (
              <div className="da-actions">
                <button className="da-btn da-btn-primary" disabled={locked} onClick={() => void act("Saving…", () => executionApi.decide(projectId, a, true))}>Accept</button>
                <button className="da-btn" disabled={locked} onClick={() => void act("Saving…", () => executionApi.decide(projectId, a, false))}>Reject</button>
              </div>
            ) : null}
          </div>
          <p>{a.proposal.change}</p>
          {changeList(a.proposal.workflow, a.workflow).map((line) => <span key={line} className="da-hint">{line}</span>)}
        </section>
      ) : null}

      {w ? (
        <section className="da-card">
          <div className="da-section-head">
            <h4>{a.proposal ? "How it would work" : "How it works"}</h4>
            {canWrite && !a.proposal ? (
              <div className="da-actions">
                {approved ? <button className={run && !old ? "da-btn" : "da-btn da-btn-primary"} disabled={locked} onClick={() => void act("Starting…", () => executionApi.run(projectId, a))}>{run && !old ? "Run again" : "Run"}</button> : (
                  <>
                    <button className="da-btn da-btn-primary" disabled={locked} onClick={() => void act("Starting…", () => executionApi.approve(projectId, a, true))}>Approve & run</button>
                    <button className="da-btn" disabled={locked} onClick={() => void act("Saving…", () => executionApi.approve(projectId, a, false))}>Approve only</button>
                  </>
                )}
              </div>
            ) : null}
          </div>
          <p>{w.explanation}</p>
          {w.assumptions.length ? (
            <div className={approved && !a.proposal ? "da-banner" : "da-banner da-banner-warn"}>
              <strong>{approved && !a.proposal ? "The steps assume:" : "Please confirm before you approve:"}</strong>
              <ul className="da-list">{w.assumptions.map((x) => <li key={x}>{x}</li>)}</ul>
            </div>
          ) : null}
          <StepMap workflow={w} counts={counted?.counts} before={a.proposal ? a.workflow : null} selected={step} onSelect={setStep} />
          {chosen ? (
            <div className="da-step">
              <strong><span className="da-id">{labels.get(chosen.name)?.label}</span> {chosen.title}</strong>
              <p>{chosen.summary}</p>
              <div className="da-reads">
                <span className="muted">Uses</span>
                <div>{chosen.inputs.map((i) => {
                  const from = labels.get(i);
                  return (
                    <span key={i}>
                      <span className="da-id">{from?.label}</span>{" "}
                      {w.steps.some((s) => s.name === i) ? <button className="da-link" onClick={() => setStep(i)}>{from?.title}</button> : from?.title}{" "}
                      <code>{i}</code>
                    </span>
                  );
                })}</div>
                <span className="muted">Creates</span>
                <div><span><span className="da-id">{labels.get(chosen.name)?.label}</span> <code>{chosen.name}</code></span></div>
              </div>
              {counted ? <p className="muted da-hint">{chosen.inputs.map((i) => counted.counts[i] === undefined ? "" : plural(counted.counts[i], "row")).filter(Boolean).join(" + ")} in, {counted.counts[chosen.name] === undefined ? "not calculated" : `${plural(counted.counts[chosen.name], "row")} out`}</p> : null}
              {counted?.status === "completed" && chosen !== w.steps[w.steps.length - 1] ? (
                <details><summary>First rows</summary><ResultTable key={counted.id + chosen.name} projectId={projectId} analysisId={a.id} runId={counted.id} step={chosen.name} size={20} /></details>
              ) : null}
              <details><summary>SQL</summary><pre className="da-sql">{sqlParts(sqlLayout(chosen.sql), chosen.inputs).map((p, i) => p.table ? (
                <span key={i} className="da-sql-table" title={p.inside ? "Made inside this step" : `${labels.get(p.table)?.label} · ${labels.get(p.table)?.title}`}>
                  {p.text}{p.read ? <span className="da-id">{p.inside ? "this step" : labels.get(p.table)?.label}</span> : null}
                </span>
              ) : p.text)}</pre></details>
            </div>
          ) : <p className="muted da-hint">Click a step to see what it does.</p>}
        </section>
      ) : null}

      {a.workflow && canWrite && !a.proposal ? (
        <section className="da-card">
          <h4>Change something?</h4>
          {a.reply ? <div className="da-banner">{a.reply}</div> : null}
          <textarea rows={2} maxLength={2000} aria-label="What should change?" placeholder="For example: leave out amounts below 100" value={request} disabled={locked} onChange={(e) => setRequest(e.target.value)} />
          <div className="da-actions">
            <button className="da-btn" disabled={locked || request.trim().length < 3 || Boolean(aiMessage)} onClick={() => ask(request.trim())}>Ask AI</button>
            <span className="muted da-hint">{aiMessage || "You see the change first. The AI gets the first 10 rows of the result, not your whole data."}</span>
          </div>
        </section>
      ) : null}

      {a.workflow ? (
        <details className="da-advanced">
          <summary>History</summary>
          <p className="da-hint">Steps written {time(a.workflow.created_at)}{a.workflow.model ? ` (${a.workflow.model})` : ""}{approved && a.approval ? `, approved ${time(a.approval.at)}` : ", not approved yet"}.</p>
          {[...a.runs].reverse().map((r) => (
            <p key={r.id} className="da-hint">
              {time(r.started_at)} · {r.status === "completed" ? resultText(r) : r.status}{r.id === a.accepted_run_id ? " · accepted" : ""}{r.workflow.hash === a.workflow?.hash ? "" : " · earlier steps"}
              {r.status === "completed" ? <> · {r.table_id} {r.id === run?.id ? null : <button className="da-link" onClick={() => setOpenRun(r.id)}>Show</button>}</> : null}
            </p>
          ))}
        </details>
      ) : null}
    </div>
  );
}
