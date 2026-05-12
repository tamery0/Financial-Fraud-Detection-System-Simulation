export interface RunCreateRequest {
  users: number;
  transactions: number;
  rings: number;
  ring_size: number;
  fraud_intensity: number;
  seed: number;
  base_timestamp: string;
}

export interface AnalysisRunRequest {
  threshold: number;
  alpha: number;
  beta: number;
  gamma: number;
  delta: number;
  min_cluster_size: number;
}

export interface DatasetSummary {
  users: number;
  transactions: number;
  rings: number;
  ring_memberships: number;
  seed_fraud_users: number;
  total_amount: number;
  first_ts: string | null;
  last_ts: string | null;
}

export interface AnalysisRunSummary {
  total_clusters: number;
  suspicious_clusters: number;
  total_nodes: number;
  total_edges: number;
  top_score: number;
  average_score: number;
}

export interface RingOverlap {
  ring_id: string;
  count: number;
}

export interface ClusterSummary {
  cluster_id: string;
  size: number;
  internal_edges: number;
  internal_tx_count: number;
  internal_volume: number;
  density: number;
  ext_in_edges: number;
  ext_out_edges: number;
  cycle_3_count: number;
  cycle_4_count: number;
  cycle_signal: number;
  external_openness: number;
  fraud_score: number;
  is_suspicious: boolean;
  ring_overlap: RingOverlap[];
}

export interface RunCreateResponse {
  run_id: string;
  db_path: string;
  dataset: DatasetSummary;
}

export interface AnalysisRunResponse {
  run_id: string;
  summary: AnalysisRunSummary;
  clusters: ClusterSummary[];
}

export interface RunSummaryResponse {
  run_id: string;
  db_path: string;
  dataset: DatasetSummary;
  analysis: AnalysisRunSummary | null;
}

export interface GraphNode {
  id: string;
  label: string;
  cluster_id: string;
  segment: string;
  in_degree: number;
  out_degree: number;
  weighted_degree: number;
  in_tx_count: number;
  out_tx_count: number;
  total_amount_in: number;
  total_amount_out: number;
  is_seed_fraud: boolean;
  is_suspicious: boolean;
  fraud_score: number;
  cluster_size: number;
  size: number;
  color: string;
  show_label: boolean;
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  tx_count: number;
  total_amount: number;
  avg_amount: number;
  is_suspicious_internal: boolean;
  size: number;
  color: string;
}

export interface GraphPayload {
  run_id: string;
  nodes: GraphNode[];
  edges: GraphEdge[];
  clusters: ClusterSummary[];
  focus: {
    mode: string;
    cluster_id: string | null;
    node_id: string | null;
    max_nodes: number;
    min_score: number;
    suspicious_only: boolean;
    expand_neighbors: boolean;
  };
}

export interface GraphFilters {
  max_nodes: number;
  min_score: number;
  suspicious_only?: boolean;
  expand_neighbors: boolean;
  cluster_id?: string;
  node_id?: string;
}
