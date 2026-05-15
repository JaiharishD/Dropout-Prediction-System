from __future__ import annotations

import os
import re
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

try:
    from .supabase_sync import SupabaseSync
except ImportError:
    from supabase_sync import SupabaseSync


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


CASE_STATUSES = {
    "NEW_HIGH_RISK",
    "MENTOR_ASSIGNED",
    "COUNSELLING_SCHEDULED",
    "IN_PROGRESS",
    "FOLLOW_UP_DUE",
    "STABLE",
    "ESCALATED",
}


@dataclass
class SmsResult:
    success: bool
    provider: str
    status: str
    external_id: Optional[str]
    error: Optional[str]


class SmsService:
    def __init__(self) -> None:
        self.account_sid = os.getenv("TWILIO_ACCOUNT_SID")
        self.auth_token = os.getenv("TWILIO_AUTH_TOKEN")
        self.from_phone = os.getenv("TWILIO_FROM_PHONE")

    @staticmethod
    def _normalize_phone(phone: str) -> str:
        value = str(phone or "").strip()
        value = re.sub(r"\.0$", "", value)
        if value.startswith("+"):
            return "+" + re.sub(r"\D", "", value[1:])
        digits = re.sub(r"\D", "", value)
        if len(digits) == 10:
            return f"+91{digits}"
        if len(digits) == 12 and digits.startswith("91"):
            return f"+{digits}"
        return value

    @staticmethod
    def _display_phone(phone: str) -> str:
        value = str(phone or "").strip()
        value = re.sub(r"\.0$", "", value)
        digits = re.sub(r"\D", "", value)
        if len(digits) == 10:
            return f"(IN) +91 {digits}"
        if len(digits) == 12 and digits.startswith("91"):
            return f"(IN) +91 {digits[2:]}"
        return value

    @staticmethod
    def _is_e164_phone(phone: str) -> bool:
        return bool(re.fullmatch(r"\+[1-9]\d{7,14}", str(phone or "").strip()))

    def send_sms(self, to_phone: str, message: str) -> SmsResult:
        if not (self.account_sid and self.auth_token and self.from_phone):
            return SmsResult(True, "mock", "sent_mock", None, None)

        to_phone = self._normalize_phone(to_phone)
        from_phone = self._normalize_phone(self.from_phone)
        if not self._is_e164_phone(to_phone):
            return SmsResult(False, "twilio", "failed", None, f"Invalid recipient phone number after formatting: {to_phone}")
        if not self._is_e164_phone(from_phone):
            return SmsResult(False, "twilio", "failed", None, f"Invalid Twilio sender phone number after formatting: {from_phone}")
        url = f"https://api.twilio.com/2010-04-01/Accounts/{self.account_sid}/Messages.json"
        payload = urllib.parse.urlencode({"To": to_phone, "From": from_phone, "Body": message}).encode("utf-8")
        request = urllib.request.Request(url, data=payload, method="POST")
        auth = f"{self.account_sid}:{self.auth_token}".encode("utf-8")
        import base64

        request.add_header("Authorization", "Basic " + base64.b64encode(auth).decode("ascii"))
        request.add_header("Content-Type", "application/x-www-form-urlencoded")
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                import json

                parsed = json.loads(response.read().decode("utf-8", errors="replace"))
                return SmsResult(True, "twilio", parsed.get("status", "queued"), parsed.get("sid"), None)
        except urllib.error.HTTPError as exc:
            detail = str(exc)
            try:
                raw = exc.read().decode("utf-8", errors="replace")
                if raw:
                    detail = raw
            except Exception:
                pass
            return SmsResult(False, "twilio", "failed", None, detail)
        except Exception as exc:
            return SmsResult(False, "twilio", "failed", None, str(exc))


class WorkflowStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.sms_service = SmsService()
        self.supabase = SupabaseSync()
        if not self.supabase.enabled:
            self._init_db()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS mentors (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    phone TEXT NOT NULL UNIQUE,
                    email TEXT UNIQUE,
                    user_id INTEGER
                )
                """
            )
            mentor_columns = {row["name"] for row in conn.execute("PRAGMA table_info(mentors)").fetchall()}
            if "email" not in mentor_columns:
                conn.execute("ALTER TABLE mentors ADD COLUMN email TEXT")
            if "user_id" not in mentor_columns:
                conn.execute("ALTER TABLE mentors ADD COLUMN user_id INTEGER")

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS student_cases (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    student_id TEXT NOT NULL UNIQUE,
                    student_name TEXT,
                    attendance REAL NOT NULL,
                    marks REAL NOT NULL,
                    fee_status TEXT NOT NULL,
                    risk_level TEXT NOT NULL,
                    risk_probability REAL NOT NULL,
                    parent_phone TEXT,
                    student_phone TEXT,
                    mentor_id INTEGER,
                    case_status TEXT NOT NULL DEFAULT 'NEW_HIGH_RISK',
                    priority_score REAL NOT NULL DEFAULT 0,
                    next_follow_up_at TEXT,
                    last_contacted_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (mentor_id) REFERENCES mentors(id)
                )
                """
            )
            case_columns = {row["name"] for row in conn.execute("PRAGMA table_info(student_cases)").fetchall()}
            if "student_name" not in case_columns:
                conn.execute("ALTER TABLE student_cases ADD COLUMN student_name TEXT")
            if "student_phone" not in case_columns:
                conn.execute("ALTER TABLE student_cases ADD COLUMN student_phone TEXT")

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS case_notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    case_id INTEGER NOT NULL,
                    note TEXT NOT NULL,
                    created_by TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (case_id) REFERENCES student_cases(id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    case_id INTEGER NOT NULL,
                    recipient_type TEXT NOT NULL,
                    recipient_name TEXT,
                    recipient_phone TEXT NOT NULL,
                    channel TEXT NOT NULL,
                    message TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    provider_message_id TEXT,
                    delivery_status TEXT NOT NULL,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (case_id) REFERENCES student_cases(id)
                )
                """
            )

            default_emails = (
                "mentor.arun@dropout.local",
                "mentor.priya@dropout.local",
                "mentor.faisal@dropout.local",
                "mentor@dropout.local",
            )
            default_names = ("Mentor Arun", "Mentor Priya", "Mentor Faisal", "Mentor User")
            default_phones = ("+919000000001", "+919000000002", "+919000000003", "+919000000010")
            default_ids = [
                row["id"]
                for row in conn.execute(
                    f"""
                    SELECT id FROM mentors
                    WHERE lower(email) IN ({','.join('?' for _ in default_emails)})
                       OR name IN ({','.join('?' for _ in default_names)})
                       OR phone IN ({','.join('?' for _ in default_phones)})
                    """,
                    default_emails + default_names + default_phones,
                ).fetchall()
            ]
            for mentor_id in default_ids:
                conn.execute("UPDATE student_cases SET mentor_id = NULL, case_status = 'NEW_HIGH_RISK' WHERE mentor_id = ?", (mentor_id,))
                conn.execute("DELETE FROM mentors WHERE id = ?", (mentor_id,))
            conn.commit()

    def _mentor_lookup(self) -> Dict[object, Dict]:
        return {mentor["id"]: mentor for mentor in self.list_mentors()}

    @staticmethod
    def _enrich_case(row: Dict, mentors: Dict[object, Dict]) -> Dict:
        case = dict(row)
        mentor = mentors.get(case.get("mentor_id"))
        case["mentor_name"] = mentor.get("name") if mentor else None
        case["mentor_phone"] = mentor.get("phone") if mentor else None
        return case

    @staticmethod
    def _priority_score(risk_probability: float, attendance: float, marks: float, fee_status: str) -> float:
        score = risk_probability * 100
        if attendance < 75:
            score += 12
        if marks < 60:
            score += 12
        if fee_status == "overdue":
            score += 10
        elif fee_status == "pending":
            score += 5
        return round(min(score, 100), 2)

    @staticmethod
    def _default_parent_phone(student_id: str) -> str:
        numeric = "".join(ch for ch in student_id if ch.isdigit())[-4:] or "0000"
        return f"+9198{numeric.zfill(4)}"

    def list_mentors(self) -> List[Dict]:
        if self.supabase.enabled:
            return self.supabase.select("mentors", order="name.asc")
        with self._connect() as conn:
            rows = conn.execute("SELECT id, name, phone, email, user_id FROM mentors ORDER BY name").fetchall()
            return [dict(row) for row in rows]

    def get_mentor_by_user_email(self, email: str) -> Optional[Dict]:
        if self.supabase.enabled:
            rows = self.supabase.select("mentors", {"email": email.strip().lower()})
            return rows[0] if rows else None
        with self._connect() as conn:
            row = conn.execute("SELECT id, name, phone, email, user_id FROM mentors WHERE lower(email)=lower(?)", (email,)).fetchone()
            return dict(row) if row else None

    def create_mentor(self, name: str, phone: str, email: str, user_id: int) -> Dict:
        if self.supabase.enabled:
            return self.supabase.insert(
                "mentors",
                {"name": name.strip(), "phone": phone.strip(), "email": email.strip().lower(), "user_id": user_id},
            )
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO mentors(name, phone, email, user_id) VALUES (?, ?, ?, ?)",
                (name.strip(), phone.strip(), email.strip().lower(), user_id),
            )
            conn.commit()
            row = conn.execute("SELECT id, name, phone, email, user_id FROM mentors WHERE user_id = ?", (user_id,)).fetchone()
            return dict(row)

    def delete_mentor_by_user_id(self, user_id: int) -> None:
        if self.supabase.enabled:
            mentors = self.supabase.select("mentors", {"user_id": user_id})
            for mentor in mentors:
                self.supabase.patch(
                    "student_cases",
                    {"mentor_id": mentor["id"]},
                    {"mentor_id": None, "case_status": "NEW_HIGH_RISK", "updated_at": utc_now_iso()},
                )
                self.supabase.delete("mentors", {"id": mentor["id"]})
            return
        with self._connect() as conn:
            conn.execute("DELETE FROM mentors WHERE user_id = ?", (user_id,))
            conn.commit()

    def sync_high_risk_students(self, students: List[Dict]) -> Dict[str, int]:
        synced = 0
        closed = 0
        auto_assigned = 0
        active_high_risk_ids = {student["student_id"] for student in students if student["risk_level"] == "High"}
        mentors = self.list_mentors()
        mentor_idx = 0

        if self.supabase.enabled:
            self.supabase.sync_students(students)
            existing_cases = {case["student_id"]: case for case in self.supabase.select("student_cases")}
            case_payloads = []
            for student in students:
                if student["risk_level"] != "High":
                    continue
                priority = self._priority_score(
                    float(student["risk_probability"]), float(student["attendance"]), float(student["marks"]), str(student["fee_status"])
                )
                now = utc_now_iso()
                existing = existing_cases.get(student["student_id"])
                payload = {
                    "student_id": student["student_id"],
                    "student_name": student.get("name"),
                    "attendance": student["attendance"],
                    "marks": student["marks"],
                    "fee_status": student["fee_status"],
                    "risk_level": student["risk_level"],
                    "risk_probability": student["risk_probability"],
                    "parent_phone": student.get("parent_phone") or self._default_parent_phone(student["student_id"]),
                    "student_phone": student.get("student_phone"),
                    "priority_score": priority,
                    "updated_at": now,
                }
                if existing:
                    if existing.get("parent_phone"):
                        payload["parent_phone"] = existing.get("parent_phone")
                    if existing.get("student_phone"):
                        payload["student_phone"] = existing.get("student_phone")
                    if existing.get("mentor_id") is None and mentors:
                        payload["mentor_id"] = mentors[mentor_idx % len(mentors)]["id"]
                        payload["case_status"] = "MENTOR_ASSIGNED"
                        payload["created_at"] = existing.get("created_at") or now
                        mentor_idx += 1
                        auto_assigned += 1
                    else:
                        payload["mentor_id"] = existing.get("mentor_id")
                        payload["case_status"] = existing.get("case_status")
                        payload["created_at"] = existing.get("created_at") or now
                else:
                    mentor_id = mentors[mentor_idx % len(mentors)]["id"] if mentors else None
                    if mentors:
                        mentor_idx += 1
                        auto_assigned += 1
                    payload.update(
                        {
                            "mentor_id": mentor_id,
                            "case_status": "MENTOR_ASSIGNED" if mentor_id else "NEW_HIGH_RISK",
                            "created_at": now,
                        }
                    )
                case_payloads.append(payload)
                synced += 1

            self.supabase.upsert("student_cases", case_payloads, "student_id")

            for row in self.supabase.select("student_cases", {"risk_level": "High"}):
                if row["student_id"] not in active_high_risk_ids and row["case_status"] not in {"STABLE", "ESCALATED"}:
                    self.supabase.patch("student_cases", {"id": row["id"]}, {"case_status": "STABLE", "updated_at": utc_now_iso()})
                    closed += 1
            return {"synced_high_risk_cases": synced, "auto_stabilized_cases": closed, "auto_assigned_cases": auto_assigned}

        with self._connect() as conn:
            for student in students:
                if student["risk_level"] != "High":
                    continue
                priority = self._priority_score(
                    float(student["risk_probability"]), float(student["attendance"]), float(student["marks"]), str(student["fee_status"])
                )
                now = utc_now_iso()
                existing = conn.execute("SELECT id, mentor_id FROM student_cases WHERE student_id = ?", (student["student_id"],)).fetchone()

                if existing:
                    conn.execute(
                        """
                        UPDATE student_cases
                        SET student_name = ?, attendance = ?, marks = ?, fee_status = ?, risk_level = ?, risk_probability = ?,
                            parent_phone = COALESCE(?, parent_phone), student_phone = COALESCE(?, student_phone),
                            priority_score = ?, updated_at = ?
                        WHERE student_id = ?
                        """,
                        (
                            student.get("name"),
                            student["attendance"],
                            student["marks"],
                            student["fee_status"],
                            student["risk_level"],
                            student["risk_probability"],
                            student.get("parent_phone"),
                            student.get("student_phone"),
                            priority,
                            now,
                            student["student_id"],
                        ),
                    )
                    if existing["mentor_id"] is None and mentors:
                        mentor_id = mentors[mentor_idx % len(mentors)]["id"]
                        mentor_idx += 1
                        conn.execute(
                            "UPDATE student_cases SET mentor_id = ?, case_status = 'MENTOR_ASSIGNED', updated_at = ? WHERE student_id = ?",
                            (mentor_id, now, student["student_id"]),
                        )
                        auto_assigned += 1
                else:
                    mentor_id = mentors[mentor_idx % len(mentors)]["id"] if mentors else None
                    if mentors:
                        mentor_idx += 1
                    conn.execute(
                        """
                        INSERT INTO student_cases(
                            student_id, student_name, attendance, marks, fee_status, risk_level, risk_probability,
                            parent_phone, student_phone, mentor_id, case_status, priority_score, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            student["student_id"],
                            student.get("name"),
                            student["attendance"],
                            student["marks"],
                            student["fee_status"],
                            student["risk_level"],
                            student["risk_probability"],
                            student.get("parent_phone") or self._default_parent_phone(student["student_id"]),
                            student.get("student_phone"),
                            mentor_id,
                            "MENTOR_ASSIGNED" if mentor_id else "NEW_HIGH_RISK",
                            priority,
                            now,
                            now,
                        ),
                    )
                    if mentor_id:
                        auto_assigned += 1
                synced += 1

            existing_high = conn.execute("SELECT id, student_id, case_status FROM student_cases WHERE risk_level = 'High'").fetchall()
            for row in existing_high:
                if row["student_id"] not in active_high_risk_ids and row["case_status"] not in {"STABLE", "ESCALATED"}:
                    conn.execute("UPDATE student_cases SET case_status = 'STABLE', updated_at = ? WHERE id = ?", (utc_now_iso(), row["id"]))
                    closed += 1
            conn.commit()

        return {"synced_high_risk_cases": synced, "auto_stabilized_cases": closed, "auto_assigned_cases": auto_assigned}

    def list_cases(self, status: Optional[str] = None, mentor_id: Optional[int] = None) -> List[Dict]:
        if self.supabase.enabled:
            filters = {}
            if status:
                filters["case_status"] = status
            if mentor_id is not None:
                filters["mentor_id"] = mentor_id
            mentors = self._mentor_lookup()
            rows = [self._enrich_case(row, mentors) for row in self.supabase.select("student_cases", filters or None)]
            rows.sort(key=lambda item: (float(item.get("priority_score") or 0), str(item.get("updated_at") or "")), reverse=True)
            return rows
        query = """
        SELECT
            c.id, c.student_id, c.student_name, c.attendance, c.marks, c.fee_status, c.risk_level, c.risk_probability,
            c.case_status, c.priority_score, c.parent_phone, c.student_phone, c.next_follow_up_at, c.last_contacted_at,
            c.created_at, c.updated_at, m.id AS mentor_id, m.name AS mentor_name, m.phone AS mentor_phone
        FROM student_cases c
        LEFT JOIN mentors m ON c.mentor_id = m.id
        """
        where: List[str] = []
        params: List[object] = []
        if status:
            where.append("c.case_status = ?")
            params.append(status)
        if mentor_id is not None:
            where.append("c.mentor_id = ?")
            params.append(mentor_id)
        if where:
            query += " WHERE " + " AND ".join(where)
        query += " ORDER BY c.priority_score DESC, c.updated_at DESC "
        with self._connect() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
            return [dict(row) for row in rows]

    def get_case(self, case_id: int) -> Dict:
        if self.supabase.enabled:
            rows = self.supabase.select("student_cases", {"id": case_id})
            if not rows:
                raise ValueError("Case not found.")
            return self._enrich_case(rows[0], self._mentor_lookup())
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    c.id, c.student_id, c.student_name, c.attendance, c.marks, c.fee_status, c.risk_level, c.risk_probability,
                    c.case_status, c.priority_score, c.parent_phone, c.student_phone, c.next_follow_up_at, c.last_contacted_at,
                    c.created_at, c.updated_at, m.id AS mentor_id, m.name AS mentor_name, m.phone AS mentor_phone
                FROM student_cases c
                LEFT JOIN mentors m ON c.mentor_id = m.id
                WHERE c.id = ?
                """,
                (case_id,),
            ).fetchone()
            if row is None:
                raise ValueError("Case not found.")
            return dict(row)

    def assign_mentor(self, case_id: int, mentor_id: int) -> Dict:
        if self.supabase.enabled:
            if not self.supabase.select("student_cases", {"id": case_id}):
                raise ValueError("Case not found.")
            if not self.supabase.select("mentors", {"id": mentor_id}):
                raise ValueError("Mentor not found.")
            self.supabase.patch(
                "student_cases",
                {"id": case_id},
                {"mentor_id": mentor_id, "case_status": "MENTOR_ASSIGNED", "updated_at": utc_now_iso()},
            )
            return self.get_case(case_id)
        with self._connect() as conn:
            mentor = conn.execute("SELECT id FROM mentors WHERE id = ?", (mentor_id,)).fetchone()
            case = conn.execute("SELECT id FROM student_cases WHERE id = ?", (case_id,)).fetchone()
            if case is None:
                raise ValueError("Case not found.")
            if mentor is None:
                raise ValueError("Mentor not found.")
            conn.execute(
                "UPDATE student_cases SET mentor_id = ?, case_status = 'MENTOR_ASSIGNED', updated_at = ? WHERE id = ?",
                (mentor_id, utc_now_iso(), case_id),
            )
            conn.commit()
        return self.get_case(case_id)

    def update_case_status(self, case_id: int, status: str, follow_up_days: Optional[int] = None) -> Dict:
        if status not in CASE_STATUSES:
            raise ValueError("Invalid case status.")
        next_follow_up_at = None
        if follow_up_days is not None:
            next_follow_up_at = (datetime.now(timezone.utc) + timedelta(days=follow_up_days)).isoformat()
        if self.supabase.enabled:
            if not self.supabase.select("student_cases", {"id": case_id}):
                raise ValueError("Case not found.")
            payload = {"case_status": status, "updated_at": utc_now_iso(), "last_contacted_at": utc_now_iso()}
            if next_follow_up_at is not None:
                payload["next_follow_up_at"] = next_follow_up_at
            self.supabase.patch("student_cases", {"id": case_id}, payload)
            return self.get_case(case_id)
        with self._connect() as conn:
            case = conn.execute("SELECT id FROM student_cases WHERE id = ?", (case_id,)).fetchone()
            if case is None:
                raise ValueError("Case not found.")
            conn.execute(
                """
                UPDATE student_cases
                SET case_status = ?, next_follow_up_at = COALESCE(?, next_follow_up_at),
                    updated_at = ?, last_contacted_at = ?
                WHERE id = ?
                """,
                (status, next_follow_up_at, utc_now_iso(), utc_now_iso(), case_id),
            )
            conn.commit()
        return self.get_case(case_id)

    def add_case_note(self, case_id: int, note: str, created_by: str) -> Dict:
        if not note.strip():
            raise ValueError("Note cannot be empty.")
        if self.supabase.enabled:
            if not self.supabase.select("student_cases", {"id": case_id}):
                raise ValueError("Case not found.")
            self.supabase.insert(
                "case_notes",
                {"case_id": case_id, "note": note.strip(), "created_by": created_by.strip() or "system", "created_at": utc_now_iso()},
            )
            self.supabase.patch("student_cases", {"id": case_id}, {"updated_at": utc_now_iso()})
            return self.get_case(case_id)
        with self._connect() as conn:
            case = conn.execute("SELECT id FROM student_cases WHERE id = ?", (case_id,)).fetchone()
            if case is None:
                raise ValueError("Case not found.")
            conn.execute(
                "INSERT INTO case_notes(case_id, note, created_by, created_at) VALUES (?, ?, ?, ?)",
                (case_id, note.strip(), created_by.strip() or "system", utc_now_iso()),
            )
            conn.execute("UPDATE student_cases SET updated_at = ? WHERE id = ?", (utc_now_iso(), case_id))
            conn.commit()
        return self.get_case(case_id)

    def list_case_notes(self, case_id: int) -> List[Dict]:
        if self.supabase.enabled:
            rows = self.supabase.select("case_notes", {"case_id": case_id}, order="created_at.desc")
            return rows
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, case_id, note, created_by, created_at
                FROM case_notes WHERE case_id = ? ORDER BY created_at DESC
                """,
                (case_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def case_history(self, case_id: int) -> List[Dict]:
        notes = [
            {
                "timestamp": n["created_at"],
                "actor": n["created_by"],
                "event_type": "note",
                "description": n["note"],
            }
            for n in self.list_case_notes(case_id)
        ]
        alerts = [
            {
                "timestamp": a["created_at"],
                "actor": "system",
                "event_type": "alert",
                "description": f"SMS to {a['recipient_type']} ({a['delivery_status']}) via {a['provider']}",
            }
            for a in self.list_alerts(case_id=case_id)
        ]
        history = notes + alerts
        history.sort(key=lambda item: item["timestamp"], reverse=True)
        return history

    def send_case_alert(self, case_id: int, recipient_type: str, custom_message: Optional[str] = None) -> Dict:
        case = self.get_case(case_id)
        if recipient_type not in {"student", "parent"}:
            raise ValueError("recipient_type must be student or parent.")
        recipient_phone = case["student_phone"] if recipient_type == "student" else case["parent_phone"]
        recipient_name = case["student_name"] if recipient_type == "student" else "Parent"
        if recipient_type == "student" and not recipient_phone:
            raise ValueError("Student phone is not available in uploaded dataset.")
        if recipient_type == "parent" and not recipient_phone:
            raise ValueError("Parent phone is not available.")
        sms_phone = self.sms_service._normalize_phone(str(recipient_phone))
        display_phone = self.sms_service._display_phone(sms_phone)
        if recipient_type == "student":
            message = custom_message or (
                f"Dear {case['student_name'] or case['student_id']}, please meet your assigned mentor "
                f"{case['mentor_name'] or 'at your counselling desk'} at the earliest for support. "
                f"Current status: {case['case_status']}."
            )
        else:
            message = custom_message or (
                f"Alert: {case['student_name'] or case['student_id']} requires counselling support due to risk indicators. "
                f"Attendance: {round(case['attendance'],1)}%, Marks: {round(case['marks'],1)}%, Fees: {case['fee_status']}."
            )
        sms_result = self.sms_service.send_sms(sms_phone, message)
        if self.supabase.enabled:
            self.supabase.insert(
                "alerts_log",
                {
                    "case_id": case_id,
                    "recipient_type": recipient_type,
                    "recipient_name": recipient_name,
                    "recipient_phone": sms_phone,
                    "channel": "sms",
                    "message": message,
                    "provider": sms_result.provider,
                    "provider_message_id": sms_result.external_id,
                    "delivery_status": sms_result.status,
                    "error_message": sms_result.error,
                    "created_at": utc_now_iso(),
                },
            )
            self.supabase.patch(
                "student_cases",
                {"id": case_id},
                {"last_contacted_at": utc_now_iso(), "updated_at": utc_now_iso()},
            )
            return {
                "success": sms_result.success,
                "provider": sms_result.provider,
                "status": sms_result.status,
                "error": sms_result.error,
                "recipient_phone": sms_phone,
                "recipient_phone_display": display_phone,
            }
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO alerts(
                    case_id, recipient_type, recipient_name, recipient_phone, channel, message,
                    provider, provider_message_id, delivery_status, error_message, created_at
                ) VALUES (?, ?, ?, ?, 'sms', ?, ?, ?, ?, ?, ?)
                """,
                (
                    case_id,
                    recipient_type,
                    recipient_name,
                    sms_phone,
                    message,
                    sms_result.provider,
                    sms_result.external_id,
                    sms_result.status,
                    sms_result.error,
                    utc_now_iso(),
                ),
            )
            conn.execute("UPDATE student_cases SET last_contacted_at = ?, updated_at = ? WHERE id = ?", (utc_now_iso(), utc_now_iso(), case_id))
            conn.commit()
        return {
            "success": sms_result.success,
            "provider": sms_result.provider,
            "status": sms_result.status,
            "error": sms_result.error,
            "recipient_phone": sms_phone,
            "recipient_phone_display": display_phone,
        }

    def list_alerts(self, case_id: Optional[int] = None, limit: Optional[int] = None) -> List[Dict]:
        if self.supabase.enabled:
            filters = {"case_id": case_id} if case_id is not None else None
            return self.supabase.select("alerts_log", filters, order="created_at.desc", limit=limit)
        query = """
        SELECT id, case_id, recipient_type, recipient_name, recipient_phone, channel, message, provider,
               provider_message_id, delivery_status, error_message, created_at
        FROM alerts
        """
        params: tuple = ()
        if case_id is not None:
            query += " WHERE case_id = ? "
            params = (case_id,)
        query += " ORDER BY created_at DESC "
        if limit is not None:
            query += " LIMIT ? "
            params = (*params, limit)
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
            return [dict(row) for row in rows]

    def clear_all_student_data(self) -> None:
        if self.supabase.enabled:
            self.supabase.request_json("DELETE", "alerts_log", extra_query="id=gte.0", prefer="", strict=True)
            self.supabase.request_json("DELETE", "case_notes", extra_query="id=gte.0", prefer="", strict=True)
            self.supabase.request_json("DELETE", "student_cases", extra_query="id=gte.0", prefer="", strict=True)
            return
        with self._connect() as conn:
            conn.execute("DELETE FROM alerts")
            conn.execute("DELETE FROM case_notes")
            conn.execute("DELETE FROM student_cases")
            conn.commit()
