from __future__ import annotations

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
        dataset = pd.read_csv(self.default_data_path)
        dataset = self._normalize_columns(dataset)
        dataset = self._rename_first_match(dataset, "student_id", ["student_id", "id", "roll_no", "rollno", "student"])
        dataset = self._rename_first_match(dataset, "attendance", ["attendance", "attendance_percent", "attendance_percentage", "att_pct"])
        dataset = self._rename_first_match(dataset, "marks", ["marks", "score", "grade", "final_marks"])
        dataset = self._rename_first_match(dataset, "fee_status", ["fee_status", "fees", "fees_status", "payment_status", "fee"])
        dataset = self._rename_first_match(dataset, "dropout", ["dropout", "target", "label"])

        dataset["attendance"] = self._clean_numeric_series(dataset["attendance"])
        dataset["marks"] = self._clean_numeric_series(dataset["marks"])
        dataset["fee_status"] = self._normalize_fee_status(dataset["fee_status"])
        dataset["dropout"] = pd.to_numeric(dataset["dropout"], errors="coerce").fillna(0).astype(int).clip(lower=0, upper=1)
        dataset["student_id"] = dataset["student_id"].astype(str).str.strip()

        self.training_dataset = dataset
        if self.inference_dataset is None:
            self.inference_dataset = dataset.copy()
        return dataset

    def train(self) -> Dict[str, int]:
        if self.training_dataset is None:
            self.load_dataset()
        assert self.training_dataset is not None
        data = self.training_dataset.copy()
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

        probability = float(self.model.predict_proba(input_frame)[0][1])  # type: ignore[union-attr]
        risk_level = self._risk_level_from_probability(probability)
        return PredictionResult(risk_level=risk_level, risk_probability=round(probability, 4))

    def students_with_predictions(self) -> List[Dict]:
        self._ensure_trained()
        if self.inference_dataset is None:
            self.load_dataset()
        assert self.inference_dataset is not None

        features = self.inference_dataset[self.feature_columns].copy()
        probabilities = self.model.predict_proba(features)[:, 1]  # type: ignore[union-attr]

        students: List[Dict] = []
        for idx, row in self.inference_dataset.iterrows():
            probability = float(probabilities[idx])
            has_actual = self.target_column in self.inference_dataset.columns
            students.append(
                {
                    "student_id": row["student_id"],
                    "attendance": float(row["attendance"]),
                    "marks": float(row["marks"]),
                    "fee_status": row["fee_status"],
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
            # If marks column is still missing, derive from subject-wise columns when present.
            if "marks" not in normalized.columns:
                subject_cols = [col for col in ["maths", "science", "english"] if col in normalized.columns]
                if subject_cols:
                    for col in subject_cols:
                        normalized[col] = pd.to_numeric(normalized[col], errors="coerce")
                    normalized["marks"] = normalized[subject_cols].mean(axis=1, skipna=True)
                elif "total_marks" in normalized.columns:
                    normalized["marks"] = pd.to_numeric(normalized["total_marks"], errors="coerce") / 3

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

        normalized = self._rename_first_match(normalized, "dropout", ["dropout", "target", "label"])

        needed = ["student_id", required_field]
        if "dropout" in normalized.columns:
            needed.append("dropout")

        missing = [col for col in ["student_id", required_field] if col not in normalized.columns]
        if missing:
            raise ValueError(f"Missing required columns in uploaded file: {', '.join(missing)}")

        reduced = normalized[needed].copy()
        reduced["student_id"] = reduced["student_id"].astype(str).str.strip()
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

        columns_to_keep = ["student_id", "attendance", "marks", "fee_status"]
        if "dropout" in merged.columns:
            columns_to_keep.append("dropout")
        merged = merged[columns_to_keep]

        self.inference_dataset = merged.copy()

        if "dropout" in merged.columns and merged["dropout"].nunique() > 1:
            self.training_dataset = merged.copy()
            training_source = "uploaded"
        else:
            self.training_dataset = self.load_dataset()
            training_source = "default"

        self.model = None
        train_stats = self.train()
        merged.to_csv(self.merged_upload_path, index=False)

        summary = {
            "merged_rows": len(merged),
            "training_source": training_source,
            "train_stats": train_stats,
        }
        self.last_upload_summary = summary
        return summary
