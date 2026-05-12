import { useCallback, useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Database,
  Network,
  Play,
  RefreshCw,
  SlidersHorizontal,
} from "lucide-react";
import { createRun, getClusters, getGraph, runAnalysis } from "./api";
import { GraphPanel } from "./components/GraphPanel";
import type {
  AnalysisRunRequest,
  AnalysisRunSummary,
  ClusterSummary,
  DatasetSummary,
  GraphNode,
  GraphPayload,
  RunCreateRequest,
  RunCreateResponse,
} from "./types";

const defaultGeneration: RunCreateRequest = {
  users: 1000,
  transactions: 10000,
  rings: 3,
  ring_size: 6,
  fraud_intensity: 0.75,
  seed: 42,
  base_timestamp: "2026-01-01T00:00:00",
};

const defaultAnalysis: AnalysisRunRequest = {
  threshold: 0.55,
  alpha: 0.35,
  beta: 0.25,
  gamma: 0.25,
  delta: 0.15,
  min_cluster_size: 3,
};

const numberFormat = new Intl.NumberFormat("en-US");
const currencyFormat = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 0,
});

function MetricCard({
  label,
  value,
  tone = "neutral",
}: {
  label: string;
  value: string | number;
  tone?: "neutral" | "risk" | "good" | "warn";
}) {
  return (
    <div className={`metric-card ${tone}`}>
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

function NumberField({
  label,
  description,
  value,
  min,
  max,
  step = 1,
  onChange,
}: {
  label: string;
  description?: string;
  value: number;
  min?: number;
  max?: number;
  step?: number;
  onChange: (value: number) => void;
}) {
  return (
    <label className="field">
      <span>{label}</span>
      {description && <small>{description}</small>}
      <input
        type="number"
        value={value}
        min={min}
        max={max}
        step={step}
        onChange={(event) => onChange(Number(event.target.value))}
      />
    </label>
  );
}

function DatasetMetrics({ dataset }: { dataset: DatasetSummary | null }) {
  return (
    <div className="metric-grid">
      <MetricCard label="Users" value={dataset ? numberFormat.format(dataset.users) : "-"} />
      <MetricCard
        label="Transactions"
        value={dataset ? numberFormat.format(dataset.transactions) : "-"}
      />
      <MetricCard label="Fraud Rings" value={dataset ? dataset.rings : "-"} tone="warn" />
      <MetricCard
        label="Volume"
        value={dataset ? currencyFormat.format(dataset.total_amount) : "-"}
        tone="good"
      />
    </div>
  );
}

function AnalysisMetrics({ summary }: { summary: AnalysisRunSummary | null }) {
  return (
    <div className="metric-grid">
      <MetricCard
        label="Clusters"
        value={summary ? numberFormat.format(summary.total_clusters) : "-"}
      />
      <MetricCard
        label="Suspicious"
        value={summary ? numberFormat.format(summary.suspicious_clusters) : "-"}
        tone="risk"
      />
      <MetricCard
        label="Edges"
        value={summary ? numberFormat.format(summary.total_edges) : "-"}
      />
      <MetricCard
        label="Top Score"
        value={summary ? summary.top_score.toFixed(3) : "-"}
        tone="warn"
      />
    </div>
  );
}

function ClusterTable({
  clusters,
  selectedCluster,
  onSelect,
}: {
  clusters: ClusterSummary[];
  selectedCluster: string;
  onSelect: (clusterId: string) => void;
}) {
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Cluster</th>
            <th>Score</th>
            <th>Size</th>
            <th>Density</th>
            <th>Cycles</th>
            <th>Volume</th>
            <th>Status</th>
          </tr>
        </thead>
        <tbody>
          {clusters.map((cluster) => (
            <tr
              key={cluster.cluster_id}
              className={cluster.cluster_id === selectedCluster ? "selected" : ""}
              onClick={() => onSelect(cluster.cluster_id)}
            >
              <td>{cluster.cluster_id}</td>
              <td>{cluster.fraud_score.toFixed(3)}</td>
              <td>{cluster.size}</td>
              <td>{cluster.density.toFixed(3)}</td>
              <td>{cluster.cycle_3_count + cluster.cycle_4_count}</td>
              <td>{currencyFormat.format(cluster.internal_volume)}</td>
              <td>
                <span className={cluster.is_suspicious ? "status risk" : "status normal"}>
                  {cluster.is_suspicious ? "Suspicious" : "Normal"}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function DetailPanel({
  node,
  cluster,
}: {
  node: GraphNode | null;
  cluster: ClusterSummary | null;
}) {
  if (node) {
    return (
      <aside className="detail-panel">
        <h3>{node.id}</h3>
        <div className="detail-list">
          <span>Cluster</span>
          <strong>{node.cluster_id}</strong>
          <span>Segment</span>
          <strong>{node.segment}</strong>
          <span>Score</span>
          <strong>{node.fraud_score.toFixed(3)}</strong>
          <span>Degree</span>
          <strong>{node.in_degree} in / {node.out_degree} out</strong>
          <span>Tx Count</span>
          <strong>{node.in_tx_count} in / {node.out_tx_count} out</strong>
          <span>Amount In</span>
          <strong>{currencyFormat.format(node.total_amount_in)}</strong>
          <span>Amount Out</span>
          <strong>{currencyFormat.format(node.total_amount_out)}</strong>
        </div>
      </aside>
    );
  }

  if (cluster) {
    return (
      <aside className="detail-panel">
        <h3>{cluster.cluster_id}</h3>
        <div className="detail-list">
          <span>Fraud Score</span>
          <strong>{cluster.fraud_score.toFixed(3)}</strong>
          <span>Size</span>
          <strong>{cluster.size}</strong>
          <span>Density</span>
          <strong>{cluster.density.toFixed(3)}</strong>
          <span>Cycle Signal</span>
          <strong>{cluster.cycle_signal.toFixed(3)}</strong>
          <span>Openness</span>
          <strong>{cluster.external_openness.toFixed(3)}</strong>
          <span>Internal Volume</span>
          <strong>{currencyFormat.format(cluster.internal_volume)}</strong>
          <span>Ring Overlap</span>
          <strong>
            {cluster.ring_overlap.length
              ? cluster.ring_overlap.map((item) => `${item.ring_id}:${item.count}`).join(", ")
              : "-"}
          </strong>
        </div>
      </aside>
    );
  }

  return (
    <aside className="detail-panel">
      <h3>Selection</h3>
      <div className="detail-list">
        <span>Node</span>
        <strong>-</strong>
        <span>Cluster</span>
        <strong>-</strong>
      </div>
    </aside>
  );
}

export default function App() {
  const [activeStep, setActiveStep] = useState<1 | 2 | 3>(1);
  const [generation, setGeneration] = useState<RunCreateRequest>(defaultGeneration);
  const [analysis, setAnalysis] = useState<AnalysisRunRequest>(defaultAnalysis);
  const [run, setRun] = useState<RunCreateResponse | null>(null);
  const [analysisSummary, setAnalysisSummary] = useState<AnalysisRunSummary | null>(null);
  const [clusters, setClusters] = useState<ClusterSummary[]>([]);
  const [graph, setGraph] = useState<GraphPayload | null>(null);
  const [selectedCluster, setSelectedCluster] = useState("");
  const [selectedNode, setSelectedNode] = useState<GraphNode | null>(null);
  const [maxNodes, setMaxNodes] = useState(220);
  const [minScore, setMinScore] = useState(0);
  const [expandNeighbors, setExpandNeighbors] = useState(true);
  const [loading, setLoading] = useState<"generate" | "analysis" | "graph" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const selectedClusterDetails = useMemo(() => {
    if (selectedCluster) {
      return clusters.find((cluster) => cluster.cluster_id === selectedCluster) ?? null;
    }
    return graph?.clusters[0] ?? clusters[0] ?? null;
  }, [clusters, graph, selectedCluster]);

  async function loadGraph(clusterId = selectedCluster) {
    if (!run) return;
    setLoading("graph");
    setError(null);
    try {
      const payload = await getGraph(run.run_id, {
        max_nodes: maxNodes,
        min_score: minScore,
        expand_neighbors: expandNeighbors,
        cluster_id: clusterId || undefined,
      });
      setGraph(payload);
      setSelectedNode(null);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Graph request failed");
    } finally {
      setLoading(null);
    }
  }

  async function handleGenerate() {
    setLoading("generate");
    setError(null);
    try {
      const created = await createRun(generation);
      setRun(created);
      setAnalysisSummary(null);
      setClusters([]);
      setGraph(null);
      setSelectedCluster("");
      setSelectedNode(null);
      setActiveStep(2);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Generation failed");
    } finally {
      setLoading(null);
    }
  }

  async function handleAnalyze() {
    if (!run) return;
    setLoading("analysis");
    setError(null);
    try {
      const result = await runAnalysis(run.run_id, analysis);
      const clusterRows = await getClusters(run.run_id, { limit: 10 });
      const graphPayload = await getGraph(run.run_id, {
        max_nodes: maxNodes,
        min_score: minScore,
        expand_neighbors: expandNeighbors,
      });
      setAnalysisSummary(result.summary);
      setClusters(clusterRows);
      setGraph(graphPayload);
      setSelectedCluster("");
      setSelectedNode(null);
      setActiveStep(3);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Analysis failed");
    } finally {
      setLoading(null);
    }
  }

  const handleNodeSelect = useCallback((node: GraphNode | null) => {
    setSelectedNode(node);
  }, []);

  async function handleClusterSelect(clusterId: string) {
    setSelectedCluster(clusterId);
    await loadGraph(clusterId);
  }

  async function handleResetFocus() {
    setSelectedCluster("");
    setSelectedNode(null);
    await loadGraph("");
  }

  return (
    <div className="app-shell">
      <header className="app-header">
        <div>
          <span className="eyebrow">Interactive Risk Analytics</span>
          <h1>Financial Fraud Detection</h1>
        </div>
        <div className="run-chip">{run ? run.run_id : "No run"}</div>
      </header>

      <nav className="stepper" aria-label="Simulation steps">
        <button className={activeStep === 1 ? "active" : ""} onClick={() => setActiveStep(1)}>
          <Database size={18} /> Synthetic Data
        </button>
        <button className={activeStep === 2 ? "active" : ""} onClick={() => setActiveStep(2)}>
          <SlidersHorizontal size={18} /> Analysis
        </button>
        <button className={activeStep === 3 ? "active" : ""} onClick={() => setActiveStep(3)}>
          <Network size={18} /> Graph
        </button>
      </nav>

      {error && (
        <div className="error-bar">
          <AlertTriangle size={18} />
          <span>{error}</span>
        </div>
      )}

      <main>
        {activeStep === 1 && (
          <section className="workspace-panel">
            <div className="panel-heading">
              <div>
                <span className="eyebrow">Step 1</span>
                <h2>Synthetic Data</h2>
              </div>
              <button
                className="primary-button"
                onClick={handleGenerate}
                disabled={loading !== null}
                title="Generate data"
              >
                <Play size={17} /> {loading === "generate" ? "Generating" : "Generate"}
              </button>
            </div>

            <div className="form-grid">
              <NumberField
                label="Users"
                description="Sentetik finans ağında oluşturulacak hesap sayısı."
                value={generation.users}
                min={10}
                onChange={(users) => setGeneration((current) => ({ ...current, users }))}
              />
              <NumberField
                label="Transactions"
                description="Hesaplar arasında üretilecek toplam ödeme kaydı."
                value={generation.transactions}
                min={10}
                onChange={(transactions) =>
                  setGeneration((current) => ({ ...current, transactions }))
                }
              />
              <NumberField
                label="Rings"
                description="Veriye yerleştirilecek gizli fraud grubu sayısı."
                value={generation.rings}
                min={0}
                onChange={(rings) => setGeneration((current) => ({ ...current, rings }))}
              />
              <NumberField
                label="Ring Size"
                description="Her fraud ring içinde kaç kullanıcının yer alacağını belirler."
                value={generation.ring_size}
                min={3}
                onChange={(ring_size) =>
                  setGeneration((current) => ({ ...current, ring_size }))
                }
              />
              <NumberField
                label="Fraud Intensity"
                description="Fraud davranışının ne kadar yoğun ve görünür olacağını kontrol eder."
                value={generation.fraud_intensity}
                min={0}
                max={1}
                step={0.05}
                onChange={(fraud_intensity) =>
                  setGeneration((current) => ({ ...current, fraud_intensity }))
                }
              />
              <NumberField
                label="Seed"
                description="Aynı parametrelerle aynı sentetik veriyi tekrar üretmeyi sağlar."
                value={generation.seed}
                min={0}
                onChange={(seed) => setGeneration((current) => ({ ...current, seed }))}
              />
              <label className="field">
                <span>Base Timestamp</span>
                <small>Sentetik transaction zamanları üretilirken kullanılan başlangıç tarihi.</small>
                <input
                  value={generation.base_timestamp}
                  onChange={(event) =>
                    setGeneration((current) => ({
                      ...current,
                      base_timestamp: event.target.value,
                    }))
                  }
                />
              </label>
            </div>

            <DatasetMetrics dataset={run?.dataset ?? null} />
          </section>
        )}

        {activeStep === 2 && (
          <section className="workspace-panel">
            <div className="panel-heading">
              <div>
                <span className="eyebrow">Step 2</span>
                <h2>Scoring Model</h2>
              </div>
              <button
                className="primary-button"
                onClick={handleAnalyze}
                disabled={!run || loading !== null}
                title="Run analysis"
              >
                <Activity size={17} /> {loading === "analysis" ? "Analyzing" : "Analyze"}
              </button>
            </div>

            <div className="form-grid">
              <NumberField
                label="Threshold"
                description="Bir cluster'ın şüpheli sayılması için gereken minimum fraud score."
                value={analysis.threshold}
                min={0}
                max={1}
                step={0.01}
                onChange={(threshold) => setAnalysis((current) => ({ ...current, threshold }))}
              />
              <NumberField
                label="density (alpha)"
                description="density değerinin fraud_score üzerindeki ağırlığı."
                value={analysis.alpha}
                min={0}
                max={1}
                step={0.01}
                onChange={(alpha) => setAnalysis((current) => ({ ...current, alpha }))}
              />
              <NumberField
                label="cycle_signal (beta)"
                description="cycle_signal değerinin fraud_score üzerindeki ağırlığı."
                value={analysis.beta}
                min={0}
                max={1}
                step={0.01}
                onChange={(beta) => setAnalysis((current) => ({ ...current, beta }))}
              />
              <NumberField
                label="volume_norm (gamma)"
                description="volume_norm değerinin fraud_score üzerindeki ağırlığı."
                value={analysis.gamma}
                min={0}
                max={1}
                step={0.01}
                onChange={(gamma) => setAnalysis((current) => ({ ...current, gamma }))}
              />
              <NumberField
                label="openness_norm (delta)"
                description="openness_norm değerinin fraud_score üzerinden düşülecek ağırlığı."
                value={analysis.delta}
                min={0}
                max={1}
                step={0.01}
                onChange={(delta) => setAnalysis((current) => ({ ...current, delta }))}
              />
              <NumberField
                label="Min Cluster Size"
                description="Şüpheli olarak işaretlenebilecek en küçük cluster boyutu."
                value={analysis.min_cluster_size}
                min={1}
                onChange={(min_cluster_size) =>
                  setAnalysis((current) => ({ ...current, min_cluster_size }))
                }
              />
            </div>

            <AnalysisMetrics summary={analysisSummary} />
          </section>
        )}

        {activeStep === 3 && (
          <section className="graph-workspace">
            <div className="summary-row">
              <DatasetMetrics dataset={run?.dataset ?? null} />
              <AnalysisMetrics summary={analysisSummary} />
            </div>

            <div className="toolbar">
              <NumberField
                label="Max Nodes"
                description="Graph görünümünde çizilecek maksimum node sayısı."
                value={maxNodes}
                min={10}
                max={450}
                onChange={setMaxNodes}
              />
              <NumberField
                label="Min Score"
                description="Bu fraud score değerinin altındaki cluster'ları gizler."
                value={minScore}
                min={0}
                max={1}
                step={0.01}
                onChange={setMinScore}
              />
              <label className="switch-field">
                <input
                  type="checkbox"
                  checked={expandNeighbors}
                  onChange={(event) => setExpandNeighbors(event.target.checked)}
                />
                <span>
                  Expand Neighbors
                  <small>Seçili odağın etrafındaki bağlantılı karşı tarafları ekler.</small>
                </span>
              </label>
              <button
                className="secondary-button"
                onClick={() => loadGraph()}
                disabled={!analysisSummary || loading !== null}
                title="Refresh graph"
              >
                <RefreshCw size={17} /> {loading === "graph" ? "Loading" : "Refresh"}
              </button>
              <button
                className="secondary-button"
                onClick={handleResetFocus}
                disabled={!analysisSummary || loading !== null}
                title="Return to the full graph view"
              >
                <Network size={17} /> Overview
              </button>
            </div>

            <div className="graph-layout">
              <div className="graph-panel">
                <GraphPanel
                  payload={graph}
                  selectedNodeId={selectedNode?.id ?? null}
                  onSelectNode={handleNodeSelect}
                />
              </div>
              <DetailPanel node={selectedNode} cluster={selectedClusterDetails} />
            </div>

            <section className="cluster-section">
              <div className="panel-heading compact">
                <div>
                  <span className="eyebrow">Ranked SCCs</span>
                  <h2>Clusters</h2>
                </div>
                <div className="cluster-actions">
                  {selectedCluster && (
                    <button
                      className="secondary-button compact-button"
                      onClick={handleResetFocus}
                      disabled={loading !== null}
                      title="Exit selected cluster focus"
                    >
                      <Network size={15} /> Overview
                    </button>
                  )}
                  <span className="count-pill">{clusters.length}</span>
                </div>
              </div>
              <ClusterTable
                clusters={clusters}
                selectedCluster={selectedCluster}
                onSelect={handleClusterSelect}
              />
            </section>
          </section>
        )}
      </main>
    </div>
  );
}
