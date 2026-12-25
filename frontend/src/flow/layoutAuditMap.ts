import type { AuditMapResponse } from "../types";

export function calculateRequiredNodeSize(
  nodeData: { title?: string; description?: string; agentType?: string; lastError?: string },
  currentWidth = 560
): { width: number; height: number } {
  const minWidth = 560;
  const minHeight = nodeData.agentType ? 190 : 140;
  const width = Math.max(currentWidth, minWidth);
  const titleLength = nodeData.title?.length || 0;
  // An agent card shows its last error, not its prompt.
  const descriptionLength = (nodeData.agentType ? nodeData.lastError : nodeData.description)?.length || 0;
  // Measured from the card styles in flow.css. Same sum as calculate_required_node_size in the backend.
  const titleLines = Math.max(1, Math.ceil(titleLength / Math.floor((width - 36) / 11)));
  const descriptionLines = Math.ceil(descriptionLength / Math.floor((width - 36) / 8.4));
  const height = Math.ceil((nodeData.agentType ? 162 : 78) + titleLines * 28 + descriptionLines * 25.1);
  return { width, height: Math.max(height, minHeight) };
}

export function layoutAuditMap(map: AuditMapResponse): AuditMapResponse {
  return map;
}
