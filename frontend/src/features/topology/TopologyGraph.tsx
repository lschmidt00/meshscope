/** Interaktiver Mesh-Graph (React Flow) mit Legende und Verbindungsdetails. */
import "@xyflow/react/dist/style.css";

import {
  Background,
  Controls,
  type EdgeMouseHandler,
  Handle,
  type NodeProps,
  type NodeTypes,
  Position,
  ReactFlow,
} from "@xyflow/react";
import { useMemo, useState } from "react";

import type { Topology } from "../../api/types";
import { Button, StatusBadge } from "../../shared/components/ui";
import { nodeKindLabel } from "../../shared/lib/labels";
import { type Status, statusText } from "../../shared/lib/quality";
import {
  buildFlowElements,
  HANDLE,
  kindColorVar,
  linkLabel,
  type MeshEdgeData,
  type MeshNodeData,
} from "./flowElements";

const handleStyle = { opacity: 0 };
const extraHandleStyle = { opacity: 0, left: "75%" };

function MeshNode({ data }: NodeProps) {
  const { node, clientCount, uplinks } = data as MeshNodeData;
  const isClient = node.kind === "client";
  return (
    <div
      className={`rounded-lg border border-[var(--border)] bg-[var(--surface-1)] text-left shadow-sm ${
        isClient ? "w-36 px-2 py-1" : "w-64 px-3 py-2"
      }`}
      style={{ borderLeft: `4px solid ${kindColorVar[node.kind]}` }}
    >
      <Handle id={HANDLE.primary} type="target" position={Position.Top} style={handleStyle} />
      <Handle id={HANDLE.extra} type="target" position={Position.Top} style={extraHandleStyle} />
      <p className={`truncate font-medium ${isClient ? "text-xs" : "text-sm"}`}>
        {node.model ?? node.name ?? node.uid}
      </p>
      <p className="text-[11px] text-[var(--text-secondary)]">{nodeKindLabel[node.kind]}</p>
      {!isClient && (
        <p className="text-[11px] text-[var(--text-muted)]">
          {[node.ip_address, node.firmware_version && `FRITZ!OS ${node.firmware_version}`]
            .filter(Boolean)
            .join(" · ")}
        </p>
      )}
      {uplinks.length > 0 && (
        <ul className="mt-1.5 border-t border-[var(--border)] pt-1 text-[11px]" aria-label="Anbindung">
          {uplinks.map((uplink) => (
            <li key={uplink.uid} className="tabular flex items-center justify-between gap-2 whitespace-nowrap">
              <StatusBadge status={uplink.status} label={uplink.label} />
              <span className="text-[var(--text-secondary)]">
                {uplink.rate}
                {uplink.signal && ` · ${uplink.signal}`}
              </span>
            </li>
          ))}
        </ul>
      )}
      {clientCount > 0 && (
        <p className="mt-1 text-[11px] text-[var(--text-secondary)]">{clientCount} Gerät(e)</p>
      )}
      <Handle id={HANDLE.primary} type="source" position={Position.Bottom} style={handleStyle} />
      <Handle id={HANDLE.extra} type="source" position={Position.Bottom} style={extraHandleStyle} />
    </div>
  );
}

const nodeTypes: NodeTypes = { mesh: MeshNode };
const legendKinds = ["mesh_master", "mesh_repeater", "powerline"] as const;
const legendStatus: Status[] = ["good", "warning", "serious", "critical"];

export function TopologyGraph({ topology }: { topology: Topology }) {
  const [showClients, setShowClients] = useState(false);
  const [selected, setSelected] = useState<MeshEdgeData | null>(null);
  const { nodes, edges } = useMemo(
    () => buildFlowElements(topology, { showClients }),
    [topology, showClients],
  );
  const onEdgeClick: EdgeMouseHandler = (_event, edge) => setSelected((edge.data as MeshEdgeData) ?? null);

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3 text-xs">
        <div className="flex flex-wrap items-center gap-4" aria-label="Legende">
          {legendKinds.map((kind) => (
            <span key={kind} className="inline-flex items-center gap-1 text-[var(--text-secondary)]">
              <span aria-hidden className="h-3 w-1 rounded" style={{ background: kindColorVar[kind] }} />
              {nodeKindLabel[kind]}
            </span>
          ))}
          <span className="text-[var(--text-muted)]">|</span>
          {legendStatus.map((status) => (
            <StatusBadge key={status} status={status} label={`Verbindung ${statusText[status]}`} />
          ))}
          <span className="text-[var(--text-muted)]">
            gestrichelt = zusätzliches Band · Verbindung anklicken für Details
          </span>
        </div>
        <Button variant="ghost" onClick={() => setShowClients((v) => !v)} aria-pressed={showClients}>
          {showClients ? "Geräte ausblenden" : "Geräte anzeigen"}
        </Button>
      </div>
      <div
        className="rounded-lg border border-[var(--border)]"
        style={{ height: 480, width: "100%" }}
        data-testid="topology-canvas"
      >
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={nodeTypes}
          onEdgeClick={onEdgeClick}
          fitView
          fitViewOptions={{ padding: 0.2, maxZoom: 1 }}
          minZoom={0.3}
          maxZoom={1.5}
          nodesConnectable={false}
          colorMode="system"
        >
          <Background color="var(--grid)" gap={24} />
          <Controls showInteractive={false} />
        </ReactFlow>
      </div>
      {selected && (
        <div className="rounded-lg border border-[var(--border)] p-3 text-sm" aria-live="polite">
          <p className="font-medium">{linkLabel(selected.link)}</p>
          <p className="mt-1 text-[var(--text-secondary)]">
            Empfang ↓ {selected.link.rate_rx_mbps ?? "?"} / {selected.link.max_rate_rx_mbps ?? "?"} Mbit/s ·
            Senden ↑ {selected.link.rate_tx_mbps ?? "?"} / {selected.link.max_rate_tx_mbps ?? "?"} Mbit/s
            {selected.link.availability_pct !== null &&
              ` · Verfügbarkeit ${selected.link.availability_pct} %`}
          </p>
          <div className="mt-1 flex gap-3">
            <StatusBadge status={selected.status} label={`Qualität ${statusText[selected.status]}`} />
            {selected.link.placement_hint === "too_far" && (
              <StatusBadge status="serious" label="FRITZ!Box: zu weit entfernt" />
            )}
            {selected.link.placement_hint === "too_close" && (
              <StatusBadge status="warning" label="FRITZ!Box: sehr nah" />
            )}
            {!selected.primary && <span className="text-xs text-[var(--text-muted)]">zusätzliches Band</span>}
          </div>
        </div>
      )}
    </div>
  );
}
