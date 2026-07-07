import argparse
import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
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

TRAINING_EXCLUDED_COLUMNS = {
    "customerid",
    "techsupport",
    "phoneservice",
    "multiplelines",
}

DEFAULT_TELCO_CSV_PATH = os.path.expanduser("~/Downloads/Telco-Customer-Churn_net.csv")
DEFAULT_CLEANED_OUTPUT_PATH = os.path.expanduser("~/Downloads/Telco-Customer-Churn_net_cleaned.csv")
DEFAULT_TRAINED_OUTPUT_PATH = os.path.expanduser("~/Downloads/Telco-Customer-Churn_net_trained.csv")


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


def _normalize_column_key(name: str) -> str:
    return "".join(ch for ch in str(name).strip().lower() if ch.isalnum())


def to_snake_case(name: str) -> str:
    name = str(name).strip()
    name = "".join(ch if ch.isalnum() else "_" for ch in name)
    while "__" in name:
        name = name.replace("__", "_")
    return name.strip("_").lower()


def clean_ingested_telco_dataframe(df: pd.DataFrame) -> Tuple[pd.DataFrame, Dict[str, int]]:
    input_rows, input_cols = df.shape
    cleaned_df = df.copy()

    def _print_step_preview(step_name: str, frame: pd.DataFrame, rows: int = 5) -> None:
        print(f"\nPreview after {step_name} (showing first {rows} rows):")
        print(frame.head(rows).to_string(index=False))

    # Remove requested columns before the cleaning steps.
    cols_to_drop = [c for c in cleaned_df.columns if _normalize_column_key(c) in EXCLUDED_FEATURE_COLUMNS]
    cleaned_df = cleaned_df.drop(columns=cols_to_drop, errors="ignore")
    _print_step_preview("column exclusion", cleaned_df)

    # Normalize strings and identify blank cells.
    for col in cleaned_df.columns:
        if cleaned_df[col].dtype == object or pd.api.types.is_string_dtype(cleaned_df[col]):
            cleaned_df[col] = cleaned_df[col].astype(str).str.strip()
            cleaned_df[col] = cleaned_df[col].replace({"": np.nan, "nan": np.nan, "none": np.nan, "null": np.nan})
    cleaned_df = cleaned_df.replace(
        {
            r"(?i)^\s*no\s+internet\s+service\s*$": "No",
            r"(?i)^\s*no\s+phone\s+service\s*$": "No",
        },
        regex=True,
    )
    _print_step_preview("text normalization and 'No internet service' replacement", cleaned_df)

    # Fill blank MonthlyCharges with mean value.
    monthly_charges_col = next((c for c in cleaned_df.columns if _normalize_column_key(c) == "monthlycharges"), None)
    if monthly_charges_col:
        monthly_values = pd.to_numeric(cleaned_df[monthly_charges_col], errors="coerce")
        monthly_mean = monthly_values.mean()
        fill_value = float(monthly_mean) if pd.notna(monthly_mean) else 0.0
        cleaned_df[monthly_charges_col] = monthly_values.fillna(fill_value)
    _print_step_preview("MonthlyCharges mean imputation", cleaned_df)

    # Remove rows that still contain blank values.
    cleaned_df = cleaned_df.dropna(how="any").copy()
    _print_step_preview("blank-row removal", cleaned_df)

    output_rows, output_cols = cleaned_df.shape
    rows_cleaned = int(input_rows - output_rows)

    print("Cleaning summary")
    print(f"- Total rows before cleaning: {input_rows}")
    print(f"- Total columns before cleaning: {input_cols}")
    print(f"- Total rows after cleaning: {output_rows}")
    print(f"- Total columns after cleaning: {output_cols}")
    print(f"- Number of rows cleaned: {rows_cleaned}")

    report = {
        "input_rows": int(input_rows),
        "input_cols": int(input_cols),
        "output_rows": int(output_rows),
        "output_cols": int(output_cols),
        "rows_cleaned": int(rows_cleaned),
    }
    return cleaned_df, report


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


@dataclass
class ModelResult:
    name: str
    model: Pipeline
    accuracy: float
    f1: float


def train_models_with_80_20_split(cleaned_df: pd.DataFrame, target_column: str = "churn") -> Tuple[ModelResult, List[Dict]]:
    train_df = cleaned_df.rename(columns={c: to_snake_case(c) for c in cleaned_df.columns}).copy()
    target_column = to_snake_case(target_column)

    if target_column not in train_df.columns:
        raise ValueError(f"Target column '{target_column}' not found for training.")

    drop_training_cols = [
        c for c in train_df.columns if to_snake_case(c) in TRAINING_EXCLUDED_COLUMNS
    ]
    X = train_df.drop(columns=[target_column, *drop_training_cols], errors="ignore")
    y_raw = train_df[target_column].astype(str)

    if X.empty:
        raise ValueError("No training features left after applying exclusions.")

    y_encoder = LabelEncoder()
    y = y_encoder.fit_transform(y_raw)
    n_classes = len(np.unique(y))

    class_counts = pd.Series(y).value_counts()
    can_stratify = len(class_counts) > 1 and class_counts.min() >= 2

    x_train, x_test, y_train, y_test = train_test_split(
        X,
        y,
        test_size=0.2,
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

        xgb_params = {
            "n_estimators": 300,
            "learning_rate": 0.05,
            "max_depth": 6,
            "subsample": 0.9,
            "colsample_bytree": 0.9,
            "random_state": 42,
        }
        if n_classes <= 2:
            xgb_params.update(
                {
                    "objective": "binary:logistic",
                    "eval_metric": "logloss",
                }
            )
        else:
            xgb_params.update(
                {
                    "objective": "multi:softmax",
                    "eval_metric": "mlogloss",
                    "num_class": n_classes,
                }
            )

        candidate_models.append(
            (
                "xgboost",
                XGBClassifier(**xgb_params),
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
    best.model._training_features = X.columns.tolist()

    print("\nTraining summary (80/20 split)")
    print(f"- Features excluded from training: {', '.join(sorted(TRAINING_EXCLUDED_COLUMNS))}")
    print(f"- Features used for training: {X.shape[1]}")
    print(f"- Training rows: {len(x_train)}")
    print(f"- Test rows: {len(x_test)}")
    print(f"- Best model: {best.name}")
    print(f"- Best accuracy: {best.accuracy:.4f}")
    print(f"- Best weighted F1: {best.f1:.4f}")

    print("\nAll model scores")
    for score in all_scores:
        print(f"- {score['model']}: accuracy={score['accuracy']:.4f}, f1={score['f1']:.4f}")

    return best, all_scores


def build_trained_output_dataframe(cleaned_df: pd.DataFrame, trained_model: Pipeline, target_column: str = "churn") -> pd.DataFrame:
    train_df = cleaned_df.rename(columns={c: to_snake_case(c) for c in cleaned_df.columns}).copy()
    target_column = to_snake_case(target_column)

    drop_training_cols = [
        c for c in train_df.columns if to_snake_case(c) in TRAINING_EXCLUDED_COLUMNS
    ]
    features = train_df.drop(columns=[target_column, *drop_training_cols], errors="ignore")

    encoded_preds = trained_model.predict(features)
    proba = None
    if hasattr(trained_model, "predict_proba"):
        try:
            proba = trained_model.predict_proba(features)
        except Exception:
            proba = None

    label_encoder = getattr(trained_model, "_label_encoder", None)
    if label_encoder is not None:
        preds = label_encoder.inverse_transform(encoded_preds.astype(int))
    else:
        preds = encoded_preds

    trained_output_df = cleaned_df.copy()
    trained_output_df["predicted_chrn"] = preds

    # Build the exact trained-file shape requested by the user.
    required_columns = [
        "customerID",
        "tenure",
        "MultipleLines",
        "InternetService",
        "TechSupport",
        "Contract",
        "PaymentMethod",
        "MonthlyCharges",
        "TotalCharges",
        "Churn",
        "predicted_chrn",
    ]

    normalized_to_actual = {to_snake_case(c): c for c in trained_output_df.columns}
    export_df = pd.DataFrame(index=trained_output_df.index)
    for col in required_columns:
        normalized = to_snake_case(col)
        actual_col = normalized_to_actual.get(normalized)
        if actual_col is not None:
            export_df[col] = trained_output_df[actual_col]
        else:
            export_df[col] = ""

    return export_df


def upload_trained_data_to_neo4j_customer_schema(
    trained_df: pd.DataFrame,
    model_name: str,
    target_column: str = "churn",
    database: str = "network",
) -> Dict:
    upload_df = trained_df.rename(columns={c: to_snake_case(c) for c in trained_df.columns}).copy()

    customer_key = "customerid" if "customerid" in upload_df.columns else "customer_id" if "customer_id" in upload_df.columns else None
    if not customer_key:
        raise ValueError("Customer identifier column not found. Expected customerid or customer_id.")
    if customer_key != "customerid":
        upload_df["customerid"] = upload_df[customer_key]

    target_column = to_snake_case(target_column)
    if "predicted_chrn" not in upload_df.columns:
        raise ValueError("Trained dataframe must contain 'predicted_chrn' column for Neo4j upload.")

    uri = os.getenv("NEO4J_URI", "neo4j://localhost:7687")
    user = os.getenv("NEO4J_USER", "neo4j")
    password = os.getenv("NEO4J_PASSWORD", "password")

    rows = upload_df.fillna("").to_dict(orient="records")

    run_id = f"run_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"
    stats = {
        "run_id": run_id,
        "database": database,
        "input_rows": int(len(upload_df)),
        "schema_columns_modeled": [
            c
            for c in [
                "customerid",
                "tenure",
                "multiplelines",
                "internetservice",
                "techsupport",
                "contract",
                "paymentmethod",
                "monthlycharges",
                "totalcharges",
                target_column,
                "predicted_chrn",
            ]
            if c in upload_df.columns
        ],
        "query_counters": {},
    }

    def update_counters(name: str, summary):
        counters = summary.counters
        stats["query_counters"][name] = {
            "nodes_created": int(counters.nodes_created),
            "relationships_created": int(counters.relationships_created),
            "properties_set": int(counters.properties_set),
        }

    driver = GraphDatabase.driver(uri, auth=(user, password))
    with driver.session(database=database) as session:
        customer_result = session.run(
            """
            UNWIND $rows AS row
            MERGE (c:Customer {customer_id: row.customerid})
            SET c.tenure = toInteger(coalesce(row.tenure, 0)),
                c.monthly_charges = toFloat(coalesce(row.monthlycharges, 0.0)),
                c.total_charges = toFloat(coalesce(row.totalcharges, 0.0)),
                c.actual_churn = row[$target_column],
                c.predicted_churn = row.predicted_chrn,
                c.updated_at = datetime()
            """,
            {"rows": rows, "target_column": target_column},
        )
        update_counters("customers", customer_result.consume())

        dimensions_result = session.run(
            """
            UNWIND $rows AS row
            MATCH (c:Customer {customer_id: row.customerid})

            WITH c, row,
                      CASE WHEN row.multiplelines IS NULL OR trim(toString(row.multiplelines)) = '' THEN 'Unknown' ELSE toString(row.multiplelines) END AS multiple_lines_value,
                      CASE WHEN row.techsupport IS NULL OR trim(toString(row.techsupport)) = '' THEN 'Unknown' ELSE toString(row.techsupport) END AS tech_support_value,
                 CASE WHEN row.contract IS NULL OR trim(toString(row.contract)) = '' THEN 'Unknown' ELSE toString(row.contract) END AS contract_name,
                 CASE WHEN row.paymentmethod IS NULL OR trim(toString(row.paymentmethod)) = '' THEN 'Unknown' ELSE toString(row.paymentmethod) END AS payment_method_name,
                 CASE WHEN row.internetservice IS NULL OR trim(toString(row.internetservice)) = '' THEN 'Unknown' ELSE toString(row.internetservice) END AS internet_service_name,
                 CASE WHEN row[$target_column] IS NULL OR trim(toString(row[$target_column])) = '' THEN 'Unknown' ELSE toString(row[$target_column]) END AS actual_churn_value,
                      CASE WHEN row.predicted_chrn IS NULL OR trim(toString(row.predicted_chrn)) = '' THEN 'Unknown' ELSE toString(row.predicted_chrn) END AS predicted_churn_value,
                      CASE
                          WHEN toInteger(coalesce(row.tenure, 0)) <= 12 THEN '0-12'
                          WHEN toInteger(coalesce(row.tenure, 0)) <= 24 THEN '13-24'
                          WHEN toInteger(coalesce(row.tenure, 0)) <= 48 THEN '25-48'
                          ELSE '49+'
                      END AS tenure_band,
                      CASE
                          WHEN toFloat(coalesce(row.monthlycharges, 0.0)) < 35 THEN 'Low'
                          WHEN toFloat(coalesce(row.monthlycharges, 0.0)) < 70 THEN 'Medium'
                          ELSE 'High'
                      END AS monthly_charge_band,
                      CASE
                          WHEN toFloat(coalesce(row.totalcharges, 0.0)) < 1000 THEN 'Low'
                          WHEN toFloat(coalesce(row.totalcharges, 0.0)) < 3000 THEN 'Medium'
                          ELSE 'High'
                      END AS total_charge_band

                MERGE (ml:MultipleLines {value: multiple_lines_value})
                MERGE (c)-[:HAS_MULTIPLE_LINES]->(ml)

                MERGE (ts:TechSupport {value: tech_support_value})
                MERGE (c)-[:HAS_TECH_SUPPORT]->(ts)

            MERGE (ct:Contract {name: contract_name})
            MERGE (c)-[:USES_CONTRACT]->(ct)

            MERGE (pm:PaymentMethod {name: payment_method_name})
            MERGE (c)-[:PAYS_VIA]->(pm)

            MERGE (is:InternetService {name: internet_service_name})
            MERGE (c)-[:USES_INTERNET_SERVICE]->(is)

            MERGE (acs:ChurnStatus {value: actual_churn_value})
            MERGE (c)-[:HAS_ACTUAL_CHURN]->(acs)

            MERGE (pcs:PredictedChurnStatus {value: predicted_churn_value, model_name: $model_name})
            MERGE (c)-[:HAS_PREDICTED_CHURN]->(pcs)

            MERGE (tb:TenureBand {value: tenure_band})
            MERGE (c)-[:IN_TENURE_BAND]->(tb)

            MERGE (mcb:MonthlyChargeBand {value: monthly_charge_band})
            MERGE (c)-[:IN_MONTHLY_CHARGE_BAND]->(mcb)

            MERGE (tcb:TotalChargeBand {value: total_charge_band})
            MERGE (c)-[:IN_TOTAL_CHARGE_BAND]->(tcb)
            """,
            {"rows": rows, "model_name": model_name, "target_column": target_column},
        )
        update_counters("dimensions", dimensions_result.consume())

    driver.close()
    return stats


def print_telco_csv_preview() -> None:
    telco_df = read_tabular_file(DEFAULT_TELCO_CSV_PATH)
    cleaned_df, _ = clean_ingested_telco_dataframe(telco_df)
    cleaned_df.to_csv(DEFAULT_CLEANED_OUTPUT_PATH, index=False)
    print(f"Cleaned CSV saved to: {DEFAULT_CLEANED_OUTPUT_PATH}")
    print("First 15 cleaned rows from ~/Downloads/Telco-Customer-Churn_net.csv")
    print(cleaned_df.head(15).to_string(index=False))

    # Training on cleaned data using 80/20 split.
    best_model, _ = train_models_with_80_20_split(cleaned_df, target_column="churn")

    trained_output_df = build_trained_output_dataframe(cleaned_df, best_model.model, target_column="churn")
    trained_output_df.to_csv(DEFAULT_TRAINED_OUTPUT_PATH, index=False)
    print(f"\nTrained data saved to: {DEFAULT_TRAINED_OUTPUT_PATH}")
    print("First 15 rows from trained data")
    print(trained_output_df.head(15).to_string(index=False))

    # Upload trained data to Neo4j using customer-centric schema on network database.
    upload_stats = upload_trained_data_to_neo4j_customer_schema(
        trained_output_df,
        model_name=best_model.name,
        target_column="churn",
        database="network",
    )
    print("\nNeo4j upload summary (customer-centric schema)")
    print(json.dumps(upload_stats, indent=2))


if __name__ == "__main__":
    print_telco_csv_preview()






