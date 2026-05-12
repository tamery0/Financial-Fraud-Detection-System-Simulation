import type {
  AnalysisRunRequest,
  AnalysisRunResponse,
  ClusterSummary,
  GraphFilters,
  GraphPayload,
  RunCreateRequest,
  RunCreateResponse,
  RunSummaryResponse,
} from "./types";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });

  if (!response.ok) {
    let message = `${response.status} ${response.statusText}`;
    try {
      const payload = (await response.json()) as { detail?: string };
      if (payload.detail) {
        message = payload.detail;
      }
    } catch {
      message = await response.text();
    }
    throw new Error(message);
  }

  return (await response.json()) as T;
}

export function createRun(payload: RunCreateRequest): Promise<RunCreateResponse> {
  return request<RunCreateResponse>("/api/runs", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function runAnalysis(
  runId: string,
  payload: AnalysisRunRequest,
): Promise<AnalysisRunResponse> {
  return request<AnalysisRunResponse>(`/api/runs/${runId}/analysis`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getSummary(runId: string): Promise<RunSummaryResponse> {
  return request<RunSummaryResponse>(`/api/runs/${runId}/summary`);
}

export function getClusters(
  runId: string,
  options: { limit?: number; min_score?: number; suspicious_only?: boolean } = {},
): Promise<ClusterSummary[]> {
  const query = new URLSearchParams();
  if (options.limit !== undefined) query.set("limit", String(options.limit));
  if (options.min_score !== undefined) query.set("min_score", String(options.min_score));
  if (options.suspicious_only !== undefined) {
    query.set("suspicious_only", String(options.suspicious_only));
  }
  return request<ClusterSummary[]>(`/api/runs/${runId}/clusters?${query.toString()}`);
}

export function getGraph(runId: string, filters: GraphFilters): Promise<GraphPayload> {
  const query = new URLSearchParams({
    max_nodes: String(filters.max_nodes),
    min_score: String(filters.min_score),
    suspicious_only: String(filters.suspicious_only ?? false),
    expand_neighbors: String(filters.expand_neighbors),
  });
  if (filters.cluster_id) query.set("cluster_id", filters.cluster_id);
  if (filters.node_id) query.set("node_id", filters.node_id);
  return request<GraphPayload>(`/api/runs/${runId}/graph?${query.toString()}`);
}
