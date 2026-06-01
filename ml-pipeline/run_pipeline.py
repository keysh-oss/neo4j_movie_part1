import argparse
import json
import os
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from neo4j import GraphDatabase
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.metrics import accuracy_score, f1_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, LabelEncoder

import matplotlib.pyplot as plt
import networkx as nx


EXCLUDED_FEATURE_COLUMNS = {
    "gender",
    "dependents",
    "onlinebackup",
    "streamingtv",
    "paperlessbilling",
    "onlinesecurity",
    "deviceprotection",
    "streamingmovies",
}

DEFAULT_TELCO_CSV_PATH = os.path.expanduser("~/Downloads/Telco-Customer-Churn_net.csv")


def read_tabular_file(file_path: str) -> pd.DataFrame:
    input_path = os.path.expanduser(str(file_path).strip())

    if os.path.basename(input_path).lower() == "telco-customer-churn_net.csv" and not os.path.exists(input_path):
        if os.path.exists(DEFAULT_TELCO_CSV_PATH):
            input_path = DEFAULT_TELCO_CSV_PATH

    ext = os.path.splitext(input_path)[1].lower()
    if ext == ".csv":
        return pd.read_csv(input_path)
    if ext in (".xlsx", ".xls"):
        return pd.read_excel(input_path)
    raise ValueError(f"Unsupported file extension: {ext}. Use CSV or XLSX.")


def to_snake_case(name: str) -> str:
    name = str(name).strip()
    name = "".join(ch if ch.isalnum() else "_" for ch in name)
    while "__" in name:
        name = name.replace("__", "_")
    return name.strip("_").lower()


def clean_dataframe(df: pd.DataFrame, target_column: str) -> Tuple[pd.DataFrame, Dict]:
    report = {
        "input_rows": int(len(df)),
        "dropped_blank_rule_rows": 0,
        "dropped_duplicates": 0,
        "columns_renamed": {},
    }

    renamed = {col: to_snake_case(col) for col in df.columns}
    report["columns_renamed"] = renamed
    df = df.rename(columns=renamed)

    target_column = to_snake_case(target_column)
    if target_column not in df.columns:
        raise ValueError(f"Target column '{target_column}' not found after normalization.")

    for col in df.columns:
        if df[col].dtype == object:
            df[col] = df[col].astype(str).str.strip()
            df[col] = df[col].replace({"": np.nan, "nan": np.nan, "none": np.nan, "null": np.nan})

    # Telco normalization: service availability columns must be strict Yes/No.
    telco_yes_no_columns = [
        "multiplelines",
        "onlinesecurity",
        "onlinebackup",
        "deviceprotection",
        "techsupport",
        "streamingtv",
        "streamingmovies",
    ]
    for col in telco_yes_no_columns:
        if col not in df.columns:
            continue

        normalized = df[col].astype(str).str.strip().str.lower()
        normalized = normalized.replace(
            {
                "yes": "Yes",
                "y": "Yes",
                "true": "Yes",
                "1": "Yes",
                "no": "No",
                "n": "No",
                "false": "No",
                "0": "No",
                "no phone service": "No",
                "no internet service": "No",
            }
        )

        # Any non-null value outside yes/no is treated as invalid and nulled.
        valid_mask = normalized.isin(["Yes", "No"])
        normalized = normalized.where(valid_mask, np.nan)
        df[col] = normalized

    # Special rule: if tenure is blank/invalid, impute with column average.
    if "tenure" in df.columns:
        tenure_numeric = pd.to_numeric(df["tenure"], errors="coerce")
        tenure_mean = tenure_numeric.mean()
        fill_value = int(round(float(tenure_mean))) if pd.notna(tenure_mean) else 0
        df["tenure"] = tenure_numeric.fillna(fill_value)

    # Rule: any blank cell drops the row
    blank_check_cols = list(df.columns)
    before_blank_drop = len(df)
    df = df.dropna(subset=blank_check_cols, how="any")
    report["dropped_blank_rule_rows"] = int(before_blank_drop - len(df))

    before_dedupe = len(df)
    df = df.drop_duplicates().copy()
    report["dropped_duplicates"] = int(before_dedupe - len(df))

    for col in df.columns:
        lower_col = col.lower()
        if any(token in lower_col for token in ["date", "time"]):
            parsed = pd.to_datetime(df[col], errors="coerce")
            if parsed.notna().mean() > 0.5:
                df[col] = parsed.dt.tz_localize("UTC", nonexistent="shift_forward", ambiguous="NaT")

    # Fill remaining nullable values for model usage
    for col in df.columns:
        if df[col].isna().any():
            if pd.api.types.is_numeric_dtype(df[col]):
                df[col] = df[col].fillna(df[col].median())
            elif pd.api.types.is_datetime64_any_dtype(df[col]):
                df[col] = df[col].fillna(pd.Timestamp("1970-01-01", tz="UTC"))
            else:
                mode = df[col].mode(dropna=True)
                df[col] = df[col].fillna(mode.iloc[0] if not mode.empty else "unknown")

    report["output_rows"] = int(len(df))
    return df, report


def build_preprocessor(X: pd.DataFrame) -> ColumnTransformer:
    numeric_features = X.select_dtypes(include=[np.number]).columns.tolist()
    categorical_features = [c for c in X.columns if c not in numeric_features]

    numeric_transformer = Pipeline(steps=[("imputer", SimpleImputer(strategy="median"))])
    categorical_transformer = Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="most_frequent")),
            ("onehot", OneHotEncoder(handle_unknown="ignore")),
        ]
    )

    return ColumnTransformer(
        transformers=[
            ("num", numeric_transformer, numeric_features),
            ("cat", categorical_transformer, categorical_features),
        ]
    )


def select_feature_columns(df: pd.DataFrame, target_column: str) -> pd.DataFrame:
    target_column = to_snake_case(target_column)
    excluded = [c for c in df.columns if c in EXCLUDED_FEATURE_COLUMNS]
    drop_cols = [target_column, *excluded]
    return df.drop(columns=drop_cols, errors="ignore")


@dataclass
class ModelResult:
    name: str
    model: Pipeline
    accuracy: float
    f1: float


def train_models(train_df: pd.DataFrame, target_column: str) -> Tuple[ModelResult, List[Dict]]:
    X = select_feature_columns(train_df, target_column)
    y_raw = train_df[target_column].astype(str)
    y_encoder = LabelEncoder()
    y = y_encoder.fit_transform(y_raw)

    n_samples = len(y)
    n_classes = len(set(y))
    test_size = 0.2
    if n_samples * test_size < max(1, n_classes):
        test_size = min(0.5, (n_classes + 1) / max(n_samples, 1))

    class_counts = pd.Series(y).value_counts()
    can_stratify = n_classes > 1 and (class_counts.min() >= 2) and (n_samples * test_size >= n_classes)

    x_train, x_test, y_train, y_test = train_test_split(
        X,
        y,
        test_size=test_size,
        random_state=42,
        stratify=y if can_stratify else None,
    )

    preprocessor = build_preprocessor(X)
    candidate_models = [
        ("scikit_random_forest", RandomForestClassifier(n_estimators=300, random_state=42)),
        ("scikit_gradient_boosting", GradientBoostingClassifier(random_state=42)),
    ]

    # xgboost candidate
    try:
        from xgboost import XGBClassifier

        candidate_models.append(
            (
                "xgboost",
                XGBClassifier(
                    n_estimators=300,
                    learning_rate=0.05,
                    max_depth=6,
                    subsample=0.9,
                    colsample_bytree=0.9,
                    objective="multi:softmax",
                    eval_metric="mlogloss",
                    random_state=42,
                ),
            )
        )
    except Exception:
        pass

    # catboost candidate
    try:
        from catboost import CatBoostClassifier

        candidate_models.append(
            (
                "catboost",
                CatBoostClassifier(
                    iterations=300,
                    learning_rate=0.05,
                    depth=6,
                    random_seed=42,
                    verbose=False,
                ),
            )
        )
    except Exception:
        pass

    all_scores: List[Dict] = []
    best: Optional[ModelResult] = None

    for name, estimator in candidate_models:
        clf = Pipeline(steps=[("preprocessor", preprocessor), ("model", estimator)])
        clf.fit(x_train, y_train)
        preds = clf.predict(x_test)
        acc = float(accuracy_score(y_test, preds))
        f1 = float(f1_score(y_test, preds, average="weighted"))
        all_scores.append({"model": name, "accuracy": acc, "f1": f1})

        if best is None or f1 > best.f1:
            best = ModelResult(name=name, model=clf, accuracy=acc, f1=f1)

    if best is None:
        raise RuntimeError("No model could be trained.")

    best.model._label_encoder = y_encoder
    return best, all_scores


def predict_with_model(model: Pipeline, real_df: pd.DataFrame, target_column: str) -> pd.DataFrame:
    features = select_feature_columns(real_df, target_column)
    preds = model.predict(features)
    label_encoder = getattr(model, "_label_encoder", None)
    if label_encoder is not None:
        preds = label_encoder.inverse_transform(preds.astype(int))

    result = real_df.copy()
    result["predicted_target"] = preds
    return result


def upload_clean_data_to_neo4j(df: pd.DataFrame, target_column: str, prediction_df: pd.DataFrame, model_name: str) -> Dict:
    uri = os.getenv("NEO4J_URI", "neo4j://localhost:7687")
    user = os.getenv("NEO4J_USER", "neo4j")
    password = os.getenv("NEO4J_PASSWORD", "password")
    database = os.getenv("NEO4J_DATABASE", "network")

    driver = GraphDatabase.driver(uri, auth=(user, password))

    customer_key = "customerid" if "customerid" in df.columns else "customer_id" if "customer_id" in df.columns else None
    if not customer_key:
        raise ValueError("Customer identifier column not found. Expected customerid or customer_id.")

    upload_df = df.copy()
    if customer_key != "customerid":
        upload_df["customerid"] = upload_df[customer_key]

    if "predicted_target" in prediction_df.columns and customer_key in prediction_df.columns:
        pred_map = prediction_df[[customer_key, "predicted_target"]].drop_duplicates(subset=[customer_key]).set_index(customer_key)["predicted_target"].to_dict()
        upload_df["predicted_target"] = upload_df[customer_key].map(pred_map)
    elif "predicted_target" in prediction_df.columns and len(prediction_df) == len(upload_df):
        upload_df["predicted_target"] = prediction_df["predicted_target"].values
    else:
        upload_df["predicted_target"] = ""

    rows = upload_df.fillna("").to_dict(orient="records")

    service_columns = [
        c for c in [
            "partner",
            "dependents",
            "phoneservice",
            "multiplelines",
            "onlinesecurity",
            "onlinebackup",
            "deviceprotection",
            "techsupport",
            "streamingtv",
            "streamingmovies",
            "paperlessbilling",
        ]
        if c in upload_df.columns
    ]

    run_id = f"run_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}"
    stats = {
        "run_id": run_id,
        "database": database,
        "input_rows": int(len(upload_df)),
        "service_columns_modeled": service_columns,
        "query_counters": {},
    }

    def update_counters(name: str, summary):
        counters = summary.counters
        stats["query_counters"][name] = {
            "nodes_created": int(counters.nodes_created),
            "relationships_created": int(counters.relationships_created),
            "properties_set": int(counters.properties_set),
        }

    with driver.session(database=database) as session:
        run_result = session.run(
            """
            MERGE (r:MLRun {run_id: $run_id})
            SET r.created_at = datetime(),
                r.target_column = $target_column,
                r.database_name = $database,
                r.model_name = $model_name,
                r.row_count = $row_count
            """,
            {
                "run_id": run_id,
                "target_column": target_column,
                "database": database,
                "model_name": model_name,
                "row_count": int(len(rows)),
            },
        )
        update_counters("ml_run", run_result.consume())

        customer_result = session.run(
            """
            UNWIND $rows AS row
            MERGE (c:Customer {customer_id: row.customerid})
            SET c.gender = row.gender,
                c.senior_citizen = toInteger(coalesce(row.seniorcitizen, 0)),
                c.partner = row.partner,
                c.dependents = row.dependents,
                c.tenure = toInteger(coalesce(row.tenure, 0)),
                c.phone_service = row.phoneservice,
                c.monthly_charges = toFloat(coalesce(row.monthlycharges, 0.0)),
                c.total_charges = toFloat(coalesce(row.totalcharges, 0.0)),
                c.actual_churn = row.churn,
                c.predicted_churn = row.predicted_target,
                c.updated_at = datetime()

            MATCH (r:MLRun {run_id: $run_id})
            MERGE (r)-[:INCLUDES_CUSTOMER]->(c)
            """,
            {"rows": rows, "run_id": run_id},
        )
        update_counters("customers", customer_result.consume())

        dimensions_result = session.run(
            """
            UNWIND $rows AS row
            MATCH (c:Customer {customer_id: row.customerid})

            MERGE (g:Gender {name: row.gender})
            MERGE (c)-[:HAS_GENDER]->(g)

            MERGE (ct:Contract {name: row.contract})
            MERGE (c)-[:USES_CONTRACT]->(ct)

            MERGE (pm:PaymentMethod {name: row.paymentmethod})
            MERGE (c)-[:PAYS_VIA]->(pm)

            MERGE (is:InternetService {name: row.internetservice})
            MERGE (c)-[:USES_INTERNET_SERVICE]->(is)

            MERGE (acs:ChurnStatus {value: row.churn})
            MERGE (c)-[:HAS_ACTUAL_CHURN]->(acs)

            MERGE (pcs:PredictedChurnStatus {value: row.predicted_target, model_name: $model_name})
            MERGE (c)-[:HAS_PREDICTED_CHURN]->(pcs)
            """,
            {"rows": rows, "model_name": model_name},
        )
        update_counters("dimensions", dimensions_result.consume())

        if service_columns:
            service_result = session.run(
                """
                UNWIND $rows AS row
                MATCH (c:Customer {customer_id: row.customerid})
                UNWIND $service_columns AS sc
                WITH c, sc, row[sc] AS val
                WHERE val IS NOT NULL AND trim(toString(val)) <> ''
                MERGE (ss:ServiceState {service: sc, value: toString(val)})
                MERGE (c)-[:HAS_SERVICE_STATE]->(ss)
                """,
                {"rows": rows, "service_columns": service_columns},
            )
            update_counters("service_states", service_result.consume())

    driver.close()
    return stats


def evaluate_upload_gate(clean_report: Dict, best_model: ModelResult, clean_df: pd.DataFrame, args) -> Dict:
    input_rows = int(clean_report.get("input_rows", 0))
    output_rows = int(clean_report.get("output_rows", len(clean_df)))
    clean_ratio = (output_rows / input_rows) if input_rows else 0.0

    checks = {
        "has_rows": output_rows > 0,
        "min_clean_rows": output_rows >= int(args.upload_min_clean_rows),
        "min_clean_ratio": clean_ratio >= float(args.upload_min_clean_ratio),
        "min_model_f1": float(best_model.f1) >= float(args.upload_min_f1),
    }

    return {
        "passed": all(checks.values()),
        "checks": checks,
        "thresholds": {
            "upload_min_clean_rows": int(args.upload_min_clean_rows),
            "upload_min_clean_ratio": float(args.upload_min_clean_ratio),
            "upload_min_f1": float(args.upload_min_f1),
        },
        "observed": {
            "input_rows": input_rows,
            "output_rows": output_rows,
            "clean_ratio": clean_ratio,
            "best_model_f1": float(best_model.f1),
        },
    }


def generate_feature_graph(clean_df: pd.DataFrame, output_png_path: str):
    numeric_df = clean_df.select_dtypes(include=[np.number])
    if numeric_df.shape[1] < 2:
        # fallback simple graph from categorical frequencies
        g = nx.Graph()
        cols = clean_df.columns[: min(5, len(clean_df.columns))]
        for c in cols:
            g.add_node(c)
        for i in range(len(cols) - 1):
            g.add_edge(cols[i], cols[i + 1], weight=1.0)
    else:
        corr = numeric_df.corr(numeric_only=True).fillna(0)
        g = nx.Graph()
        for col in corr.columns:
            g.add_node(col)
        for i, c1 in enumerate(corr.columns):
            for c2 in corr.columns[i + 1 :]:
                weight = corr.loc[c1, c2]
                if abs(weight) >= 0.2:
                    g.add_edge(c1, c2, weight=float(weight))

    plt.figure(figsize=(10, 7))
    pos = nx.spring_layout(g, seed=42)
    nx.draw_networkx_nodes(g, pos, node_size=900, node_color="#66b3ff")
    nx.draw_networkx_labels(g, pos, font_size=9)
    nx.draw_networkx_edges(g, pos, width=1.5, alpha=0.7)
    plt.title("Feature Relationship Graph")
    plt.axis("off")
    plt.tight_layout()
    plt.savefig(output_png_path, dpi=160)
    plt.close()


def run(args):
    train_df = read_tabular_file(args.train_file)
    clean_train_df, clean_report = clean_dataframe(train_df, args.target_column)

    best_model, model_scores = train_models(clean_train_df, to_snake_case(args.target_column))

    if args.real_file:
        real_df = read_tabular_file(args.real_file)
        clean_real_df, real_clean_report = clean_dataframe(real_df, args.target_column)
    else:
        clean_real_df = clean_train_df.copy()
        real_clean_report = {"note": "real_file not provided; predictions are for train dataset."}

    prediction_df = predict_with_model(best_model.model, clean_real_df, to_snake_case(args.target_column))
    final_trained_df = predict_with_model(best_model.model, clean_train_df, to_snake_case(args.target_column))

    os.makedirs(args.output_dir, exist_ok=True)
    cleaned_path = os.path.join(args.output_dir, "cleaned_data.csv")
    prediction_path = os.path.join(args.output_dir, "predictions.csv")
    final_trained_path = os.path.join(args.output_dir, "final_trained_data.csv")
    metrics_path = os.path.join(args.output_dir, "model_metrics.json")
    graph_path = os.path.join(args.output_dir, "feature_graph.png")

    clean_train_df.to_csv(cleaned_path, index=False)
    prediction_df.to_csv(prediction_path, index=False)
    final_trained_df.to_csv(final_trained_path, index=False)
    generate_feature_graph(clean_train_df, graph_path)

    payload = {
        "timestamp_utc": datetime.utcnow().isoformat(),
        "best_model": {
            "name": best_model.name,
            "accuracy": best_model.accuracy,
            "f1": best_model.f1,
        },
        "all_models": model_scores,
        "cleaning_report_train": clean_report,
        "cleaning_report_real": real_clean_report,
        "files": {
            "cleaned_data": cleaned_path,
            "predictions": prediction_path,
            "final_trained_data": final_trained_path,
            "feature_graph": graph_path,
        },
    }

    upload_gate = evaluate_upload_gate(clean_report, best_model, clean_train_df, args)
    payload["upload_gate"] = upload_gate
    payload["algorithms_used_count"] = len(model_scores)

    with open(metrics_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    if args.upload_neo4j:
        if upload_gate["passed"] or args.force_upload:
            upload_stats = upload_clean_data_to_neo4j(
                clean_train_df,
                to_snake_case(args.target_column),
                prediction_df,
                best_model.name,
            )
            payload["neo4j_upload"] = {
                "attempted": True,
                "uploaded": True,
                "database": os.getenv("NEO4J_DATABASE", "network"),
                "forced": bool(args.force_upload and not upload_gate["passed"]),
                "stats": upload_stats,
            }
        else:
            payload["neo4j_upload"] = {
                "attempted": True,
                "uploaded": False,
                "database": os.getenv("NEO4J_DATABASE", "network"),
                "blocked_reason": "Upload gate checks failed. Adjust data or thresholds, or use --force-upload.",
            }
    else:
        payload["neo4j_upload"] = {
            "attempted": False,
            "uploaded": False,
            "database": os.getenv("NEO4J_DATABASE", "network"),
        }

    print(json.dumps(payload, indent=2))


def parse_args():
    parser = argparse.ArgumentParser(description="ML pipeline: ingest, clean, train, predict, graph, and Neo4j upload")
    parser.add_argument("--train-file", required=True, help="Path to CSV/XLSX file for training")
    parser.add_argument("--real-file", required=False, default=None, help="Path to CSV/XLSX real data for prediction")
    parser.add_argument("--target-column", required=True, help="Target column to predict")
    parser.add_argument("--output-dir", required=False, default="outputs", help="Output directory")
    parser.add_argument("--upload-neo4j", action="store_true", help="Upload cleaned data + predictions to Neo4j")
    parser.add_argument("--upload-min-clean-rows", type=int, default=10, help="Minimum cleaned rows required for Neo4j upload")
    parser.add_argument("--upload-min-clean-ratio", type=float, default=0.60, help="Minimum cleaned/output ratio required for Neo4j upload")
    parser.add_argument("--upload-min-f1", type=float, default=0.50, help="Minimum best model F1 score required for Neo4j upload")
    parser.add_argument("--force-upload", action="store_true", help="Force Neo4j upload even if upload gate checks fail")
    return parser.parse_args()


if __name__ == "__main__":
    run(parse_args())
