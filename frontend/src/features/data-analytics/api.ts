import { apiRequest } from "../../api/client";
import type { Assessment, ItemContent, Kind, LibraryTable, TableVersion } from "./types";

const base = (projectId: string) => `/api/projects/${encodeURIComponent(projectId)}/data-analytics`;
const configured = String(import.meta.env.VITE_API_BASE_URL || "").trim().replace(/\/$/, "");
const post = <T>(path: string, body: unknown, method = "POST") => apiRequest<T>(path, { method, body: JSON.stringify(body) });

async function gzip(file: File): Promise<Blob> {
  const stream = file.stream().pipeThrough(new CompressionStream("gzip"));
  return new Response(stream).blob();
}

export const dataAnalyticsApi = {
  listTables: (projectId: string) => apiRequest<LibraryTable[]>(`${base(projectId)}/tables`),
  uploadTable: async (projectId: string, file: File) =>
    apiRequest<TableVersion>(`${base(projectId)}/tables?name=${encodeURIComponent(file.name)}`, { method: "POST", body: await gzip(file), headers: { "Content-Type": "application/gzip" } }),
  tableUrl: (projectId: string, tableId: string) => `${configured}${base(projectId)}/tables/${tableId}/file`,
  get: (projectId: string) => apiRequest<Assessment | null>(`${base(projectId)}/assessment`),
  assess: (projectId: string, body: { table_ids: string[]; test_ids: string[]; context: string; fresh: boolean }) =>
    post<Assessment>(`${base(projectId)}/assessment`, body),
  reassess: (projectId: string, version: number, tableIds: string[]) => post<Assessment>(`${base(projectId)}/assessment/reassess`, { version, table_ids: tableIds }),
  ask: (projectId: string, version: number, testId: string, request: string) => post<Assessment>(`${base(projectId)}/assessment/ask`, { version, test_id: testId, request }),
  decide: (projectId: string, version: number, accept: string[], reject: string[]) => post<Assessment>(`${base(projectId)}/assessment/changes`, { version, accept, reject }),
  addItem: (projectId: string, version: number, kind: Kind, content: ItemContent) => post<Assessment>(`${base(projectId)}/assessment/items`, { version, kind, content }),
  updateItem: (projectId: string, version: number, itemId: string, content: ItemContent) =>
    post<Assessment>(`${base(projectId)}/assessment/items/${itemId}`, { version, content }, "PUT"),
  removeItem: (projectId: string, version: number, itemId: string) =>
    apiRequest<Assessment>(`${base(projectId)}/assessment/items/${itemId}?version=${version}`, { method: "DELETE" }),
  setStatus: (projectId: string, version: number, itemId: string, status: "pending" | "resolved" | "not_needed") =>
    post<Assessment>(`${base(projectId)}/assessment/items/${itemId}/status`, { version, status }, "PUT"),
  approve: (projectId: string, version: number, testIds: string[]) => post<Assessment>(`${base(projectId)}/assessment/approve`, { version, test_ids: testIds }),
  handoff: (projectId: string, version: number, analyticIds: string[]) => post<Assessment>(`${base(projectId)}/assessment/handoffs`, { version, analytic_ids: analyticIds })
};
