import os
from typing import Dict, List, Tuple

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.metrics import accuracy_score, f1_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import LabelEncoder

from pycharm_ml_pipeline import (
    build_preprocessor,
    read_tabular_file,
    to_snake_case,
)


WORKSPACE_TELCO_CSV_PATH = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "Telco-Customer-Churn_net.csv")
)
DEFAULT_ANALYSIS_CSV_PATH = os.path.expanduser("~/Downloads/Telco-Customer-Churn_column_f1_scores.csv")
DEFAULT_ANALYSIS_HEATMAP_PATH = os.path.expanduser("~/Downloads/Telco-Customer-Churn_column_f1_heatmap.png")
DEFAULT_ANALYSIS_SUMMARY_PATH = os.path.expanduser("~/Downloads/Telco-Customer-Churn_column_f1_summary.csv")
DEFAULT_KEEP_DROP_CHART_PATH = os.path.expanduser("~/Downloads/Telco-Customer-Churn_column_keep_drop.png")
DEFAULT_FEATURE_F1_DROP_THRESHOLD = 0.0015
DEFAULT_FEATURE_F1_MAX_KEEP_THRESHOLD = 0.0045
ANALYSIS_EXCLUDED_COLUMNS = {"customerid"}
ALWAYS_KEEP_COLUMNS = {"monthlycharges"}


def prepare_training_data(raw_df: pd.DataFrame, target_column: str = "churn") -> Tuple[pd.DataFrame, pd.Series]:
    train_df = raw_df.rename(columns={c: to_snake_case(c) for c in raw_df.columns}).copy()
    normalized_target = to_snake_case(target_column)

    if normalized_target not in train_df.columns:
        raise ValueError(f"Target column '{normalized_target}' not found for analysis.")

    excluded_columns = [c for c in train_df.columns if to_snake_case(c) in ANALYSIS_EXCLUDED_COLUMNS]
    X = train_df.drop(columns=[normalized_target, *excluded_columns], errors="ignore")
    y_raw = train_df[normalized_target].astype(str)
    label_encoder = LabelEncoder()
    y = pd.Series(label_encoder.fit_transform(y_raw), index=train_df.index)

    if X.empty:
        raise ValueError("No training features left after applying exclusions.")

    return X, y


def build_candidate_models(n_classes: int) -> List[Tuple[str, object]]:
    candidate_models: List[Tuple[str, object]] = [
        (
            "scikit_gradient_boosting",
            GradientBoostingClassifier(
                n_estimators=60,
                learning_rate=0.08,
                max_depth=3,
                random_state=42,
            ),
        ),
    ]

    return candidate_models


def train_and_score_model(X: pd.DataFrame, y: pd.Series, estimator: object) -> Dict[str, float]:
    class_counts = y.value_counts()
    can_stratify = len(class_counts) > 1 and class_counts.min() >= 2

    x_train, x_test, y_train, y_test = train_test_split(
        X,
        y,
        test_size=0.2,
        random_state=42,
        stratify=y if can_stratify else None,
    )

    clf = Pipeline(steps=[("preprocessor", build_preprocessor(X)), ("model", estimator)])
    clf.fit(x_train, y_train)
    preds = clf.predict(x_test)
    return {
        "accuracy": float(accuracy_score(y_test, preds)),
        "weighted_f1": float(f1_score(y_test, preds, average="weighted")),
    }


def calculate_column_f1_scores(raw_df: pd.DataFrame, target_column: str = "churn") -> pd.DataFrame:
    X, y = prepare_training_data(raw_df, target_column=target_column)
    n_classes = int(y.nunique())
    rows: List[Dict[str, object]] = []
    total_features = len(X.columns)

    for model_index, (model_name, estimator) in enumerate(build_candidate_models(n_classes), start=1):
        print(f"Starting model {model_index}: {model_name} with {total_features} columns", flush=True)
        baseline_result = train_and_score_model(X, y, estimator)
        baseline_f1 = float(baseline_result["weighted_f1"])
        print(f"Baseline weighted F1 for {model_name}: {baseline_f1:.4f}", flush=True)

        for feature_index, feature_name in enumerate(X.columns, start=1):
            print(
                f"Evaluating {model_name}: column {feature_index}/{total_features} -> {feature_name}",
                flush=True,
            )
            reduced_X = X.drop(columns=[feature_name], errors="ignore")
            if reduced_X.empty:
                continue

            feature_result = train_and_score_model(reduced_X, y, estimator)
            rows.append(
                {
                    "model": model_name,
                    "feature": feature_name,
                    "baseline_weighted_f1": baseline_f1,
                    "without_feature_weighted_f1": float(feature_result["weighted_f1"]),
                    "weighted_f1_drop": baseline_f1 - float(feature_result["weighted_f1"]),
                }
            )

    return pd.DataFrame(rows).sort_values(
        by=["model", "weighted_f1_drop", "feature"],
        ascending=[True, False, True],
    )


def summarize_columns(analysis_df: pd.DataFrame) -> pd.DataFrame:
    if analysis_df.empty:
        return pd.DataFrame()

    summary_df = (
        analysis_df.groupby("feature", as_index=False)
        .agg(
            avg_without_feature_weighted_f1=("without_feature_weighted_f1", "mean"),
            avg_weighted_f1_drop=("weighted_f1_drop", "mean"),
            max_weighted_f1_drop=("weighted_f1_drop", "max"),
        )
        .assign(
            recommendation=lambda frame: np.where(
                (frame["feature"].isin(ALWAYS_KEEP_COLUMNS))
                | (frame["avg_weighted_f1_drop"] > DEFAULT_FEATURE_F1_DROP_THRESHOLD)
                | (frame["max_weighted_f1_drop"] >= DEFAULT_FEATURE_F1_MAX_KEEP_THRESHOLD),
                "keep",
                "drop",
            )
        )
        .sort_values(by=["avg_weighted_f1_drop", "feature"], ascending=[False, True])
    )
    return summary_df


def save_f1_heatmap(analysis_df: pd.DataFrame, output_path: str) -> None:
    if analysis_df.empty:
        return

    pivot_df = analysis_df.pivot(index="feature", columns="model", values="without_feature_weighted_f1")
    pivot_df = pivot_df.sort_index()

    fig_width = max(8, len(pivot_df.columns) * 2.2)
    fig_height = max(6, len(pivot_df.index) * 0.6)
    fig, ax = plt.subplots(figsize=(fig_width, fig_height))
    image = ax.imshow(pivot_df.values, aspect="auto", cmap="YlGnBu")

    ax.set_xticks(np.arange(len(pivot_df.columns)))
    ax.set_yticks(np.arange(len(pivot_df.index)))
    ax.set_xticklabels(pivot_df.columns, rotation=25, ha="right")
    ax.set_yticklabels(pivot_df.index)
    ax.set_title("Weighted F1 after removing each column")

    for row_index in range(len(pivot_df.index)):
        for col_index in range(len(pivot_df.columns)):
            value = pivot_df.iloc[row_index, col_index]
            ax.text(col_index, row_index, f"{value:.3f}", ha="center", va="center", color="black", fontsize=8)

    cbar = fig.colorbar(image, ax=ax)
    cbar.set_label("Weighted F1")
    fig.tight_layout()
    fig.savefig(output_path, dpi=200, bbox_inches="tight")
    plt.close(fig)


def save_keep_drop_chart(summary_df: pd.DataFrame, output_path: str) -> None:
    if summary_df.empty:
        return

    plot_df = summary_df.sort_values(by=["avg_weighted_f1_drop", "feature"], ascending=[True, True])
    colors = ["#c0392b" if rec == "drop" else "#1f7a4d" for rec in plot_df["recommendation"]]

    fig_height = max(5, len(plot_df) * 0.5)
    fig, ax = plt.subplots(figsize=(12, fig_height))
    bars = ax.barh(plot_df["feature"], plot_df["avg_weighted_f1_drop"], color=colors)
    ax.set_xlabel("Average weighted F1 drop")
    ax.set_ylabel("Column")
    ax.set_title("Telecom-friendly keep/drop based on weighted F1 impact")
    ax.axvline(DEFAULT_FEATURE_F1_DROP_THRESHOLD, color="#444444", linestyle="--", linewidth=1)
    ax.text(
        DEFAULT_FEATURE_F1_DROP_THRESHOLD,
        -0.8,
        f"threshold = {DEFAULT_FEATURE_F1_DROP_THRESHOLD:.4f}",
        fontsize=9,
        color="#444444",
        ha="left",
        va="center",
    )

    for bar, (_, row) in zip(bars, plot_df.iterrows()):
        label = f"{row['recommendation']} (avg F1={row['avg_without_feature_weighted_f1']:.4f})"
        ax.text(bar.get_width() + 0.0005, bar.get_y() + bar.get_height() / 2, label, va="center", fontsize=8)

    rule_lines = [
        "Rule used in this chart:",
        f"Keep if avg_weighted_f1_drop > {DEFAULT_FEATURE_F1_DROP_THRESHOLD:.4f}",
        f"or max_weighted_f1_drop >= {DEFAULT_FEATURE_F1_MAX_KEEP_THRESHOLD:.4f}",
        f"Always keep: {', '.join(sorted(ALWAYS_KEEP_COLUMNS))}",
        "Green = keep, Red = drop",
    ]
    ax.text(
        1.02,
        0.98,
        "\n".join(rule_lines),
        transform=ax.transAxes,
        fontsize=9,
        va="top",
        ha="left",
        bbox={"boxstyle": "round,pad=0.4", "facecolor": "#f4f4f4", "edgecolor": "#b0b0b0"},
    )

    fig.tight_layout()
    fig.savefig(output_path, dpi=200, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    telco_df = read_tabular_file(WORKSPACE_TELCO_CSV_PATH)
    print(f"Standalone analysis excludes: {', '.join(sorted(ANALYSIS_EXCLUDED_COLUMNS))}", flush=True)
    analysis_df = calculate_column_f1_scores(telco_df, target_column="churn")
    summary_df = summarize_columns(analysis_df)

    analysis_df.to_csv(DEFAULT_ANALYSIS_CSV_PATH, index=False)
    summary_df.to_csv(DEFAULT_ANALYSIS_SUMMARY_PATH, index=False)
    save_f1_heatmap(analysis_df, DEFAULT_ANALYSIS_HEATMAP_PATH)
    save_keep_drop_chart(summary_df, DEFAULT_KEEP_DROP_CHART_PATH)

    print(f"Workspace Telco CSV used: {WORKSPACE_TELCO_CSV_PATH}")
    print("Models used: scikit_gradient_boosting")
    print(f"Detailed F1 analysis saved to: {DEFAULT_ANALYSIS_CSV_PATH}")
    print(f"Column summary saved to: {DEFAULT_ANALYSIS_SUMMARY_PATH}")
    print(f"Graphical output saved to: {DEFAULT_ANALYSIS_HEATMAP_PATH}")
    print(f"Keep/drop chart saved to: {DEFAULT_KEEP_DROP_CHART_PATH}")
    print(f"Always-keep columns: {', '.join(sorted(ALWAYS_KEEP_COLUMNS))}")
    print(
        "Stricter single-model keep rule: keep if avg_weighted_f1_drop > "
        f"{DEFAULT_FEATURE_F1_DROP_THRESHOLD:.4f} or max_weighted_f1_drop >= {DEFAULT_FEATURE_F1_MAX_KEEP_THRESHOLD:.4f}"
    )

    if not summary_df.empty:
        print("\nKeep/drop summary for all feature columns in the raw CSV")
        print(summary_df.to_string(index=False))


if __name__ == "__main__":
    main()