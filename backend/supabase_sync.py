from __future__ import annotations

import json
import math
import os
import urllib.parse
import urllib.error
import urllib.request
from datetime import date, datetime
from typing import Dict, List, Optional

try:
    import pandas as pd
except ImportError:  # pragma: no cover - pandas is an app dependency, but keep this helper portable.
    pd = None


class SupabaseSync:
    def __init__(self) -> None:
        self.url = self._normalize_base_url((os.getenv("SUPABASE_URL") or "").strip())
        self.key = os.getenv("SUPABASE_SERVICE_ROLE_KEY") or ""
        self.enabled = self._looks_configured()

    @staticmethod
    def _normalize_base_url(raw_url: str) -> str:
        url = raw_url.rstrip("/")
        # Accept either:
        # 1) https://<project-ref>.supabase.co
        # 2) https://<project-ref>.supabase.co/rest/v1
        # and normalize to the project base URL.
        if url.endswith("/rest/v1"):
            url = url[: -len("/rest/v1")]
        return url

    def _looks_configured(self) -> bool:
        if not (self.url and self.key):
            return False
        placeholder_tokens = ("YOUR_PROJECT_ID", "YOUR_SERVICE_ROLE_KEY", "your_project_id", "your_service_role_key")
        if any(token in self.url or token in self.key for token in placeholder_tokens):
            return False
        parsed = urllib.parse.urlparse(self.url)
        return parsed.scheme in {"http", "https"} and bool(parsed.netloc)

    def _headers(self, prefer: Optional[str] = None) -> Dict[str, str]:
        headers = {
            "apikey": self.key,
            "Authorization": f"Bearer {self.key}",
            "Content-Type": "application/json",
        }
        if prefer:
            headers["Prefer"] = prefer
        return headers

    @classmethod
    def _json_safe(cls, value):
        if isinstance(value, dict):
            return {key: cls._json_safe(item) for key, item in value.items()}
        if isinstance(value, list):
            return [cls._json_safe(item) for item in value]
        if isinstance(value, tuple):
            return [cls._json_safe(item) for item in value]
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            return None
        if pd is not None and pd.isna(value):
            return None
        if hasattr(value, "item"):
            return cls._json_safe(value.item())
        if isinstance(value, (datetime, date)):
            return value.isoformat()
        return value

    @staticmethod
    def _query(filters: Optional[Dict[str, object]] = None, extra: str = "") -> str:
        parts = []
        for key, value in (filters or {}).items():
            parts.append(f"{urllib.parse.quote(str(key))}=eq.{urllib.parse.quote(str(value), safe='')}")
        if extra:
            parts.append(extra.lstrip("?&"))
        return ("?" + "&".join(parts)) if parts else ""

    def request_json(
        self,
        method: str,
        table: str,
        payload: Optional[object] = None,
        filters: Optional[Dict[str, object]] = None,
        extra_query: str = "",
        prefer: str = "return=representation",
        strict: bool = True,
    ) -> List[dict]:
        if not self.enabled:
            return []
        endpoint = f"{self.url}/rest/v1/{table}{self._query(filters, extra_query)}"
        data = json.dumps(self._json_safe(payload), allow_nan=False).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(endpoint, data=data, method=method)
        for key, value in self._headers(prefer).items():
            req.add_header(key, value)
        try:
            with urllib.request.urlopen(req, timeout=20) as response:
                body = response.read().decode("utf-8", errors="replace")
                return json.loads(body) if body else []
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                raw = exc.read().decode("utf-8", errors="replace")
                if raw:
                    detail = f" | response={raw}"
            except Exception:
                detail = ""
            if strict:
                raise RuntimeError(f"Supabase {method} {table} failed: HTTP {exc.code} {exc.reason}{detail}") from exc
            return []
        except Exception:
            if strict:
                raise
            return []

    def select(
        self,
        table: str,
        filters: Optional[Dict[str, object]] = None,
        order: str = "",
        strict: bool = True,
        limit: Optional[int] = None,
    ) -> List[dict]:
        extra = "select=*"
        if order:
            extra += f"&order={urllib.parse.quote(order, safe=',.')}"
        if limit is not None:
            extra += f"&limit={int(limit)}"
        return self.request_json("GET", table, filters=filters, extra_query=extra, prefer="", strict=strict)

    def insert(self, table: str, payload: dict) -> dict:
        rows = self.request_json("POST", table, payload, prefer="return=representation", strict=True)
        return rows[0] if rows else {}

    def patch(self, table: str, filters: Dict[str, object], payload: dict) -> dict:
        rows = self.request_json("PATCH", table, payload, filters=filters, prefer="return=representation", strict=True)
        return rows[0] if rows else {}

    def delete(self, table: str, filters: Dict[str, object]) -> None:
        self.request_json("DELETE", table, filters=filters, prefer="", strict=True)

    def upsert(self, table: str, payload: List[dict], conflict_column: str) -> None:
        if not self.enabled or not payload:
            return
        extra = f"on_conflict={urllib.parse.quote(conflict_column)}"
        self.request_json(
            "POST",
            table,
            payload,
            extra_query=extra,
            prefer="resolution=merge-duplicates,return=minimal",
            strict=True,
        )

    def _request(self, method: str, table: str, payload: List[dict]) -> None:
        if not self.enabled or not payload:
            return
        try:
            self.request_json(
                method,
                table,
                payload,
                prefer="resolution=merge-duplicates,return=minimal",
                strict=True,
            )
        except (urllib.error.URLError, urllib.error.HTTPError):
            # Best effort sync - application should continue even if Supabase is unavailable.
            return

    def sync_students(self, students: List[dict]) -> None:
        if not students:
            return
        payload = [
            {
                "student_id": s.get("student_id"),
                "name": s.get("name"),
                "attendance": s.get("attendance"),
                "marks": s.get("marks"),
                "fee_status": s.get("fee_status"),
                "risk_level": s.get("risk_level"),
                "risk_probability": s.get("risk_probability"),
                "parent_phone": s.get("parent_phone"),
                "student_phone": s.get("student_phone"),
                "actual_dropout": s.get("actual_dropout"),
            }
            for s in students
            if s.get("student_id")
        ]
        if not payload:
            return
        if self.enabled:
            self.upsert("students", payload, "student_id")
            return
        self._request("POST", "students", payload)

    def fetch_students(self, strict: bool = True) -> List[dict]:
        if not self.enabled:
            return []
        return self.select("students", order="student_id.asc", strict=strict)

    def clear_students(self) -> None:
        if not self.enabled:
            return
        # Delete rows with a non-empty primary key. Supabase REST does not allow a table-wide delete without a filter.
        self.request_json(
            "DELETE",
            "students",
            extra_query="student_id=neq.__none__",
            prefer="",
            strict=True,
        )

    def sync_cases(self, cases: List[dict]) -> None:
        if not cases:
            return
        payload = [
            {
                "student_id": c.get("student_id"),
                "student_name": c.get("student_name"),
                "attendance": c.get("attendance"),
                "marks": c.get("marks"),
                "fee_status": c.get("fee_status"),
                "risk_level": c.get("risk_level"),
                "risk_probability": c.get("risk_probability"),
                "parent_phone": c.get("parent_phone"),
                "student_phone": c.get("student_phone"),
                "case_status": c.get("case_status"),
                "priority_score": c.get("priority_score"),
                "mentor_id": c.get("mentor_id"),
                "last_contacted_at": c.get("last_contacted_at"),
                "next_follow_up_at": c.get("next_follow_up_at"),
                "created_at": c.get("created_at"),
                "updated_at": c.get("updated_at"),
            }
            for c in cases
        ]
        # De-duplicate by student_id to avoid upsert conflicts within a single bulk payload.
        dedup_by_student: Dict[object, dict] = {}
        for row in payload:
            sid = row.get("student_id")
            if sid:
                dedup_by_student[sid] = row
        payload = list(dedup_by_student.values())

        if self.enabled:
            # Ensure parent student rows exist first to satisfy FK on student_cases.student_id.
            student_seed = [
                {
                    "student_id": row.get("student_id"),
                    "name": row.get("student_name"),
                    "attendance": row.get("attendance"),
                    "marks": row.get("marks"),
                    "fee_status": row.get("fee_status"),
                    "risk_level": row.get("risk_level"),
                    "risk_probability": row.get("risk_probability"),
                    "parent_phone": row.get("parent_phone"),
                    "student_phone": row.get("student_phone"),
                }
                for row in payload
                if row.get("student_id")
            ]
            if student_seed:
                self.upsert("students", student_seed, "student_id")

            # Prevent foreign key conflicts on mentor_id by nulling unknown mentor references.
            mentor_rows = self.select("mentors", strict=False)
            valid_mentor_ids = {m.get("id") for m in mentor_rows}
            if valid_mentor_ids:
                for row in payload:
                    if row.get("mentor_id") not in valid_mentor_ids:
                        row["mentor_id"] = None
            else:
                for row in payload:
                    row["mentor_id"] = None

            # Upsert by student_id (unique key) to avoid conflicts with identity id columns.
            self.upsert("student_cases", payload, "student_id")
            return
        self._request("POST", "student_cases", payload)

    def sync_alerts(self, alerts: List[dict]) -> None:
        if not alerts:
            return
        payload = [
            {
                "case_id": a.get("case_id"),
                "recipient_type": a.get("recipient_type"),
                "recipient_name": a.get("recipient_name"),
                "recipient_phone": a.get("recipient_phone"),
                "channel": a.get("channel"),
                "message": a.get("message"),
                "delivery_status": a.get("delivery_status"),
                "provider": a.get("provider"),
                "provider_message_id": a.get("provider_message_id"),
                "error_message": a.get("error_message"),
                "created_at": a.get("created_at"),
            }
            for a in alerts
        ]
        self._request("POST", "alerts_log", payload)
