# Financial Fraud Detection System Simulation

This project builds a synthetic fintech transaction network, stores it in SQLite, extracts SCC communities with Kosaraju, scores suspicious clusters, visualizes the graph, and exports outputs.

## 1) Setup

```bash
python -m pip install -r requirements.txt
```

## 2) Generate Synthetic Data

```bash
python main.py generate-data --reset --users 1000 --transactions 10000 --rings 3 --ring-size 6 --fraud-intensity 0.75 --seed 42
```

This writes:

- `users`
- `transactions`
- `fraud_rings`

into `data/fraud_graph.db`.

## 3) Run Analysis

```bash
python main.py analyze --threshold 0.55 --alpha 0.35 --beta 0.25 --gamma 0.25 --delta 0.15 --min-cluster-size 3
```

This computes:

- Directed graph from SQL view `v_edge_agg`
- SCC components with Kosaraju
- Cluster heuristics (density, short cycles, openness, volume)
- Fraud score and suspicious labels

and persists:

- `analysis_clusters`
- `analysis_nodes`

## 4) Visualize

PyVis interactive HTML:

```bash
python main.py visualize
```

This writes the full graph outputs:

- `outputs/network.html`
- `outputs/network.png`

and focused graph outputs:

- `outputs/network_focus.html`
- `outputs/network_focus.png`

## 5) Export

```bash
python main.py export --output-dir outputs
```

Outputs:

- `outputs/node_metrics.csv`
- `outputs/scc_summary.csv`
- `outputs/flagged_clusters.json`

Default full run:

```bash
python main.py generate-data --reset
python main.py analyze
python main.py visualize
python main.py export --output-dir outputs
```

## CLI Overview

```bash
python main.py --help
python main.py generate-data --help
python main.py analyze --help
python main.py visualize --help
python main.py export --help
```

## Tests

```bash
python -m pytest -q
```

Coverage focus:

- Kosaraju correctness
- deterministic synthetic generation (seed)
- end-to-end suspicious ring detection

## Web Simulation Demo

The web app keeps the CLI pipeline intact and adds an interactive local demo:

- Backend: FastAPI over the existing SQLite, synthetic generation, SCC analysis, and scoring logic.
- Frontend: React + Vite + TypeScript with sigma.js/graphology for the network view.
- Web runs are isolated under `data/runs/{run_id}.db`; they do not overwrite `data/fraud_graph.db`.

Install Python dependencies:

```bash
python -m pip install -r requirements.txt
```

Install frontend dependencies on Windows PowerShell with `npm.cmd`:

```bash
cd frontend
cmd /c npm install
```

Run the backend from the project root:

```bash
python -m uvicorn src.api:app --reload --host 127.0.0.1 --port 8000
```

Run the frontend in another terminal:

```bash
cd frontend
cmd /c npm run dev
```

Open:

```text
http://127.0.0.1:5173
```

Frontend checks:

```bash
cd frontend
cmd /c npm test
cmd /c npm run build
```
