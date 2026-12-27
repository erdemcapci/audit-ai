import { apiRequest } from "../../api/client";
import type { Rows } from "./executionTypes";

export type Method = "random" | "highest" | "groups" | "all";
export type SamplePlan = { method: Method; size: number; columns: string[]; share: "proportional" | "equal"; seed: number | null };
export type Group = { value: string; records: number; selected: number };
export type Sample = {
  id: string; number: number; run_id: string; table_id: string; plan: SamplePlan; reason: string; model: string; population: number; groups: Group[]; created_at: string;
};
/** An accepted result and the samples drawn from it. */
export type Sampling = {
  id: string;
  version: number;
  title: string;
  intent: string;
  tests: { id: string; title: string; path: string }[];
  kind: "exceptions" | "list";
  run_id: string;
  records: number;
  columns: { name: string; number: boolean; distinct: number; groups: Group[] }[];
  suggestion: { plan: SamplePlan; reason: string; model: string } | null;
  samples: Sample[];
};

const root = (projectId: string) => `/api/projects/${encodeURIComponent(projectId)}/data-analytics/samples`;
const configured = String(import.meta.env.VITE_API_BASE_URL || "").trim().replace(/\/$/, "");
const post = (path: string, body: unknown) => apiRequest<Sampling>(path, { method: "POST", body: JSON.stringify(body) });

export const samplingApi = {
  list: (projectId: string) => apiRequest<Sampling[]>(root(projectId)),
  get: (projectId: string, id: string) => apiRequest<Sampling>(`${root(projectId)}/${id}`),
  suggest: (projectId: string, s: Sampling) => post(`${root(projectId)}/${s.id}/suggest`, { version: s.version, run_id: s.run_id }),
  create: (projectId: string, s: Sampling, plan: SamplePlan) => post(`${root(projectId)}/${s.id}`, { version: s.version, run_id: s.run_id, plan: plan.method === "all" ? { ...plan, size: s.records } : plan }),
  rows: (projectId: string, id: string, sampleId: string, offset: number, limit: number) => apiRequest<Rows>(`${root(projectId)}/${id}/${sampleId}/rows?offset=${offset}&limit=${limit}`),
  fileUrl: (projectId: string, id: string, sampleId: string) => `${configured}${root(projectId)}/${id}/${sampleId}/file`
};
