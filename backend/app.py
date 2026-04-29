from __future__ import annotations

from pathlib import Path

import pandas as pd
from flask import Flask, jsonify, request, send_from_directory

try:
    from .model import DropoutPredictor
except ImportError:
    from model import DropoutPredictor

BASE_DIR = Path(__file__).resolve().parent
FRONTEND_DIR = BASE_DIR.parent / "frontend"
DATA_PATH = BASE_DIR / "data" / "student_data.csv"
DEMO_UPLOAD_DIR = BASE_DIR / "data" / "demo_upload"

app = Flask(__name__, static_folder=str(FRONTEND_DIR), static_url_path="")
predictor = DropoutPredictor(DATA_PATH)


def _error(message: str, status_code: int = 400):
    return jsonify({"success": False, "message": message}), status_code


@app.route("/")
def index():
    return send_from_directory(FRONTEND_DIR, "index.html")


@app.get("/demo-files/<filename>")
def download_demo_file(filename: str):
    return send_from_directory(DEMO_UPLOAD_DIR, filename, as_attachment=True)


@app.get("/api/health")
def health():
    return jsonify({"success": True, "message": "Dropout prediction service is running"})


@app.post("/api/train")
def train_model():
    try:
        stats = predictor.train()
        return jsonify({"success": True, "message": "Model trained successfully", "stats": stats})
    except Exception as exc:
        return _error(f"Failed to train model: {exc}", 500)


@app.post("/api/upload-datasets")
def upload_datasets():
    required = {
        "attendance_file": "attendance CSV",
        "marks_file": "marks CSV",
        "fees_file": "fees CSV",
    }

    missing = [label for key, label in required.items() if key not in request.files]
    if missing:
        return _error(f"Missing uploads: {', '.join(missing)}")

    try:
        attendance_file = request.files["attendance_file"]
        marks_file = request.files["marks_file"]
        fees_file = request.files["fees_file"]

        attendance_df = pd.read_csv(attendance_file)
        marks_df = pd.read_csv(marks_file)
        fees_df = pd.read_csv(fees_file)

        summary = predictor.process_uploaded_data(attendance_df, marks_df, fees_df)
        return jsonify(
            {
                "success": True,
                "message": "Files uploaded and processed successfully.",
                "summary": summary,
            }
        )
    except Exception as exc:
        return _error(f"Failed to process uploaded datasets: {exc}", 500)


@app.post("/api/predict")
def predict():
    payload = request.get_json(silent=True) or {}
    required_fields = ["attendance", "marks", "fee_status"]
    missing = [field for field in required_fields if field not in payload]
    if missing:
        return _error(f"Missing fields: {', '.join(missing)}")

    try:
        attendance = float(payload["attendance"])
        marks = float(payload["marks"])
        fee_status = str(payload["fee_status"])
    except ValueError:
        return _error("Attendance and marks should be numeric values.")

    if not (0 <= attendance <= 100 and 0 <= marks <= 100):
        return _error("Attendance and marks must be between 0 and 100.")
    if fee_status.lower().strip() not in {"paid", "pending", "overdue"}:
        return _error("Fee status must be one of: paid, pending, overdue.")

    try:
        result = predictor.predict(attendance, marks, fee_status)
    except Exception as exc:
        return _error(f"Prediction failed: {exc}", 500)

    return jsonify(
        {
            "success": True,
            "prediction": {
                "risk_level": result.risk_level,
                "risk_probability": result.risk_probability,
            },
        }
    )


@app.get("/api/students")
def students():
    try:
        data = predictor.students_with_predictions()
        return jsonify({"success": True, "students": data})
    except Exception as exc:
        return _error(f"Unable to load students: {exc}", 500)


@app.get("/api/risk-distribution")
def risk_distribution():
    try:
        distribution = predictor.risk_distribution()
        return jsonify({"success": True, "distribution": distribution})
    except Exception as exc:
        return _error(f"Unable to build distribution: {exc}", 500)


@app.get("/api/upload-status")
def upload_status():
    return jsonify({"success": True, "summary": predictor.last_upload_summary})


if __name__ == "__main__":
    predictor.train()
    app.run(debug=True)
