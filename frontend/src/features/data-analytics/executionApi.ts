import { apiRequest } from "../../api/client";
import type { Analysis, Rows } from "./executionTypes";

const root = (projectId: string) => `/api/projects/${encodeURIComponent(projectId)}/data-analytics/analyses`;
const configured = String(import.meta.env.VITE_API_BASE_URL || "").trim().replace(/\/$/, "");
const post = (projectId: string, id: string, action: string, body: unknown = {}) =>
  apiRequest<Analysis>(`${root(projectId)}/${id}/${action}`, { method: "POST", body: JSON.stringify(body) });

export const executionApi = {
  list: (projectId: string) => apiRequest<Analysis[]>(root(projectId)),
  get: (projectId: string, id: string) => apiRequest<Analysis>(`${root(projectId)}/${id}`),
  prepare: (projectId: string, a: Analysis) => post(projectId, a.id, "prepare", { version: a.version }),
  ask: (projectId: string, a: Analysis, request: string) => post(projectId, a.id, "ask", { version: a.version, request }),
  decide: (projectId: string, a: Analysis, accept: boolean) => post(projectId, a.id, "proposal", { version: a.version, accept }),
  /** The hash is the one of the steps on screen: only those are approved. */
  approve: (projectId: string, a: Analysis, run: boolean) => post(projectId, a.id, "approve", { version: a.version, hash: a.workflow?.hash ?? "", run }),
  run: (projectId: string, a: Analysis) => post(projectId, a.id, "run", { version: a.version }),
  cancel: (projectId: string, a: Analysis) => post(projectId, a.id, "cancel"),
  accept: (projectId: string, a: Analysis, runId: string, accepted: boolean) => post(projectId, a.id, "accept", { version: a.version, run_id: runId, accepted }),
  rows: (projectId: string, id: string, runId: string, step: string, offset: number, limit: number) =>
    apiRequest<Rows>(`${root(projectId)}/${id}/runs/${runId}/rows?step=${encodeURIComponent(step)}&offset=${offset}&limit=${limit}`),
  fileUrl: (projectId: string, id: string, runId: string) => `${configured}${root(projectId)}/${id}/runs/${runId}/file`
};
