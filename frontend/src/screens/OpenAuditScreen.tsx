import { useEffect, useState } from "react";
import { projectsApi } from "../api/projectsApi";
import { Button } from "../components/Button";
import { Card } from "../components/Card";
import type { AuditProject } from "../types";

export function OpenAuditScreen({
  onOpenExisting,
  onStartNew,
  onHome,
  hosted = false
}: {
  onOpenExisting: (projectId: string) => void;
  onStartNew: () => void;
  onHome: () => void;
  hosted?: boolean;
}) {
  const [projects, setProjects] = useState<AuditProject[] | null>(null);
  const [error, setError] = useState("");

  function load() {
    setError("");
    setProjects(null);
    projectsApi.list().then(setProjects).catch((err) => {
      setError(err instanceof Error ? err.message : "The audits could not be loaded.");
      setProjects([]);
    });
  }

  useEffect(load, []);

  return (
    <main className="start-screen">
      <section className="simple-page">
        <div className="simple-page-header">
          <p className="eyebrow">Open workspace</p>
          <h1>Open existing audit</h1>
          <p className="hero-copy">
            {hosted ? "Continue with an audit in this shared demo workspace." : "Continue from a local audit workspace already stored on this machine."}
          </p>
          <div className="button-row">
            <Button type="button" variant="ghost" onClick={onHome}>Home</Button>
            <Button type="button" variant="secondary" onClick={onStartNew}>Start New Audit</Button>
          </div>
        </div>
        {projects === null ? <p className="muted">Loading audits…</p> : null}
        {error ? (
          <Card className="empty-open-card">
            <h2>The audits could not be loaded</h2>
            <p className="muted">{error}</p>
            <Button type="button" onClick={load}>Try again</Button>
          </Card>
        ) : null}
        {projects?.length ? (
          <div className="recent-grid">
            {projects.map((project) => (
              <button key={project.id} className="recent-card" onClick={() => onOpenExisting(project.id)}>
                <strong>{project.title}</strong>
                <span>{project.description || "No description provided."}</span>
              </button>
            ))}
          </div>
        ) : null}
        {projects && !projects.length && !error ? (
          <Card className="empty-open-card">
            <h2>{hosted ? "No audits yet" : "No local audits yet"}</h2>
            <p className="muted">Create a new audit workspace first, then it will appear here.</p>
            <Button type="button" onClick={onStartNew}>Start New Audit</Button>
          </Card>
        ) : null}
      </section>
    </main>
  );
}
