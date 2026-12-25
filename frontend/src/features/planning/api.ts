import { planningReadinessApi } from "../planning-readiness/api";
import { apiRequest } from "../../api/client";
import type { PlanningState } from "../../types";

export const planningApi = {
  get: (projectId: string) => apiRequest<PlanningState>(`/api/projects/${projectId}/planning`),
  update: (projectId: string, planning: PlanningState) =>
    apiRequest<PlanningState>(`/api/projects/${projectId}/planning`, { method: "PUT", body: JSON.stringify(planning) }),
  approve: (projectId: string) => apiRequest<PlanningState>(`/api/projects/${projectId}/planning/approve`, { method: "POST" }),
  reopen: (projectId: string) => apiRequest<PlanningState>(`/api/projects/${projectId}/planning/reopen`, { method: "POST" }),
  // Preserve the existing planning API surface for callers.
  readiness: planningReadinessApi.readiness,
  runReadinessReview: planningReadinessApi.runReadinessReview
};
