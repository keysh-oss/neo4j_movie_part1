import json
import os
import tempfile

import pandas as pd

from run_pipeline import (
    clean_dataframe,
    generate_feature_graph,
    predict_with_model,
    train_models,
    to_snake_case,
)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        train_data = pd.DataFrame(
            [
                {"customerid": "C1", "gender": "Female", "tenure": 5, "monthlycharges": 70.5, "multiplelines": "No phone service", "onlinesecurity": "No internet service", "onlinebackup": "Yes", "deviceprotection": "No", "techsupport": "No", "streamingtv": "Yes", "streamingmovies": "No", "churn": "Yes"},
                {"customerid": "C2", "gender": "Male", "tenure": 28, "monthlycharges": 55.1, "multiplelines": "Yes", "onlinesecurity": "Yes", "onlinebackup": "No", "deviceprotection": "Yes", "techsupport": "No", "streamingtv": "No", "streamingmovies": "No", "churn": "No"},
                {"customerid": "C3", "gender": "Female", "tenure": 11, "monthlycharges": 99.9, "multiplelines": "No", "onlinesecurity": "No", "onlinebackup": "No", "deviceprotection": "No", "techsupport": "Yes", "streamingtv": "Yes", "streamingmovies": "Yes", "churn": "Yes"},
                {"customerid": "C4", "gender": "Male", "tenure": 40, "monthlycharges": 40.0, "multiplelines": "No", "onlinesecurity": "Yes", "onlinebackup": "Yes", "deviceprotection": "Yes", "techsupport": "Yes", "streamingtv": "No", "streamingmovies": "No", "churn": "No"},
                {"customerid": "C5", "gender": "Female", "tenure": 2, "monthlycharges": 88.2, "multiplelines": "No", "onlinesecurity": "No", "onlinebackup": "No", "deviceprotection": "No", "techsupport": "No", "streamingtv": "Yes", "streamingmovies": "Yes", "churn": "Yes"},
                {"customerid": "C6", "gender": "Male", "tenure": 60, "monthlycharges": 35.3, "multiplelines": "Yes", "onlinesecurity": "Yes", "onlinebackup": "Yes", "deviceprotection": "Yes", "techsupport": "Yes", "streamingtv": "No", "streamingmovies": "No", "churn": "No"},
            ]
        )

        real_data = pd.DataFrame(
            [
                {"customerid": "R1", "gender": "Female", "tenure": 7, "monthlycharges": 77.0, "multiplelines": "No phone service", "onlinesecurity": "No internet service", "onlinebackup": "Yes", "deviceprotection": "No", "techsupport": "No", "streamingtv": "Yes", "streamingmovies": "No", "churn": "Yes"},
                {"customerid": "R2", "gender": "Male", "tenure": 34, "monthlycharges": 45.5, "multiplelines": "Yes", "onlinesecurity": "Yes", "onlinebackup": "Yes", "deviceprotection": "Yes", "techsupport": "Yes", "streamingtv": "No", "streamingmovies": "No", "churn": "No"},
            ]
        )

        target = "churn"
        clean_train, report = clean_dataframe(train_data, target)
        assert len(clean_train) >= 2, "Expected at least 2 clean rows"

        best_model, all_scores = train_models(clean_train, to_snake_case(target))
        assert best_model is not None
        assert len(all_scores) >= 2

        clean_real, _ = clean_dataframe(real_data, target)
        predictions = predict_with_model(best_model.model, clean_real, to_snake_case(target))
        assert "predicted_target" in predictions.columns

        graph_path = os.path.join(tmp, "feature_graph.png")
        generate_feature_graph(clean_train, graph_path)
        assert os.path.exists(graph_path), "Graph image was not created"

        print(
            json.dumps(
                {
                    "clean_rows": len(clean_train),
                    "models_tested": len(all_scores),
                    "prediction_rows": len(predictions),
                    "graph_path": graph_path,
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
