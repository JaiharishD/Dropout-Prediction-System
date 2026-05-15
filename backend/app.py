from __future__ import annotations

import os
import json
from functools import wraps
from pathlib import Path

import pandas as pd
from flask import Flask, jsonify, redirect, request, send_from_directory, session
from dotenv import load_dotenv

try:
    from .auth import AuthStore
    from .model import DropoutPredictor
    from .supabase_sync import SupabaseSync
    from .workflow import CASE_STATUSES, WorkflowStore
except ImportError:
    from auth import AuthStore
    from model import DropoutPredictor
    from supabase_sync import SupabaseSync
    from workflow import CASE_STATUSES, WorkflowStore

BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
FRONTEND_DIR = BASE_DIR.parent / "frontend"
DATA_PATH = BASE_DIR / "data" / "student_data.csv"
DB_PATH = BASE_DIR / "data" / "dropout_workflow.db"

load_dotenv(PROJECT_DIR / ".env")
load_dotenv(BASE_DIR / ".env", override=True)

app = Flask(__name__, static_folder=str(FRONTEND_DIR), static_url_path="")
app.secret_key = os.getenv("FLASK_SECRET_KEY", "dev-secret-change-me")

predictor = DropoutPredictor(DATA_PATH)
workflow_store = WorkflowStore(DB_PATH)
auth_store = AuthStore(DB_PATH)
supabase_sync = SupabaseSync()
if not auth_store.supabase.enabled:
    workflow_store.supabase.enabled = False
    supabase_sync.enabled = False


def _load_supabase_students_if_available() -> None:
    if not supabase_sync.enabled:
        return
    students = supabase_sync.fetch_students(strict=False)
    if students:
        predictor.load_students_from_records(students)


_load_supabase_students_if_available()


def _error(message: str, status_code: int = 400):
    return _json_response({"success": False, "message": message}, status_code)


def _json_response(payload: dict, status_code: int = 200):
    safe_payload = SupabaseSync._json_safe(payload)
    return app.response_class(
        json.dumps(safe_payload, allow_nan=False),
        status=status_code,
        mimetype="application/json",
    )


def _current_user():
    cached_user = session.get("user")
    if isinstance(cached_user, dict) and cached_user.get("id") is not None:
        return cached_user
    user_id = session.get("user_id")
    if user_id is None:
        return None
    # Supabase user ids can be UUID/text; SQLite ids are integers.
    try:
        user = auth_store.get_user(user_id)
    except Exception:
        user = None
    if user is None:
        # Clear stale/invalid session so UI returns to login instead of 500.
        session.pop("user_id", None)
    return user


def _current_mentor():
    user = _current_user()
    if user is None or user["role"] != "mentor":
        return None
    return workflow_store.get_mentor_by_user_email(user["email"])


def _require_case_access(case_id: int):
    user = _current_user()
    if user is None:
        return _error("Authentication required.", 401)
    if user["role"] == "admin":
        return None
    mentor = _current_mentor()
    if mentor is None:
        return _error("Mentor profile not found.", 403)
    case = workflow_store.get_case(case_id)
    if case.get("mentor_id") != mentor["id"]:
        return _error("You can only access cases assigned to you.", 403)
    return None


def login_required_api(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if _current_user() is None:
            return _error("Authentication required.", 401)
        return fn(*args, **kwargs)

    return wrapper


def role_required_api(*roles):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = _current_user()
            if user is None:
                return _error("Authentication required.", 401)
            if user["role"] not in roles:
                return _error("You are not authorized for this action.", 403)
            return fn(*args, **kwargs)

        return wrapper

    return decorator


@app.route("/")
def root():
    if _current_user() is None:
        return send_from_directory(FRONTEND_DIR, "login.html")
    return send_from_directory(FRONTEND_DIR, "app.html")


@app.route("/login")
def login_page():
    if _current_user() is not None:
        return send_from_directory(FRONTEND_DIR, "app.html")
    return send_from_directory(FRONTEND_DIR, "login.html")


@app.route("/app")
def app_root():
    if _current_user() is None:
        return send_from_directory(FRONTEND_DIR, "login.html")
    return send_from_directory(FRONTEND_DIR, "app.html")


@app.route("/app/<path:subpath>")
def app_pages(subpath: str):
    if _current_user() is None:
        return send_from_directory(FRONTEND_DIR, "login.html")
    return send_from_directory(FRONTEND_DIR, "app.html")


@app.get("/api/health")
def health():
    return jsonify({"success": True, "message": "Dropout platform is running"})


@app.post("/api/auth/login")
def auth_login():
    payload = request.get_json(silent=True) or {}
    email = str(payload.get("email", "")).strip().lower()
    password = str(payload.get("password", ""))
    if not email or not password:
        return _error("Email and password are required.")
    user = auth_store.authenticate(email, password)
    if user is None:
        return _error("Invalid credentials.", 401)
    session["user_id"] = user["id"]
    session["user"] = user
    return jsonify({"success": True, "user": user})


@app.post("/api/auth/logout")
@login_required_api
def auth_logout():
    session.pop("user_id", None)
    session.pop("user", None)
    return jsonify({"success": True})


@app.get("/api/auth/me")
@login_required_api
def auth_me():
    return jsonify({"success": True, "user": _current_user()})


@app.get("/api/users")
@role_required_api("admin")
def list_users():
    return jsonify({"success": True, "users": auth_store.list_users()})


@app.get("/api/system/storage-status")
@role_required_api("admin")
def storage_status():
    status = {
        "env": {
            "SUPABASE_URL": bool(os.getenv("SUPABASE_URL")),
            "SUPABASE_SERVICE_ROLE_KEY": bool(os.getenv("SUPABASE_SERVICE_ROLE_KEY")),
        },
        "enabled": {
            "auth_store": bool(auth_store.supabase.enabled),
            "workflow_store": bool(workflow_store.supabase.enabled),
            "sync_client": bool(supabase_sync.enabled),
        },
        "tables": {},
        "errors": [],
        "init_errors": {
            "auth_store": getattr(auth_store, "supabase_init_error", None),
        },
    }

    if not supabase_sync.enabled:
        return jsonify({"success": True, "status": status})

    for table in ("app_users", "mentors", "students", "student_cases", "case_notes", "alerts_log"):
        try:
            rows = supabase_sync.select(table, strict=True)
            status["tables"][table] = {"ok": True, "count": len(rows)}
        except Exception as exc:
            status["tables"][table] = {"ok": False, "count": None}
            status["errors"].append(f"{table}: {exc}")
    return jsonify({"success": True, "status": status})


@app.post("/api/users/mentors")
@role_required_api("admin")
def create_mentor_user():
    payload = request.get_json(silent=True) or {}
    full_name = str(payload.get("full_name", "")).strip()
    email = str(payload.get("email", "")).strip().lower()
    password = str(payload.get("password", "")).strip()
    phone = str(payload.get("phone", "")).strip()
    if not full_name or not email or not password or not phone:
        return _error("full_name, email, password and phone are required.")
    try:
        user = auth_store.create_user(full_name=full_name, email=email, password=password, role="mentor")
        mentor = workflow_store.create_mentor(name=full_name, phone=phone, email=email, user_id=user["id"])
        return jsonify({"success": True, "user": user, "mentor": mentor})
    except Exception as exc:
        return _error(str(exc), 400)


@app.delete("/api/users/<user_id>")
@role_required_api("admin")
def delete_user(user_id: str):
    try:
        workflow_store.delete_mentor_by_user_id(user_id)
        auth_store.delete_user(user_id)
        return jsonify({"success": True})
    except Exception as exc:
        return _error(str(exc), 400)


@app.post("/api/train")
@role_required_api("admin")
def train_model():
    try:
        stats = predictor.train()
        students = predictor.students_with_predictions()
        workflow_summary = workflow_store.sync_high_risk_students(students)
        return jsonify(
            {
                "success": True,
                "message": "Model trained successfully",
                "stats": stats,
                "case_sync_summary": workflow_summary,
            }
        )
    except Exception as exc:
        return _error(f"Failed to train model: {exc}", 500)


@app.post("/api/upload-datasets")
@role_required_api("admin", "mentor")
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
        attendance_df = pd.read_csv(request.files["attendance_file"])
        marks_df = pd.read_csv(request.files["marks_file"])
        fees_df = pd.read_csv(request.files["fees_file"])
        user = _current_user()
        if user is not None and user["role"] == "mentor":
            preview_students = predictor.preview_uploaded_data(attendance_df, marks_df, fees_df)
            return jsonify(
                {
                    "success": True,
                    "message": "Test intake completed for mentor preview. Main dataset not changed.",
                    "preview_students": preview_students,
                }
            )

        summary = predictor.process_uploaded_data(attendance_df, marks_df, fees_df)
        students = predictor.students_with_predictions()
        case_sync_summary = workflow_store.sync_high_risk_students(students)
        return jsonify({"success": True, "message": "Files uploaded and processed successfully.", "summary": summary, "case_sync_summary": case_sync_summary})
    except Exception as exc:
        return _error(f"Failed to process uploaded datasets: {exc}", 500)


@app.post("/api/predict")
@login_required_api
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
        return jsonify(
            {
                "success": True,
                "prediction": {
                    "risk_level": result.risk_level,
                    "risk_probability": result.risk_probability,
                },
            }
        )
    except Exception as exc:
        return _error(f"Prediction failed: {exc}", 500)


@app.get("/api/students")
@login_required_api
def students():
    try:
        user = _current_user()
        students = predictor.students_with_predictions()
        # Fallback: if model/student registry is empty but intervention cases exist,
        # derive student rows from cases so UI tables are never blank unexpectedly.
        if not students:
            case_rows = workflow_store.list_cases()
            students = [
                {
                    "student_id": c.get("student_id"),
                    "name": c.get("student_name"),
                    "attendance": c.get("attendance"),
                    "marks": c.get("marks"),
                    "fee_status": c.get("fee_status"),
                    "risk_level": c.get("risk_level"),
                    "risk_probability": c.get("risk_probability"),
                    "parent_phone": c.get("parent_phone"),
                    "student_phone": c.get("student_phone"),
                    "actual_dropout": None,
                }
                for c in case_rows
            ]
        if user is not None and user["role"] == "mentor":
            mentor = workflow_store.get_mentor_by_user_email(user["email"])
            if mentor is None:
                return jsonify({"success": True, "students": []})
            mentor_cases = workflow_store.list_cases(mentor_id=mentor["id"])
            allowed_ids = {case["student_id"] for case in mentor_cases}
            students = [s for s in students if s["student_id"] in allowed_ids]
        return _json_response({"success": True, "students": students})
    except Exception as exc:
        return _error(f"Unable to load students: {exc}", 500)


@app.delete("/api/students")
@role_required_api("admin")
def clear_students():
    try:
        predictor.inference_dataset = None
        predictor.training_dataset = None
        predictor.model = None
        if predictor.merged_upload_path.exists():
            predictor.merged_upload_path.unlink()
        workflow_store.clear_all_student_data()
        supabase_sync.clear_students()
        return jsonify({"success": True})
    except Exception as exc:
        return _error(f"Unable to clear student data: {exc}", 500)


@app.get("/api/risk-distribution")
@login_required_api
def risk_distribution():
    try:
        distribution = predictor.risk_distribution()
        if sum(distribution.values()) == 0:
            # Fallback to case-derived distribution when predictor data is not loaded.
            distribution = {"Low": 0, "Medium": 0, "High": 0}
            for case in workflow_store.list_cases():
                risk = str(case.get("risk_level", "")).strip()
                if risk in distribution:
                    distribution[risk] += 1
        return jsonify({"success": True, "distribution": distribution})
    except Exception as exc:
        return _error(f"Unable to build distribution: {exc}", 500)


@app.post("/api/cases/sync")
@role_required_api("admin")
def sync_cases():
    try:
        students = predictor.students_with_predictions()
        supabase_sync.sync_students(students)
        summary = workflow_store.sync_high_risk_students(students)
        supabase_sync.sync_cases(workflow_store.list_cases())
        return jsonify({"success": True, "summary": summary})
    except Exception as exc:
        return _error(f"Failed to sync cases: {exc}", 500)


@app.get("/api/mentors")
@login_required_api
def list_mentors():
    try:
        return jsonify({"success": True, "mentors": workflow_store.list_mentors()})
    except Exception as exc:
        return _error(f"Failed to load mentors: {exc}", 500)


@app.get("/api/cases")
@login_required_api
def list_cases():
    try:
        status = request.args.get("status")
        if status and status not in CASE_STATUSES:
            return _error("Invalid status filter.")
        user = _current_user()
        mentor_id = None
        if user is not None and user["role"] == "mentor":
            mentor = workflow_store.get_mentor_by_user_email(user["email"])
            if mentor is None:
                return jsonify({"success": True, "cases": []})
            mentor_id = mentor["id"]
        return jsonify({"success": True, "cases": workflow_store.list_cases(status=status, mentor_id=mentor_id)})
    except Exception as exc:
        return _error(f"Failed to load cases: {exc}", 500)


@app.post("/api/cases/<int:case_id>/assign-mentor")
@role_required_api("admin")
def assign_mentor(case_id: int):
    payload = request.get_json(silent=True) or {}
    mentor_id = payload.get("mentor_id")
    if mentor_id is None:
        return _error("mentor_id is required.")
    try:
        case = workflow_store.assign_mentor(case_id=case_id, mentor_id=int(mentor_id))
        supabase_sync.sync_cases(workflow_store.list_cases())
        return jsonify({"success": True, "case": case})
    except Exception as exc:
        return _error(str(exc), 400)


@app.post("/api/cases/<int:case_id>/status")
@role_required_api("mentor")
def update_case_status(case_id: int):
    access_error = _require_case_access(case_id)
    if access_error:
        return access_error
    payload = request.get_json(silent=True) or {}
    status = str(payload.get("status", "")).strip()
    follow_up_days = payload.get("follow_up_days")
    if status not in CASE_STATUSES:
        return _error("Invalid status.")
    try:
        follow_up_days_int = int(follow_up_days) if follow_up_days is not None else None
        case = workflow_store.update_case_status(case_id=case_id, status=status, follow_up_days=follow_up_days_int)
        workflow_store.add_case_note(
            case_id=case_id,
            note=f"Status changed to {status}.",
            created_by=str((_current_user() or {}).get("full_name", "mentor")),
        )
        supabase_sync.sync_cases(workflow_store.list_cases())
        return jsonify({"success": True, "case": case})
    except Exception as exc:
        return _error(str(exc), 400)


@app.get("/api/cases/<int:case_id>/notes")
@login_required_api
def list_case_notes(case_id: int):
    access_error = _require_case_access(case_id)
    if access_error:
        return access_error
    try:
        return jsonify({"success": True, "notes": workflow_store.list_case_notes(case_id)})
    except Exception as exc:
        return _error(str(exc), 400)


@app.get("/api/cases/<int:case_id>/history")
@login_required_api
def case_history(case_id: int):
    access_error = _require_case_access(case_id)
    if access_error:
        return access_error
    try:
        return jsonify({"success": True, "history": workflow_store.case_history(case_id)})
    except Exception as exc:
        return _error(str(exc), 400)


@app.post("/api/cases/<int:case_id>/notes")
@role_required_api("mentor")
def add_case_note(case_id: int):
    access_error = _require_case_access(case_id)
    if access_error:
        return access_error
    payload = request.get_json(silent=True) or {}
    try:
        workflow_store.add_case_note(
            case_id=case_id,
            note=str(payload.get("note", "")),
            created_by=str((_current_user() or {}).get("full_name", "mentor")),
        )
        supabase_sync.sync_cases(workflow_store.list_cases())
        return jsonify({"success": True, "notes": workflow_store.list_case_notes(case_id)})
    except Exception as exc:
        return _error(str(exc), 400)


@app.post("/api/cases/<int:case_id>/send-alert")
@role_required_api("mentor")
def send_alert(case_id: int):
    access_error = _require_case_access(case_id)
    if access_error:
        return access_error
    payload = request.get_json(silent=True) or {}
    try:
        result = workflow_store.send_case_alert(
            case_id=case_id,
            recipient_type=str(payload.get("recipient_type", "")).strip().lower(),
            custom_message=str(payload["message"]) if payload.get("message") else None,
        )
        if not result.get("success"):
            return _error(f"SMS failed via {result.get('provider')}: {result.get('error') or result.get('status')}", 502)
        return jsonify(
            {
                "success": True,
                "alert_result": result,
            }
        )
    except Exception as exc:
        return _error(str(exc), 400)


@app.get("/api/alerts")
@login_required_api
def list_alerts():
    try:
        case_id_raw = request.args.get("case_id")
        case_id = int(case_id_raw) if case_id_raw else None
        user = _current_user()
        alerts = workflow_store.list_alerts(case_id=case_id, limit=50 if case_id is None else None)
        if user is not None and user["role"] == "mentor":
            mentor = workflow_store.get_mentor_by_user_email(user["email"])
            if mentor is None:
                return jsonify({"success": True, "alerts": []})
            mentor_case_ids = {c["id"] for c in workflow_store.list_cases(mentor_id=mentor["id"])}
            alerts = [a for a in alerts if a["case_id"] in mentor_case_ids]
        return jsonify({"success": True, "alerts": alerts})
    except Exception as exc:
        return _error(f"Failed to load alerts: {exc}", 500)


if __name__ == "__main__":
    _load_supabase_students_if_available()
    predictor.train()
    students = predictor.students_with_predictions()
    supabase_sync.sync_students(students)
    workflow_store.sync_high_risk_students(students)
    host = os.getenv("FLASK_RUN_HOST", "127.0.0.1")
    port = int(os.getenv("FLASK_RUN_PORT", "5000"))
    app.run(debug=True, host=host, port=port)
