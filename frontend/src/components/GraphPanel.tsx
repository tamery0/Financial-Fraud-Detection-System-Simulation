import { useEffect, useMemo, useRef, useState } from "react";
import Graph from "graphology";
import Sigma from "sigma";
import type { GraphNode, GraphPayload } from "../types";

interface GraphPanelProps {
  payload: GraphPayload | null;
  selectedNodeId: string | null;
  onSelectNode: (node: GraphNode | null) => void;
}

function hashSeed(value: string) {
  let hash = 2166136261;
  for (let i = 0; i < value.length; i += 1) {
    hash ^= value.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  return hash >>> 0;
}

function seededRandom(seed: number) {
  let value = seed || 1;
  return () => {
    value |= 0;
    value = (value + 0x6d2b79f5) | 0;
    let t = Math.imul(value ^ (value >>> 15), 1 | value);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function placeWithSpacing(
  positions: Map<string, { x: number; y: number }>,
  id: string,
  seed: string,
  area: number,
  minDistance: number,
) {
  const random = seededRandom(hashSeed(seed));
  let x = (random() - 0.5) * area;
  let y = (random() - 0.5) * area;

  for (let attempt = 0; attempt < 24; attempt += 1) {
    let tooClose = false;
    positions.forEach((position) => {
      const dx = position.x - x;
      const dy = position.y - y;
      if (Math.sqrt(dx * dx + dy * dy) < minDistance) tooClose = true;
    });
    if (!tooClose) break;
    x = (random() - 0.5) * area;
    y = (random() - 0.5) * area;
  }

  positions.set(id, { x, y });
}

function sccAwarePositions(nodes: GraphNode[]) {
  const positions = new Map<string, { x: number; y: number }>();
  const area = Math.max(14, Math.sqrt(Math.max(1, nodes.length)) * 3.1);
  const groups = new Map<string, GraphNode[]>();

  nodes.forEach((node) => {
    const group = groups.get(node.cluster_id) ?? [];
    group.push(node);
    groups.set(node.cluster_id, group);
  });

  const visibleGroups = Array.from(groups.values())
    .filter((group) => group.length > 1 || group.some((node) => node.cluster_size > 1))
    .sort((a, b) => a[0].cluster_id.localeCompare(b[0].cluster_id));

  visibleGroups.forEach((group, groupIndex) => {
    const clusterId = group[0].cluster_id;
    const centerRandom = seededRandom(hashSeed(`center:${clusterId}:${groupIndex}`));
    const center = {
      x: (centerRandom() - 0.5) * area * 0.76,
      y: (centerRandom() - 0.5) * area * 0.76,
    };
    const radiusBase = Math.sqrt(group.length) * (group.some((node) => node.is_suspicious) ? 0.34 : 0.44);
    const radius = Math.max(0.75, Math.min(2.6, radiusBase));

    [...group]
      .sort((a, b) => a.id.localeCompare(b.id))
      .forEach((node, nodeIndex) => {
        const random = seededRandom(hashSeed(`node:${node.id}:${clusterId}:${nodeIndex}`));
        const angle = random() * Math.PI * 2;
        const distance = Math.sqrt(random()) * radius;
        positions.set(node.id, {
          x: center.x + Math.cos(angle) * distance,
          y: center.y + Math.sin(angle) * distance,
        });
      });
  });

  [...nodes]
    .filter((node) => !positions.has(node.id))
    .sort((a, b) => a.id.localeCompare(b.id))
    .forEach((node, index) => {
      placeWithSpacing(
        positions,
        node.id,
        `free:${node.id}:${node.cluster_id}:${index}`,
        area,
        0.55,
      );
    });

  return positions;
}

function clusterHullPositions(nodes: GraphNode[]) {
  const positions = sccAwarePositions(nodes);

  nodes.forEach((node) => {
    const position = positions.get(node.id);
    if (!position) {
      positions.set(node.id, { x: 0, y: 0 });
    }
  });

  return positions;
}

export function GraphPanel({ payload, selectedNodeId, onSelectNode }: GraphPanelProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const sigmaRef = useRef<Sigma | null>(null);
  const graphRef = useRef<Graph | null>(null);
  const pointerRef = useRef({ x: 16, y: 16 });
  const [tooltip, setTooltip] = useState<{ node: GraphNode; x: number; y: number } | null>(null);

  const nodeLookup = useMemo(() => {
    const lookup = new Map<string, GraphNode>();
    payload?.nodes.forEach((node) => lookup.set(node.id, node));
    return lookup;
  }, [payload]);

  useEffect(() => {
    if (!containerRef.current || !payload) return;

    sigmaRef.current?.kill();

    const graph = new Graph({ type: "directed" });
    const positions = clusterHullPositions(payload.nodes);

    payload.nodes.forEach((node) => {
      const position = positions.get(node.id) ?? { x: 0, y: 0 };
      graph.addNode(node.id, {
        x: position.x,
        y: position.y,
        size: Math.min(7.5, Math.max(2.2, node.size)),
        label: node.show_label ? node.label : "",
        color: node.color,
        forceLabel: node.id === selectedNodeId,
        highlighted: node.id === selectedNodeId,
      });
    });

    payload.edges.forEach((edge) => {
      if (!graph.hasNode(edge.source) || !graph.hasNode(edge.target)) return;
      graph.addDirectedEdgeWithKey(edge.id, edge.source, edge.target, {
        size: edge.size,
        color: edge.color,
        label: `${edge.tx_count} tx`,
        type: "arrow",
      });
    });

    const renderer = new Sigma(graph, containerRef.current, {
      defaultEdgeType: "arrow",
      defaultDrawNodeHover: () => undefined,
      enableEdgeEvents: true,
      labelColor: { color: "#d7f2e7" },
      labelDensity: 0.035,
      labelRenderedSizeThreshold: 11,
      renderEdgeLabels: false,
      zIndex: true,
    });

    renderer.on("clickNode", ({ node }) => {
      onSelectNode(nodeLookup.get(String(node)) ?? null);
    });
    renderer.on("enterNode", ({ node }) => {
      const hovered = nodeLookup.get(String(node));
      if (!hovered) return;
      setTooltip({ node: hovered, x: pointerRef.current.x, y: pointerRef.current.y });
    });
    renderer.on("leaveNode", () => setTooltip(null));
    renderer.on("clickStage", () => {
      setTooltip(null);
      onSelectNode(null);
    });

    sigmaRef.current = renderer;
    graphRef.current = graph;

    return () => {
      renderer.kill();
      setTooltip(null);
      sigmaRef.current = null;
      graphRef.current = null;
    };
  }, [nodeLookup, onSelectNode, payload, selectedNodeId]);

  useEffect(() => {
    const graph = graphRef.current;
    const renderer = sigmaRef.current;
    if (!graph || !renderer) return;

    graph.forEachNode((node) => {
      const isSelected = node === selectedNodeId;
      graph.setNodeAttribute(node, "forceLabel", isSelected);
      graph.setNodeAttribute(node, "highlighted", isSelected);
    });
    renderer.refresh();
  }, [selectedNodeId]);

  if (!payload) {
    return (
      <div className="graph-empty">
        <span>Network</span>
      </div>
    );
  }

  return (
    <div
      className="graph-canvas-shell"
      onMouseLeave={() => setTooltip(null)}
      onMouseMove={(event) => {
        const rect = event.currentTarget.getBoundingClientRect();
        const maxX = Math.max(12, rect.width - 248);
        const maxY = Math.max(12, rect.height - 178);
        const x = Math.min(maxX, Math.max(12, event.clientX - rect.left + 16));
        const y = Math.min(maxY, Math.max(12, event.clientY - rect.top + 16));
        pointerRef.current = { x, y };
        setTooltip((current) => (current ? { ...current, x, y } : current));
      }}
    >
      <div ref={containerRef} className="graph-canvas" aria-label="Fraud graph canvas" />
      {tooltip && (
        <div className="node-tooltip" style={{ left: tooltip.x, top: tooltip.y }}>
          <div className="node-tooltip-title">
            <span style={{ background: tooltip.node.color }} />
            <strong>{tooltip.node.id}</strong>
          </div>
          <dl>
            <dt>Cluster</dt>
            <dd>{tooltip.node.cluster_id}</dd>
            <dt>Score</dt>
            <dd>{tooltip.node.fraud_score.toFixed(3)}</dd>
            <dt>Degree</dt>
            <dd>
              {tooltip.node.in_degree} in / {tooltip.node.out_degree} out
            </dd>
            <dt>Segment</dt>
            <dd>{tooltip.node.segment}</dd>
          </dl>
        </div>
      )}
    </div>
  );
}
