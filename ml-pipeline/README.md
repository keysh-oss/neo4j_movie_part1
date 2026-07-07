# ML Pipeline for Ingest → Clean → Train → Predict → Neo4j (network)

This module adds a Python ML workflow using **pandas** for ingest/cleaning, multiple model libraries for prediction, graph generation, and optional upload of cleaned data to Neo4j database **`network`**.

## What this does

1. Ingests `.csv` or `.xlsx`
2. Cleans and normalizes data
3. Applies strict blank-row rule: any blank cell drops row
4. Trains multiple model candidates (3+ libraries when available)
5. Predicts on real/inference data
6. Generates graph visualization (`networkx` + `matplotlib`)
7. Uploads cleaned data + predictions to Neo4j database `network`

## Libraries used

- `pandas` (ingest, cleaning)
- `scikit-learn` (preprocessing, baseline model training)
- `xgboost` (gradient boosting candidate)
- `catboost` (boosting candidate)
- `neo4j` (upload)
- `networkx` + `matplotlib` (graph visualization)

## Setup

Install dependencies from this folder:

```bash
pip install -r requirements.txt
```

## Run

```bash
python run_pipeline.py \
  --train-file /absolute/path/train.csv \
  --real-file /absolute/path/real_data.csv \
  --target-column status \
  --output-dir /absolute/path/output \
  --upload-neo4j
```

### Optional upload gate controls (recommended)

When `--upload-neo4j` is provided, upload is gated by quality checks:

- minimum cleaned rows (`--upload-min-clean-rows`, default `10`)
- minimum clean ratio (`--upload-min-clean-ratio`, default `0.60`)
- minimum best-model F1 (`--upload-min-f1`, default `0.50`)

You can override the gate with `--force-upload`.

Example:

```bash
python run_pipeline.py \
  --train-file /absolute/path/Telco_Customer_Churn_Expanded.xlsx \
  --target-column Churn \
  --output-dir /absolute/path/output \
  --upload-neo4j \
  --upload-min-clean-rows 100 \
  --upload-min-clean-ratio 0.80 \
  --upload-min-f1 0.65
```

### Required Neo4j env variables

Uses defaults if not set:

- `NEO4J_URI` default: `neo4j://localhost:7687`
- `NEO4J_USER` default: `neo4j`
- `NEO4J_PASSWORD` default: `password`
- `NEO4J_DATABASE` default: `network`

## Output artifacts

Under `--output-dir`:

- `cleaned_data.csv`
- `predictions.csv`
- `final_trained_data.csv`
- `model_metrics.json`
- `feature_graph.png`

`model_metrics.json` also includes:

- `algorithms_used_count`
- `upload_gate` (checks, thresholds, observed values)
- `neo4j_upload` (attempted/uploaded/blocked info)

## Chat-agent integration readiness

This pipeline already writes machine-readable output (`model_metrics.json`, `predictions.csv`, `final_trained_data.csv`) that can be consumed by `chat-agent/server.js`.

You can also run this flow from Chat Agent UI via backend endpoint:

- `POST /api/ml/pipeline/run` (upload file + clean + train + optional Neo4j upload)
- `GET /api/ml/pipeline/artifact/:artifact` for downloads (`cleaned_data`, `predictions`, `final_trained_data`, `model_metrics`, `feature_graph`)

Suggested integration approach (next step):

1. Add a backend route in chat-agent, e.g. `POST /api/ml/predict`
2. Route triggers this script with a selected file and target
3. Parse `model_metrics.json` + `predictions.csv`
4. Return predictions + AI suggestions from existing OpenAI flow



How to test this : 

/Users/keysh/Downloads/neo4j_movie/neo4j_movie_part1/.venv/bin/python /Users/keysh/Downloads/neo4j_movie/neo4j_movie_part1/ml-pipeline/run_pipeline.py \
  --train-file /Users/keysh/Downloads/neo4j_movie/neo4j_movie_part1/Telco_Customer_Churn_Expanded.xlsx \
  --target-column Churn \
  --output-dir /Users/keysh/Downloads/neo4j_movie/neo4j_movie_part1/ml-pipeline/outputs_telco


  ## test with upload gate to neo4j
  /Users/keysh/Downloads/neo4j_movie/neo4j_movie_part1/.venv/bin/python /Users/keysh/Downloads/neo4j_movie/neo4j_movie_part1/ml-pipeline/run_pipeline.py \
  --train-file /Users/keysh/Downloads/neo4j_movie/neo4j_movie_part1/Telco_Customer_Churn_Expanded.xlsx \
  --target-column Churn \
  --output-dir /Users/keysh/Downloads/neo4j_movie/neo4j_movie_part1/ml-pipeline/outputs_telco \
  --upload-neo4j \
  --upload-min-clean-rows 100 \
  --upload-min-clean-ratio 0.80 \
  --upload-min-f1 0.65

  ## restart the server 

  pkill -f "node server.js" || true; nohup npm --prefix /Users/keysh/Downloads/neo4j_movie/neo4j_movie_part1/chat-agent start >/tmp/chatagent_server.log 2>&1