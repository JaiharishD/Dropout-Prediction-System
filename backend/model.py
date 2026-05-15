from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List

import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder


@dataclass
class PredictionResult:
    risk_level: str
    risk_probability: float


class DropoutPredictor:
    def __init__(self, default_data_path: Path) -> None:
        self.default_data_path = default_data_path
        self.merged_upload_path = default_data_path.parent / "merged_uploaded_data.csv"
        self.model: Pipeline | None = None
        self.training_dataset: pd.DataFrame | None = None
        self.inference_dataset: pd.DataFrame | None = None
        self.feature_columns = ["attendance", "marks", "fee_status"]
        self.target_column = "dropout"
        self.last_upload_summary: Dict | None = None

    @staticmethod
    def _normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
        normalized = df.copy()
        normalized.columns = [str(col).strip().lower() for col in normalized.columns]
        return normalized

    @staticmethod
    def _rename_first_match(df: pd.DataFrame, canonical: str, aliases: List[str]) -> pd.DataFrame:
        for alias in aliases:
            if alias in df.columns:
                return df.rename(columns={alias: canonical})
        return df

    @staticmethod
    def _clean_numeric_series(series: pd.Series) -> pd.Series:
        cleaned = pd.to_numeric(series, errors="coerce")
        median_value = cleaned.median()
        if pd.isna(median_value):
            median_value = 0.0
        cleaned = cleaned.fillna(median_value).clip(lower=0, upper=100)
        return cleaned

    @staticmethod
    def _normalize_fee_status(series: pd.Series) -> pd.Series:
        mapped = (
            series.astype(str)
            .str.strip()
            .str.lower()
            .replace(
                {
                    "complete": "paid",
                    "cleared": "paid",
                    "clear": "paid",
                    "due": "pending",
                    "not paid": "overdue",
                    "late": "overdue",
                    "unpaid": "overdue",
                }
            )
        )
        allowed = {"paid", "pending", "overdue"}
        return mapped.apply(lambda value: value if value in allowed else "pending")

    def load_dataset(self) -> pd.DataFrame:
        source_path = self.merged_upload_path
        dataset = pd.read_csv(source_path) if source_path.exists() else pd.DataFrame()
        if dataset.empty:
            dataset = pd.DataFrame(columns=["student_id", "name", "attendance", "marks", "fee_status", "dropout"])
        dataset = self._normalize_columns(dataset)
        dataset = self._rename_first_match(dataset, "student_id", ["student_id", "id", "roll_no", "rollno", "student"])
        dataset = self._rename_first_match(dataset, "name", ["name", "student_name", "full_name"])
        dataset = self._rename_first_match(dataset, "attendance", ["attendance", "attendance_percent", "attendance_percentage", "att_pct"])
        dataset = self._rename_first_match(dataset, "marks", ["marks", "score", "grade", "final_marks"])
        dataset = self._rename_first_match(dataset, "fee_status", ["fee_status", "fees", "fees_status", "payment_status", "fee"])
        dataset = self._rename_first_match(dataset, "dropout", ["dropout", "target", "label"])
        if "dropout" not in dataset.columns:
            dataset["dropout"] = 0

        dataset["attendance"] = self._clean_numeric_series(dataset["attendance"])
        dataset["marks"] = self._clean_numeric_series(dataset["marks"])
        dataset["fee_status"] = self._normalize_fee_status(dataset["fee_status"])
        dataset["dropout"] = pd.to_numeric(dataset["dropout"], errors="coerce").fillna(0).astype(int).clip(lower=0, upper=1)
        dataset["student_id"] = dataset["student_id"].astype(str).str.strip()
        if "name" not in dataset.columns:
            dataset["name"] = dataset["student_id"].apply(lambda sid: f"Student {sid}")
        dataset["name"] = dataset["name"].fillna("").astype(str).str.strip()
        dataset.loc[dataset["name"] == "", "name"] = dataset.loc[dataset["name"] == "", "student_id"].apply(
            lambda sid: f"Student {sid}"
        )

        self.training_dataset = dataset
        if self.inference_dataset is None:
            self.inference_dataset = dataset.copy()
        return dataset

    def load_students_from_records(self, records: List[Dict]) -> None:
        if not records:
            return
        dataset = pd.DataFrame(records)
        dataset = self._normalize_columns(dataset)
        for column in ["student_id", "attendance", "marks", "fee_status"]:
            if column not in dataset.columns:
                return
        if "name" not in dataset.columns:
            dataset["name"] = dataset["student_id"].apply(lambda sid: f"Student {sid}")
        dataset["attendance"] = self._clean_numeric_series(dataset["attendance"])
        dataset["marks"] = self._clean_numeric_series(dataset["marks"])
        dataset["fee_status"] = self._normalize_fee_status(dataset["fee_status"])
        if "dropout" not in dataset.columns:
            heuristic_dropout = (
                (dataset["attendance"] < 75).astype(int)
                + (dataset["marks"] < 60).astype(int)
                + dataset["fee_status"].eq("overdue").astype(int)
            )
            heuristic_labels = (heuristic_dropout >= 2).astype(int)
            if "actual_dropout" in dataset.columns:
                actual_dropout = pd.to_numeric(dataset["actual_dropout"], errors="coerce")
                # Supabase stores uploaded, unlabeled students with actual_dropout as null.
                # Treat all-null or single-class labels as unavailable so restart training
                # does not collapse every prediction to Low.
                if actual_dropout.notna().any() and actual_dropout.dropna().nunique() > 1:
                    dataset["dropout"] = actual_dropout.fillna(heuristic_labels)
                else:
                    dataset["dropout"] = heuristic_labels
            else:
                dataset["dropout"] = heuristic_labels
        dataset["dropout"] = pd.to_numeric(dataset["dropout"], errors="coerce").fillna(0).astype(int).clip(lower=0, upper=1)
        dataset["student_id"] = dataset["student_id"].astype(str).str.strip()
        dataset["name"] = dataset["name"].fillna("").astype(str).str.strip()
        dataset.loc[dataset["name"] == "", "name"] = dataset.loc[dataset["name"] == "", "student_id"].apply(
            lambda sid: f"Student {sid}"
        )
        self.inference_dataset = dataset.copy()
        self.training_dataset = dataset.copy()
        self.model = None

    def train(self) -> Dict[str, int]:
        if self.training_dataset is None:
            self.load_dataset()
        assert self.training_dataset is not None
        data = self.training_dataset.copy()
        if len(data) == 0:
            self.model = None
            return {"rows": 0, "dropout_cases": 0, "non_dropout_cases": 0}
        X = data[self.feature_columns]
        y = data[self.target_column]

        preprocessor = ColumnTransformer(
            transformers=[
                ("num", "passthrough", ["attendance", "marks"]),
                ("cat", OneHotEncoder(handle_unknown="ignore"), ["fee_status"]),
            ]
        )

        classifier = RandomForestClassifier(
            n_estimators=200,
            random_state=42,
            max_depth=6,
            min_samples_leaf=2,
        )

        self.model = Pipeline(
            steps=[
                ("preprocessor", preprocessor),
                ("classifier", classifier),
            ]
        )
        self.model.fit(X, y)

        return {
            "rows": len(data),
            "dropout_cases": int(y.sum()),
            "non_dropout_cases": int((y == 0).sum()),
        }

    @staticmethod
    def _risk_level_from_probability(probability: float) -> str:
        if probability >= 0.66:
            return "High"
        if probability >= 0.33:
            return "Medium"
        return "Low"

    def _ensure_trained(self) -> None:
        if self.model is None:
            self.train()

    def _predict_dropout_probabilities(self, features: pd.DataFrame) -> List[float]:
        if self.model is None:
            return [0.0] * len(features)
        classifier = self.model.named_steps["classifier"]  # type: ignore[index]
        classes = list(getattr(classifier, "classes_", []))
        probs = self.model.predict_proba(features)  # type: ignore[union-attr]
        if len(classes) == 2 and 1 in classes:
            index = classes.index(1)
            return [float(value) for value in probs[:, index]]
        if len(classes) == 1:
            return [1.0 if classes[0] == 1 else 0.0] * len(features)
        return [float(row[-1]) for row in probs]

    def predict(self, attendance: float, marks: float, fee_status: str) -> PredictionResult:
        self._ensure_trained()
        input_frame = pd.DataFrame(
            [
                {
                    "attendance": attendance,
                    "marks": marks,
                    "fee_status": fee_status.lower().strip(),
                }
            ]
        )

        probability = float(self._predict_dropout_probabilities(input_frame)[0])
        risk_level = self._risk_level_from_probability(probability)
        return PredictionResult(risk_level=risk_level, risk_probability=round(probability, 4))

    def students_with_predictions(self) -> List[Dict]:
        self._ensure_trained()
        if self.model is None:
            return []
        if self.inference_dataset is None:
            self.load_dataset()
        assert self.inference_dataset is not None

        features = self.inference_dataset[self.feature_columns].copy()
        probabilities = self._predict_dropout_probabilities(features)

        students: List[Dict] = []
        for idx, row in self.inference_dataset.iterrows():
            probability = float(probabilities[idx])
            has_actual = self.target_column in self.inference_dataset.columns
            students.append(
                {
                    "student_id": row["student_id"],
                    "name": row.get("name", f"Student {row['student_id']}"),
                    "attendance": float(row["attendance"]),
                    "marks": float(row["marks"]),
                    "fee_status": row["fee_status"],
                    "parent_phone": row.get("parent_phone"),
                    "student_phone": row.get("student_phone"),
                    "actual_dropout": int(row["dropout"]) if has_actual else None,
                    "risk_probability": round(probability, 4),
                    "risk_level": self._risk_level_from_probability(probability),
                }
            )
        return students

    def risk_distribution(self) -> Dict[str, int]:
        students = self.students_with_predictions()
        distribution = {"Low": 0, "Medium": 0, "High": 0}
        for student in students:
            distribution[student["risk_level"]] += 1
        return distribution

    def _standardize_input_df(self, df: pd.DataFrame, required_field: str) -> pd.DataFrame:
        normalized = self._normalize_columns(df)
        normalized = self._rename_first_match(normalized, "student_id", ["student_id", "id", "roll_no", "rollno", "student"])
        normalized = self._rename_first_match(normalized, "name", ["name", "student_name", "full_name"])

        if required_field == "attendance":
            normalized = self._rename_first_match(
                normalized,
                "attendance",
                ["attendance", "attendance_percent", "attendance_percentage", "att_pct"],
            )
        elif required_field == "marks":
            normalized = self._rename_first_match(
                normalized,
                "marks",
                ["marks", "score", "grade", "final_marks", "total_marks"],
            )
            subject_cols = [col for col in ["maths", "science", "english"] if col in normalized.columns]
            subject_marks = None
            if subject_cols:
                for col in subject_cols:
                    normalized[col] = pd.to_numeric(normalized[col], errors="coerce")
                subject_marks = normalized[subject_cols].mean(axis=1, skipna=True)

            # Prefer subject-wise marks when a present Total_Marks column is blank or sparse.
            if "marks" not in normalized.columns:
                if subject_marks is not None:
                    normalized["marks"] = subject_marks
                elif "total_marks" in normalized.columns:
                    normalized["marks"] = pd.to_numeric(normalized["total_marks"], errors="coerce") / 3
            elif subject_marks is not None:
                marks_series = pd.to_numeric(normalized["marks"], errors="coerce")
                if marks_series.notna().mean() < 0.5:
                    normalized["marks"] = subject_marks
                else:
                    normalized["marks"] = marks_series.fillna(subject_marks)

            if "marks" in normalized.columns:
                marks_series = pd.to_numeric(normalized["marks"], errors="coerce")
                # If source is likely total out of 300, scale down to 100.
                if marks_series.dropna().gt(100).mean() > 0.5:
                    marks_series = marks_series / 3
                normalized["marks"] = marks_series
        elif required_field == "fee_status":
            normalized = self._rename_first_match(
                normalized,
                "fee_status",
                ["fee_status", "fees", "fees_status", "payment_status", "fee"],
            )
            normalized = self._rename_first_match(
                normalized,
                "parent_phone",
                ["parent_phone", "parent_mobile", "parent_number", "guardian_phone", "phone"],
            )
            normalized = self._rename_first_match(
                normalized,
                "student_phone",
                ["student_phone", "student_mobile", "mobile", "student_number"],
            )

        normalized = self._rename_first_match(normalized, "dropout", ["dropout", "target", "label"])

        needed = ["student_id", required_field]
        if "name" in normalized.columns:
            needed.append("name")
        if "parent_phone" in normalized.columns:
            needed.append("parent_phone")
        if "student_phone" in normalized.columns:
            needed.append("student_phone")
        if "dropout" in normalized.columns:
            needed.append("dropout")

        missing = [col for col in ["student_id", required_field] if col not in normalized.columns]
        if missing:
            raise ValueError(f"Missing required columns in uploaded file: {', '.join(missing)}")

        reduced = normalized[needed].copy()
        reduced["student_id"] = reduced["student_id"].astype(str).str.strip()
        if "name" in reduced.columns:
            reduced["name"] = reduced["name"].fillna("").astype(str).str.strip()
        reduced = reduced[reduced["student_id"] != ""]
        reduced = reduced.drop_duplicates(subset=["student_id"], keep="last")
        return reduced

    def process_uploaded_data(
        self,
        attendance_df: pd.DataFrame,
        marks_df: pd.DataFrame,
        fees_df: pd.DataFrame,
    ) -> Dict:
        attendance = self._standardize_input_df(attendance_df, "attendance")
        marks = self._standardize_input_df(marks_df, "marks")
        fees = self._standardize_input_df(fees_df, "fee_status")

        merged = attendance.merge(marks, on="student_id", how="outer", suffixes=("_att", "_marks"))
        merged = merged.merge(fees, on="student_id", how="outer")
        if "name_att" in merged.columns:
            merged["name"] = merged["name_att"]
        if "name_marks" in merged.columns:
            merged["name"] = merged["name"].fillna(merged["name_marks"]) if "name" in merged.columns else merged["name_marks"]
        if "name" not in merged.columns and "name_x" in merged.columns:
            merged["name"] = merged["name_x"]
        if "name_y" in merged.columns:
            merged["name"] = merged["name"].fillna(merged["name_y"]) if "name" in merged.columns else merged["name_y"]

        dropout_candidates = [col for col in merged.columns if col.startswith("dropout")]
        if dropout_candidates:
            merged["dropout"] = (
                pd.to_numeric(merged[dropout_candidates[0]], errors="coerce")
                .fillna(0)
                .astype(int)
                .clip(lower=0, upper=1)
            )

        merged["attendance"] = self._clean_numeric_series(merged["attendance"])
        merged["marks"] = self._clean_numeric_series(merged["marks"])
        merged["fee_status"] = self._normalize_fee_status(merged["fee_status"])
        merged = merged.dropna(subset=["student_id"])
        merged = merged.drop_duplicates(subset=["student_id"], keep="last")
        if "name" not in merged.columns:
            merged["name"] = merged["student_id"].apply(lambda sid: f"Student {sid}")
        merged["name"] = merged["name"].fillna("").astype(str).str.strip()
        merged.loc[merged["name"] == "", "name"] = merged.loc[merged["name"] == "", "student_id"].apply(
            lambda sid: f"Student {sid}"
        )

        if "parent_phone" not in merged.columns:
            merged["parent_phone"] = None
        if "student_phone" not in merged.columns:
            merged["student_phone"] = None
        columns_to_keep = ["student_id", "name", "attendance", "marks", "fee_status", "parent_phone", "student_phone"]
        if "dropout" in merged.columns:
            columns_to_keep.append("dropout")
        merged = merged[columns_to_keep]

        self.inference_dataset = merged.copy()

        if "dropout" in merged.columns and merged["dropout"].nunique() > 1:
            self.training_dataset = merged.copy()
            training_source = "uploaded"
        else:
            heuristic_dropout = (
                ((merged["attendance"] < 75).astype(int))
                + ((merged["marks"] < 60).astype(int))
                + (merged["fee_status"].eq("overdue").astype(int))
            )
            merged["dropout"] = (heuristic_dropout >= 2).astype(int)
            self.training_dataset = merged.copy()
            training_source = "uploaded_heuristic"

        self.model = None
        train_stats = self.train()
        if not (os.getenv("SUPABASE_URL") and os.getenv("SUPABASE_SERVICE_ROLE_KEY")):
            merged.to_csv(self.merged_upload_path, index=False)

        summary = {
            "merged_rows": len(merged),
            "training_source": training_source,
            "train_stats": train_stats,
        }
        self.last_upload_summary = summary
        return summary

    def preview_uploaded_data(
        self,
        attendance_df: pd.DataFrame,
        marks_df: pd.DataFrame,
        fees_df: pd.DataFrame,
    ) -> List[Dict]:
        original_inference = self.inference_dataset.copy() if self.inference_dataset is not None else None
        original_training = self.training_dataset.copy() if self.training_dataset is not None else None
        original_model = self.model
        original_summary = self.last_upload_summary.copy() if self.last_upload_summary is not None else None

        attendance = self._standardize_input_df(attendance_df, "attendance")
        marks = self._standardize_input_df(marks_df, "marks")
        fees = self._standardize_input_df(fees_df, "fee_status")
        merged = attendance.merge(marks, on="student_id", how="outer", suffixes=("_att", "_marks"))
        merged = merged.merge(fees, on="student_id", how="outer")

        if "name_att" in merged.columns:
            merged["name"] = merged["name_att"]
        if "name_marks" in merged.columns:
            merged["name"] = merged["name"].fillna(merged["name_marks"]) if "name" in merged.columns else merged["name_marks"]
        if "name" not in merged.columns and "name_x" in merged.columns:
            merged["name"] = merged["name_x"]
        if "name_y" in merged.columns:
            merged["name"] = merged["name"].fillna(merged["name_y"]) if "name" in merged.columns else merged["name_y"]

        merged["attendance"] = self._clean_numeric_series(merged["attendance"])
        merged["marks"] = self._clean_numeric_series(merged["marks"])
        merged["fee_status"] = self._normalize_fee_status(merged["fee_status"])
        merged = merged.dropna(subset=["student_id"]).drop_duplicates(subset=["student_id"], keep="last")
        if "name" not in merged.columns:
            merged["name"] = merged["student_id"].apply(lambda sid: f"Student {sid}")
        merged["name"] = merged["name"].fillna("").astype(str).str.strip()
        merged.loc[merged["name"] == "", "name"] = merged.loc[merged["name"] == "", "student_id"].apply(lambda sid: f"Student {sid}")

        self._ensure_trained()
        features = merged[self.feature_columns].copy()
        probabilities = self._predict_dropout_probabilities(features)

        preview: List[Dict] = []
        for idx, row in merged.iterrows():
            probability = float(probabilities[idx])
            preview.append(
                {
                    "student_id": row["student_id"],
                    "name": row["name"],
                    "attendance": float(row["attendance"]),
                    "marks": float(row["marks"]),
                    "fee_status": row["fee_status"],
                    "parent_phone": row.get("parent_phone"),
                    "student_phone": row.get("student_phone"),
                    "risk_probability": round(probability, 4),
                    "risk_level": self._risk_level_from_probability(probability),
                }
            )

        self.inference_dataset = original_inference
        self.training_dataset = original_training
        self.model = original_model
        self.last_upload_summary = original_summary
        return preview
