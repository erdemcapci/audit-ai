import { buildArtifactPresentations } from "../features/planning-readiness/presentation";
import { useCallback, useEffect, useMemo, useState } from "react";
import type { Node } from "@xyflow/react";

import { agentsApi } from "../api/agentsApi";
import { fieldworkApi } from "../api/fieldworkApi";
import { findingsApi } from "../api/findingsApi";
import { planningApi } from "../features/planning/api";
import { projectsApi } from "../api/projectsApi";
import { reportsApi } from "../api/reportsApi";
import type { RuntimeSettings } from "../api/settingsApi";
import { BrandingFooter, LinkedInLogoLink } from "../components/BrandingFooter";
import { Button } from "../components/Button";
import { LoadingState } from "../components/LoadingState";
import { Modal } from "../components/Modal";
import { Select } from "../components/Select";
import { TextArea } from "../components/TextArea";
import { AuditMapCanvas, type MapHierarchyFilters } from "../flow/AuditMapCanvas";
import { calculateRequiredNodeSize } from "../flow/layoutAuditMap";
import { AutoLayoutPanel } from "../panels/AutoLayoutPanel";
import { DetailPanel } from "../panels/DetailPanel";
import type {
  AgentDefinition,
  AgentOutputConflict,
  AgentRunMode,
  AuditMapResponse,
  AuditProject,
  AutoLayoutConfig,
  FieldworkState,
  FindingsState,
  FlowNodeData,
  MapStateUpdate,
  PlanningState,
  ReportState
} from "../types";
import { PlanningReadinessScreen } from "../features/planning-readiness/PlanningReadinessScreen";
import { PlanningScreen } from "../features/planning/PlanningScreen";
import { DataQualityScreen } from "../features/data-quality/DataQualityScreen";
import { DataAnalyticsScreen } from "../features/data-analytics/DataAnalyticsScreen";
import { WorkspaceSidebar } from "../components/WorkspaceSidebar";
import { PLANNING_SCREENS, type WorkspaceScreen } from "../navigation";
import { SettingsScreen } from "./SettingsScreen";
import { AgentRunLogsScreen } from "./AgentRunLogsScreen";

type PhaseFilter = "all" | "planning" | "fieldwork" | "reporting" | "execution";

const SHOW_AUDIT_PLAN_PAGE = false;
const VISIBLE_WORKSPACE_TABS: WorkspaceScreen[] = SHOW_AUDIT_PLAN_PAGE ? ["Map", "Readiness", "Audit Plan", "Data Quality", "Data Analytics", "Settings", "Agent Logs"] : ["Map", "Readiness", "Data Quality", "Data Analytics", "Settings", "Agent Logs"];
const PRIMARY_WORKSPACE_TABS: WorkspaceScreen[] = SHOW_AUDIT_PLAN_PAGE ? ["Map", "Readiness", "Audit Plan"] : ["Map", "Readiness"];
const PLANNING_AGENT_TYPES = new Set(["workstream_generator", "objective_generator", "risk_generator", "test_generator"]);
const PLANNING_NODE_TYPES = new Set(["phaseNode", "auditNode", "workstreamNode", "objectiveNode", "riskNode", "testNode", "agentNode"]);

type PendingAgentRun = {
  agentId: string;
  inputNodeIds: string[];
  conflicts: AgentOutputConflict[];
  roughFindingText?: string;
  temporaryContent?: string;
};

type PendingFindingAgentRun = {
  agentId: string;
  inputNodeIds: string[];
  selectedInputNodeId: string;
};

function renderMarkdownPreview(markdown: string) {
  const lines = markdown.split("\n");
  return lines.map((line, index) => {
    if (line.startsWith("### ")) return <h4 key={index}>{line.replace(/^### /, "")}</h4>;
    if (line.startsWith("## ")) return <h3 key={index}>{line.replace(/^## /, "")}</h3>;
    if (line.startsWith("# ")) return <h2 key={index}>{line.replace(/^# /, "")}</h2>;
    if (line.startsWith("- ")) return <li key={index}>{line.replace(/^- /, "")}</li>;
    if (!line.trim()) return <div key={index} className="markdown-gap" />;
    return <p key={index}>{line}</p>;
  });
}

function agentPhase(agentType: string): PhaseFilter {
  if (agentType === "finding_draft_agent") return "fieldwork";
  if (agentType === "report_draft_agent") return "reporting";
  return "planning";
}

function planningOnlyMap(map: AuditMapResponse | null): AuditMapResponse | null {
  if (!map) return null;
  const nodes = map.nodes.filter((node) => {
    if (node.type === "phaseNode") return node.data.phase === "planning";
    if (node.type === "agentNode") return PLANNING_AGENT_TYPES.has(String(node.data.agentType || ""));
    return PLANNING_NODE_TYPES.has(node.type);
  });
  const visibleNodeIds = new Set(nodes.map((node) => node.id));
  return {
    nodes,
    edges: map.edges.filter((edge) => visibleNodeIds.has(edge.source) && visibleNodeIds.has(edge.target))
  };
}

export function AuditWorkspace({
  projectId,
  onReset,
  runtime,
  onRuntimeChanged
}: {
  projectId: string;
  onReset: () => void;
  runtime: RuntimeSettings | null;
  onRuntimeChanged?: () => Promise<unknown>;
}) {
  const [project, setProject] = useState<AuditProject | null>(null);
  const [planning, setPlanning] = useState<PlanningState | null>(null);
  const [fieldwork, setFieldwork] = useState<FieldworkState | null>(null);
  const [findings, setFindings] = useState<FindingsState | null>(null);
  const [report, setReport] = useState<ReportState | null>(null);
  const [map, setMap] = useState<AuditMapResponse | null>(null);
  const [agentTypes, setAgentTypes] = useState<AgentDefinition[]>([]);
  const [agentTypeToAdd, setAgentTypeToAdd] = useState("test_generator");
  const [readinessGroupIds, setReadinessGroupIds] = useState<string[]>([]);
  const [readinessFocusId, setReadinessFocusId] = useState<string | null>(null);
  const [selectedNode, setSelectedNode] = useState<Node<FlowNodeData> | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [activeScreen, setActiveScreen] = useState("Map");
  const [showAutoLayoutConfig, setShowAutoLayoutConfig] = useState(false);
  const [pendingAgentRun, setPendingAgentRun] = useState<PendingAgentRun | null>(null);
  const [pendingFindingAgentRun, setPendingFindingAgentRun] = useState<PendingFindingAgentRun | null>(null);
  const [findingAgentText, setFindingAgentText] = useState("");
  const [temporaryAgentContentById, setTemporaryAgentContentById] = useState<Record<string, string>>({});
  const [reportAttachmentNodeId, setReportAttachmentNodeId] = useState<string | null>(null);
  const [reportAttachmentDraft, setReportAttachmentDraft] = useState("");
  const [phaseFilter, setPhaseFilter] = useState<PhaseFilter>("planning");
  const [showApprovePlanning, setShowApprovePlanning] = useState(false);
  const [mapExpanded, setMapExpanded] = useState(false);
  const visibleAgentTypes = useMemo(() => agentTypes.filter((agentType) => PLANNING_AGENT_TYPES.has(agentType.type)), [agentTypes]);
  const visibleMap = useMemo(() => planningOnlyMap(map), [map]);

  const readinessArtifacts = useMemo(() => buildArtifactPresentations(visibleMap, planning), [visibleMap, planning]);
  const readinessArtifactLabels = useMemo(() => Object.fromEntries(Object.entries(readinessArtifacts).map(([id, item]) => [id, item.label])), [readinessArtifacts]);

  function openReadinessArtifacts(nodeIds: string[]) {
    const valid = [...new Set(nodeIds)].filter((id) => visibleMap?.nodes.some((node) => node.id === id));
    if (valid.length === 1) { openReadinessArtifact(valid[0]); return; }
    if (!valid.length) return;
    setShowAutoLayoutConfig(false);
    setPhaseFilter("planning");
    setSelectedNode(null);
    setReadinessFocusId(null);
    setReadinessGroupIds(valid);
    setActiveScreen("Map");
  }

  function openReadinessArtifact(nodeId: string) {
    const node = visibleMap?.nodes.find((item) => item.id === nodeId);
    if (!node) {
      setError("This card is no longer in the audit plan. Refresh readiness to review the current plan.");
      return;
    }
    setShowAutoLayoutConfig(false);
    setPhaseFilter("planning");
    setReadinessGroupIds([]);
    setReadinessFocusId(nodeId);
    setSelectedNode(node);
    setActiveScreen("Map");
  }

  useEffect(() => { if (activeScreen !== "Map") setReadinessGroupIds([]); }, [activeScreen]);

  const refresh = useCallback(async () => {
    const [projectData, planningData, fieldworkData, findingsData, reportData, mapData, agentTypeData] = await Promise.all([
      projectsApi.get(projectId),
      planningApi.get(projectId),
      fieldworkApi.get(projectId),
      findingsApi.get(projectId),
      reportsApi.get(projectId),
      projectsApi.map(projectId),
      agentsApi.types()
    ]);
    setProject(projectData);
    setPlanning(planningData);
    setFieldwork(fieldworkData);
    setFindings(findingsData);
    setReport(reportData);
    setMap({ nodes: Array.isArray(mapData?.nodes) ? mapData.nodes : [], edges: Array.isArray(mapData?.edges) ? mapData.edges : [] });
    setAgentTypes(Array.isArray(agentTypeData) ? agentTypeData : []);
  }, [projectId]);

  useEffect(() => {
    refresh().catch((err) => setError(err instanceof Error ? err.message : "Unable to load audit."));
  }, [refresh]);

  useEffect(() => {
    if (!VISIBLE_WORKSPACE_TABS.includes(activeScreen as WorkspaceScreen)) {
      setActiveScreen("Map");
    }
  }, [activeScreen]);

  useEffect(() => {
    if (!visibleAgentTypes.length) return;
    if (!PLANNING_AGENT_TYPES.has(agentTypeToAdd)) {
      setAgentTypeToAdd(visibleAgentTypes[0].type);
    }
  }, [agentTypeToAdd, visibleAgentTypes]);

  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Action failed.");
    } finally {
      setBusy(false);
    }
  }

  async function saveMapState(state: MapStateUpdate) {
    await projectsApi.updateMap(projectId, state);
  }

  function agentPosition(type: string): { x: number; y: number } {
    const targetPhase = agentPhase(type);
    const targetSection = type === "finding_draft_agent" ? visibleMap?.nodes.find((node) => node.id === "fieldwork-section-issues") : null;
    if (targetSection) {
      const existingSectionAgents = map?.nodes.filter(
        (node) =>
          node.type === "agentNode" &&
          node.position.x >= targetSection.position.x &&
          node.position.x < targetSection.position.x + Number(targetSection.data.width || targetSection.width || 420)
      ).length || 0;
      return { x: targetSection.position.x + 40, y: targetSection.position.y - 210 - existingSectionAgents * 190 };
    }
    const phaseNode = visibleMap?.nodes.find((node) => node.id === `phase-${targetPhase}`);
    const xOffset = type === "objective_generator" ? 80 : targetPhase === "reporting" ? 120 : targetPhase === "fieldwork" ? 120 : 360;
    const x = (phaseNode?.position.x || 0) + xOffset;
    const baseY = (phaseNode?.position.y || 0) - 220;
    const existingAgentsInPhase = visibleMap?.nodes.filter((node) => {
      if (node.type !== "agentNode") return false;
      if (targetPhase === "planning") return true;
      if (targetPhase === "fieldwork") {
        const fieldworkX = visibleMap.nodes.find((item) => item.id === "phase-fieldwork")?.position.x || 1500;
        const reportingX = visibleMap.nodes.find((item) => item.id === "phase-reporting")?.position.x || 2550;
        return node.position.x >= fieldworkX && node.position.x < reportingX;
      }
      return node.position.x >= (visibleMap.nodes.find((item) => item.id === "phase-reporting")?.position.x || 2550);
    }).length || 0;
    return { x, y: baseY - existingAgentsInPhase * 190 };
  }

  async function addAgent() {
    if (!PLANNING_AGENT_TYPES.has(agentTypeToAdd)) {
      setError("This agent is not available in the planning workspace.");
      return;
    }
    const targetPhase = agentPhase(agentTypeToAdd);
    await run(() => agentsApi.create(projectId, agentTypeToAdd, agentPosition(agentTypeToAdd)));
    if (phaseFilter !== "all" && phaseFilter !== targetPhase && !(phaseFilter === "execution" && (targetPhase === "fieldwork" || targetPhase === "reporting"))) {
      setPhaseFilter(targetPhase);
    }
  }

  async function runAgent(agentId: string, localInputNodeIds?: string[]) {
    if (runtime && !runtime.agentExecutionEnabled) {
      setError(runtime.deploymentMode === "hosted" ? "AI agent execution is disabled in this hosted showcase." : "No AI provider is configured for agent execution.");
      return;
    }
    const inputNodeIds = localInputNodeIds || map?.edges.filter((edge) => edge.target === agentId).map((edge) => edge.source) || [];
    const agentNode = map?.nodes.find((node) => node.id === agentId);
    const temporaryContent = temporaryAgentContentById[agentId] || "";
    if (agentNode?.data.agentType && !PLANNING_AGENT_TYPES.has(String(agentNode.data.agentType))) {
      setError("This agent is not available in the planning workspace.");
      return;
    }
    if (agentNode?.data.agentType === "report_draft_agent") {
      await prepareAgentRun(agentId, [], "", temporaryContent);
      return;
    }
    if (inputNodeIds.length === 0) {
      setError("This agent has no inputs yet. Connect it to related cards first.");
      return;
    }
    if (agentNode?.data.agentType === "finding_draft_agent") {
      setFindingAgentText("");
      const fieldworkInputNodeIds = inputNodeIds.filter((nodeId) => map?.nodes.find((node) => node.id === nodeId)?.type === "fieldworkItemNode");
      const findingInputNodeIds = fieldworkInputNodeIds.length ? fieldworkInputNodeIds : inputNodeIds;
      setPendingFindingAgentRun({ agentId, inputNodeIds: findingInputNodeIds, selectedInputNodeId: findingInputNodeIds[0] || "" });
      return;
    }
    await prepareAgentRun(agentId, inputNodeIds, "", temporaryContent);
  }

  async function prepareAgentRun(agentId: string, inputNodeIds: string[], roughFindingText = "", temporaryContent = "") {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const check = await agentsApi.checkOutputs(projectId, agentId, { input_node_ids: inputNodeIds });
      if (check.conflicts.length) {
        setPendingFindingAgentRun(null);
        setPendingAgentRun({ agentId, inputNodeIds, conflicts: check.conflicts, roughFindingText, temporaryContent });
        return;
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to check existing outputs.");
      return;
    } finally {
      setBusy(false);
    }
    await executeAgentRun(agentId, inputNodeIds, "append", roughFindingText, temporaryContent);
  }

  async function executeAgentRun(agentId: string, inputNodeIds: string[], runMode: AgentRunMode, roughFindingText = "", temporaryContent = "") {
    setPendingAgentRun(null);
    setPendingFindingAgentRun(null);
    await run(() =>
      agentsApi.run(projectId, agentId, {
        input_node_ids: inputNodeIds,
        run_mode: runMode,
        rough_finding_text: roughFindingText,
        temporary_content: temporaryContent
      })
    );
  }

  async function submitFindingAgentRun() {
    if (!pendingFindingAgentRun) return;
    if (!findingAgentText.trim()) {
      setError("Add a rough issue description before running the Finding Draft Agent.");
      return;
    }
    if (!pendingFindingAgentRun.selectedInputNodeId) {
      setError("Choose the fieldwork test card this finding relates to.");
      return;
    }
    await prepareAgentRun(
      pendingFindingAgentRun.agentId,
      [pendingFindingAgentRun.selectedInputNodeId],
      findingAgentText,
      temporaryAgentContentById[pendingFindingAgentRun.agentId] || ""
    );
  }

  async function saveNode(nodeId: string, nodeType: string, fields: Record<string, unknown>) {
    await run(() => projectsApi.updateNode(projectId, nodeId, nodeType, fields));
  }

  async function saveAgent(agentId: string, fields: { title?: string; prompt?: string; config?: Record<string, unknown> }) {
    await run(() => agentsApi.update(projectId, agentId, fields));
  }

  function openReportAttachment(nodeId: string) {
    const reportNode = map?.nodes.find((node) => node.id === nodeId);
    const isExecutiveSummary = nodeId === "executive-summary";
    setReportAttachmentNodeId(nodeId);
    setReportAttachmentDraft(
      isExecutiveSummary
        ? reportNode?.data.executive_summary || report?.executive_summary || ""
        : reportNode?.data.draft_markdown || report?.draft_markdown || reportNode?.data.executive_summary || report?.executive_summary || ""
    );
  }

  async function saveReportAttachment() {
    if (!reportAttachmentNodeId) return;
    const fields =
      reportAttachmentNodeId === "executive-summary"
        ? { executive_summary: reportAttachmentDraft }
        : { draft_markdown: reportAttachmentDraft };
    await saveNode(reportAttachmentNodeId, "reportNode", fields);
    setReportAttachmentNodeId(null);
  }

  async function deleteNode(nodeId: string) {
    await run(async () => {
      const node = map?.nodes.find((item) => item.id === nodeId);
      if (node?.type === "agentNode") {
        await agentsApi.delete(projectId, nodeId);
        setSelectedNode(null);
        return;
      }
      const nextMap = await projectsApi.deleteNode(projectId, nodeId);
      setMap(nextMap);
      setSelectedNode(null);
    });
  }

  async function deleteOutputs(nodeId: string) {
    await run(async () => {
      const nextMap = await projectsApi.deleteOutputs(projectId, nodeId);
      setMap(nextMap);
      setNotice("Deleted outputs for the selected card.");
    });
  }

  async function deleteDimension(phase: "planning" | "fieldwork" | "reporting", dimension: string) {
    await run(async () => {
      const nextMap = await projectsApi.bulkDelete(projectId, { phase, dimension });
      setMap(nextMap);
      setNotice("Deleted cards in the selected dimension.");
    });
  }

  function previewNode(nodeId: string, fields: Record<string, string>) {
    setMap((current) => {
      if (!current) return current;
      return {
        ...current,
        nodes: current.nodes.map((node) => {
          if (node.id !== nodeId) return node;
          const nextData = {
            ...node.data,
            title: fields.title ?? node.data.title,
            description: fields.description ?? fields.issue ?? fields.executive_summary ?? fields.question_text ?? node.data.description,
            severity: fields.severity ?? node.data.severity,
            testType: fields.test_type ?? node.data.testType,
            itemStatus: fields.status ?? node.data.itemStatus,
            rationale: fields.rationale ?? node.data.rationale,
            scope_notes: fields.scope_notes ?? node.data.scope_notes,
            why_it_matters: fields.why_it_matters ?? node.data.why_it_matters,
            potential_impact: fields.potential_impact ?? node.data.potential_impact,
            test_objective: fields.test_objective ?? node.data.test_objective,
            expected_evidence: fields.expected_evidence ?? node.data.expected_evidence,
            sample_considerations: fields.sample_considerations ?? node.data.sample_considerations,
            issue: fields.issue ?? node.data.issue,
            criteria: fields.criteria ?? node.data.criteria,
            root_cause: fields.root_cause ?? node.data.root_cause,
            impact: fields.impact ?? node.data.impact,
            recommendation: fields.recommendation ?? node.data.recommendation
          };
          if (node.type === "agentNode") {
            nextData.title = fields.title ?? node.data.title;
            nextData.description = fields.prompt ?? node.data.description;
          }
          const required = calculateRequiredNodeSize(nextData, node.width || node.data.width || 560);
          return {
            ...node,
            width: Math.max(node.width || node.data.width || 560, required.width),
            height: Math.max(node.height || node.data.height || 140, required.height),
            data: {
              ...nextData,
              width: Math.max(node.width || node.data.width || 560, required.width),
              height: Math.max(node.height || node.data.height || 140, required.height)
            }
          };
        })
      };
    });
  }

  async function connectRelated(agentId: string) {
    if (!map) return;
    const agentNode = map.nodes.find((node) => node.id === agentId);
    const definition = agentTypes.find((agentType) => agentType.type === agentNode?.data.agentType);
    if (!agentNode || !definition) return;

    let candidates = map.nodes.filter((node) => definition.allowed_input_node_types.includes(node.type));
    if (agentNode.data.agentType === "finding_draft_agent") {
      candidates = candidates.filter((node) => node.type === "fieldworkItemNode");
    }
    if (agentNode.data.agentType === "report_draft_agent") {
      candidates = candidates.filter((node) => node.type === "findingNode");
    }

    const existingIds = new Set(map.edges.map((edge) => edge.id));
    const newEdges = candidates
      .map((node) => ({
        id: `${node.id}->${agentId}`,
        source: node.id,
        target: agentId,
        type: "smoothstep",
        animated: true,
        data: {}
      }))
      .filter((edge) => !existingIds.has(edge.id));

    if (!newEdges.length) {
      setNotice(
        candidates.length
          ? "All related cards are already connected."
          : agentNode.data.agentType === "finding_draft_agent"
            ? "No fieldwork test cards found for this agent."
            : "No related cards found for this agent."
      );
      return;
    }

    const nextEdges = [...map.edges, ...newEdges];
    setMap({ ...map, edges: nextEdges });
    await projectsApi.updateMap(projectId, { edges: nextEdges });
    setNotice(`Connected to ${newEdges.length} related card${newEdges.length === 1 ? "" : "s"}.`);
    await refresh();
  }

  async function disconnectRelated(agentId: string) {
    if (!map) return;
    const agentNode = map.nodes.find((node) => node.id === agentId);
    const definition = agentTypes.find((agentType) => agentType.type === agentNode?.data.agentType);
    if (!agentNode || !definition) return;
    const allowedInputs = new Set(definition.allowed_input_node_types);
    const inputNodeTypes = new Map(map.nodes.map((node) => [node.id, node.type]));
    const nextEdges = map.edges.filter((edge) => !(edge.target === agentId && allowedInputs.has(inputNodeTypes.get(edge.source) || "")));
    const removedCount = map.edges.length - nextEdges.length;
    if (!removedCount) {
      setNotice("No related card connections found for this agent.");
      return;
    }
    setMap({ ...map, edges: nextEdges });
    await projectsApi.updateMap(projectId, { edges: nextEdges });
    setNotice(`Disconnected ${removedCount} related card connection${removedCount === 1 ? "" : "s"}.`);
    await refresh();
  }

  async function applyAutoLayout(config: AutoLayoutConfig) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const nextMap = await projectsApi.autoLayout(projectId, config);
      setMap(nextMap);
      setShowAutoLayoutConfig(false);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Auto layout failed.");
    } finally {
      setBusy(false);
    }
  }

  async function completePlanning() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await planningApi.approve(projectId);
      setNotice("Planning complete.");
      setShowApprovePlanning(false);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to complete planning.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={`workspace-shell${mapExpanded ? " workspace-shell-expanded" : ""}`}>
    {!mapExpanded ? <WorkspaceSidebar active={activeScreen} onNavigate={(screen) => { setError(""); setNotice(""); setActiveScreen(screen); }} /> : null}
    <main className="workspace">
      {!mapExpanded ? (
        <>
          <header className="workspace-header">
            <div>
              <h1>{project?.title || "Audit"}</h1>
            </div>
            <div className="header-actions">
              <span className="header-contact">Questions or feedback <LinkedInLogoLink /></span>
              <Button variant="ghost" onClick={onReset}>New audit</Button>
              {busy ? <LoadingState label="Action running" /> : null}
            </div>
          </header>

          {PLANNING_SCREENS.includes(activeScreen as WorkspaceScreen) ? (
            <nav className="workspace-tabs">
              {PRIMARY_WORKSPACE_TABS.map((tab) => (
                <button key={tab} className={activeScreen === tab ? "active" : ""} onClick={() => setActiveScreen(tab)}>
                  {tab}
                </button>
              ))}
            </nav>
          ) : null}
        </>
      ) : null}

      {error ? <div className="error-banner">{error}</div> : null}
      {notice ? <div className="message-text">{notice}</div> : null}
      {runtime?.deploymentMode === "hosted" && !runtime.agentExecutionEnabled ? (
        <div className="message-text">AI agent execution is disabled in this hosted showcase.</div>
      ) : null}
      {runtime?.deploymentMode === "hosted" && !runtime.isAdmin && project?.locked ? (
        <div className="message-text">This demo audit is locked. You can explore it, but only an admin can save changes.</div>
      ) : null}

      {activeScreen === "Map" ? (
        <>
        <div className="map-command-bar">
          <div className="map-command-row map-command-row-primary">
            <label>
              <span>Add Agent</span>
              <select value={agentTypeToAdd} onChange={(event) => setAgentTypeToAdd(event.target.value)}>
                {visibleAgentTypes.map((agentType) => (
                  <option key={agentType.type} value={agentType.type}>{agentType.title}</option>
                ))}
              </select>
            </label>
            <Button variant="secondary" onClick={addAgent} disabled={busy || !visibleAgentTypes.length}>Add Agent Card</Button>
            <Button variant="ghost" className="map-expand-toggle" onClick={() => setMapExpanded((current) => !current)}>
              {mapExpanded ? "Exit full screen" : "Fit to screen"}
            </Button>
          </div>
        </div>
        <section className="map-workspace">
          <AuditMapCanvas
            map={visibleMap}
            focusNodeId={readinessFocusId}
            focusNodeIds={readinessGroupIds}
            onClearReadinessEmphasis={() => setReadinessGroupIds([])}
            selectedNodeId={selectedNode?.id || null}
            agentTypes={visibleAgentTypes}
            onSelectNode={(node) => { setSelectedNode(node); if (node?.id !== readinessFocusId) setReadinessFocusId(null); }}
            onSaveMap={saveMapState}
            onRunAgent={runAgent}
            onAutoLayout={async () => {
              setSelectedNode(null);
              setShowAutoLayoutConfig(true);
            }}
            onError={setError}
            phaseFilter={phaseFilter}
            agentExecutionEnabled={runtime?.agentExecutionEnabled ?? true}
            agentExecutionMessage={runtime?.deploymentMode === "hosted" ? "AI agent execution is disabled in this hosted showcase." : "No AI provider is configured."}
            actionBusy={busy}
            hierarchyFilters={{
              nodeIds: []
            }}
          />
          {showAutoLayoutConfig ? (
            <div className="map-overlay-panel map-layout-overlay">
              <AutoLayoutPanel onApply={applyAutoLayout} onCancel={() => setShowAutoLayoutConfig(false)} />
            </div>
          ) : null}
          {selectedNode && !showAutoLayoutConfig ? (
            <div className="map-overlay-panel inspector-overlay">
              <DetailPanel
                node={selectedNode}
                onClose={() => { setSelectedNode(null); setReadinessFocusId(null); }}
                agentTypes={visibleAgentTypes}
                onSaveNode={saveNode}
                onSaveAgent={saveAgent}
                onConnectRelated={connectRelated}
                onDisconnectRelated={disconnectRelated}
                onPreviewNode={previewNode}
                onDeleteNode={deleteNode}
                onDeleteOutputs={deleteOutputs}
                onDeleteDimension={deleteDimension}
                onOpenReport={openReportAttachment}
                temporaryRunContent={selectedNode.type === "agentNode" ? temporaryAgentContentById[selectedNode.id] || "" : ""}
                onTemporaryRunContentChange={(agentId, value) =>
                  setTemporaryAgentContentById((current) => ({ ...current, [agentId]: value }))
                }
              />
            </div>
          ) : null}
        </section>
        </>
      ) : null}

      {activeScreen === "Readiness" && planning ? (
        <PlanningReadinessScreen projectId={projectId} planning={planning}
          artifactLabels={readinessArtifactLabels} artifacts={readinessArtifacts} onOpenArtifacts={openReadinessArtifacts} onOpenArtifact={openReadinessArtifact}
          agentExecutionEnabled={runtime?.agentExecutionEnabled ?? true}
          agentExecutionMessage={runtime?.deploymentMode === "hosted" ? "AI agent execution is disabled in this hosted showcase." : "No AI provider is configured."} />
      ) : null}

      {activeScreen === "Audit Plan" && planning ? (
        <PlanningScreen
          projectId={projectId}
          planning={planning}
          artifactLabels={readinessArtifactLabels} artifacts={readinessArtifacts} onOpenArtifacts={openReadinessArtifacts}
          onOpenArtifact={openReadinessArtifact}
          onChange={(next) => run(() => planningApi.update(projectId, next))}
          onApprove={() => {
            setShowApprovePlanning(true);
          }}
          onReopen={() => run(() => planningApi.reopen(projectId))}
          agentExecutionEnabled={runtime?.agentExecutionEnabled ?? true}
          agentExecutionMessage={runtime?.deploymentMode === "hosted" ? "AI agent execution is disabled in this hosted showcase." : "No AI provider is configured."}
        />
      ) : null}
      {activeScreen === "Data Quality" ? <DataQualityScreen key={projectId} projectId={projectId} runtime={runtime} locked={Boolean(project?.locked)} /> : null}
      {activeScreen === "Data Analytics" ? <DataAnalyticsScreen key={projectId} projectId={projectId} runtime={runtime} locked={Boolean(project?.locked)} /> : null}
      {activeScreen === "Settings" && project ? (
        <SettingsScreen
          projectId={projectId}
          projectTitle={project.title}
          onDeleted={onReset}
          onRuntimeChanged={onRuntimeChanged}
          runtime={runtime}
          onViewAgentRunLogs={() => setActiveScreen("Agent Logs")}
        />
      ) : null}
      {activeScreen === "Agent Logs" && project ? <AgentRunLogsScreen projectId={projectId} projectTitle={project.title} /> : null}

      {pendingAgentRun ? (
        <Modal title="Existing outputs found" onClose={() => setPendingAgentRun(null)}>
          <div className="modal-body">
            <p>
              Some connected cards already have outputs from this type of agent. Choose whether to keep them, replace them, or cancel this run.
            </p>
            <div className="conflict-list">
              {pendingAgentRun.conflicts.map((conflict) => (
                <div key={conflict.input_node_id} className="conflict-item">
                  <strong>{conflict.input_title}</strong>
                  <span>{conflict.outputs.length} existing output{conflict.outputs.length === 1 ? "" : "s"}</span>
                  <ul>
                    {conflict.outputs.slice(0, 6).map((output) => (
                      <li key={output.id}>{output.title}</li>
                    ))}
                  </ul>
                  {conflict.outputs.length > 6 ? <small>+{conflict.outputs.length - 6} more</small> : null}
                </div>
              ))}
            </div>
            <div className="button-row modal-actions">
              <Button variant="ghost" onClick={() => setPendingAgentRun(null)}>Cancel</Button>
              <Button
                variant="danger"
                onClick={() =>
                  executeAgentRun(
                    pendingAgentRun.agentId,
                    pendingAgentRun.inputNodeIds,
                    "replace",
                    pendingAgentRun.roughFindingText || "",
                    pendingAgentRun.temporaryContent || ""
                  )
                }
                disabled={busy}
              >
                Delete outputs and create new
              </Button>
              <Button
                variant="secondary"
                onClick={() =>
                  executeAgentRun(
                    pendingAgentRun.agentId,
                    pendingAgentRun.inputNodeIds,
                    "append",
                    pendingAgentRun.roughFindingText || "",
                    pendingAgentRun.temporaryContent || ""
                  )
                }
                disabled={busy}
              >
                Keep old and add new
              </Button>
            </div>
          </div>
        </Modal>
      ) : null}
      {pendingFindingAgentRun ? (
        <Modal title="Draft issue from fieldwork" onClose={() => setPendingFindingAgentRun(null)}>
          <div className="modal-body">
            <p>Choose the fieldwork test card this issue relates to, then describe the rough issue or exception. The Finding Draft Agent will create one linked issue and recommendation.</p>
            {pendingFindingAgentRun.inputNodeIds.length > 1 ? (
              <Select
                label="Fieldwork test card"
                value={pendingFindingAgentRun.selectedInputNodeId}
                onChange={(event) =>
                  setPendingFindingAgentRun((current) => (current ? { ...current, selectedInputNodeId: event.target.value } : current))
                }
              >
                {pendingFindingAgentRun.inputNodeIds.map((nodeId) => {
                  const inputNode = map?.nodes.find((node) => node.id === nodeId);
                  return <option key={nodeId} value={nodeId}>{inputNode?.data.title || nodeId}</option>;
                })}
              </Select>
            ) : null}
            <TextArea
              label="Rough issue description"
              rows={5}
              value={findingAgentText}
              onChange={(event) => setFindingAgentText(event.target.value)}
              placeholder="Example: Approval evidence was missing for two sampled items, and the process owner could not explain the exception review."
            />
            <div className="button-row modal-actions">
              <Button variant="ghost" onClick={() => setPendingFindingAgentRun(null)}>Cancel</Button>
              <Button onClick={submitFindingAgentRun} disabled={busy || !findingAgentText.trim()}>Run Agent</Button>
            </div>
          </div>
        </Modal>
      ) : null}
      {reportAttachmentNodeId ? (
        <Modal
          title={reportAttachmentNodeId === "executive-summary" ? "Executive Summary" : "Draft Report"}
          onClose={() => setReportAttachmentNodeId(null)}
          className="report-attachment-shell"
        >
          <div className="modal-body report-attachment-modal">
            <div className="markdown-preview report-modal-preview">
              {renderMarkdownPreview(
                reportAttachmentDraft ||
                  (reportAttachmentNodeId === "executive-summary"
                    ? "Generate the executive summary, then edit it here."
                    : "Generate the draft report, then edit the markdown here.")
              )}
            </div>
            <TextArea
              label={reportAttachmentNodeId === "executive-summary" ? "Edit executive summary" : "Edit markdown report"}
              rows={16}
              value={reportAttachmentDraft}
              onChange={(event) => setReportAttachmentDraft(event.target.value)}
            />
            <div className="button-row modal-actions">
              <Button variant="ghost" onClick={() => setReportAttachmentNodeId(null)}>Cancel</Button>
              <Button onClick={saveReportAttachment} disabled={busy}>
                {reportAttachmentNodeId === "executive-summary" ? "Save Executive Summary" : "Save Report"}
              </Button>
            </div>
          </div>
        </Modal>
      ) : null}
      {showApprovePlanning ? (
        <Modal title="Complete planning?" onClose={() => setShowApprovePlanning(false)}>
          <div className="modal-body">
            <p>This marks the current audit plan as reviewed and complete. Your planning cards remain editable if you reopen planning later.</p>
            <div className="button-row modal-actions">
              <Button variant="ghost" onClick={() => setShowApprovePlanning(false)}>Cancel</Button>
              <Button onClick={completePlanning} disabled={busy}>Complete Planning</Button>
            </div>
          </div>
        </Modal>
      ) : null}
      <BrandingFooter />
    </main>
    </div>
  );
}
