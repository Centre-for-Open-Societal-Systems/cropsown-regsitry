#!/usr/bin/env python3
"""Standard-library HTTP stand-in for Crop clean-install sample-loader checks.

Stands in for external services absent from the GitHub Actions checks job:
  - Staff IAM / Keycloak login handshake (start_authentication_transaction,
    kc-form-login, callback, X-Access-Token cookie)
  - Staff API intake save/finalize, AWE two-stage approval tasks (open/claimed,
    paged), and post-approval ingestion into the real PostgreSQL database

Every intake save and finalize is validated with the Crop extension's own
required_fields.section_problems() evaluator against the real seeded form
metadata in PostgreSQL. Missing required_fields.py or missing section metadata
fails hard rather than skipping checks.

Logs only counts and startup status, never sample names, phone numbers,
Fayda numbers, or passwords.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import sys
import threading
from urllib.parse import parse_qs, urlparse
import uuid

import psycopg2

# Section ID -> (intake table, register table, is_list)
SECTION_TABLES: dict[str, tuple[str, str, bool]] = {
    "crop_farmer_lookup": ("g2p_intake_form_crop_sowns", "g2p_register_crop_sowns", False),
    "cropsown_intake_season_section_01": ("g2p_intake_form_crop_sowns", "g2p_register_crop_sowns", False),
    "cropsown_common_intake_season_section_01": ("g2p_intake_form_crop_sowns", "g2p_register_crop_sowns", False),
    "cropsown_planning_details_section_01": ("g2p_intake_form_plannings", "g2p_register_plannings", True),
    "cropsown_cluster_details_section_01": ("g2p_intake_form_clusters", "g2p_register_clusters", True),
    "cropsown_cultivation_details_section_01": ("g2p_intake_form_cultivations", "g2p_register_cultivations", True),
    "cropsown_cultivation_cluster_details_section_01": (
        "g2p_intake_form_cultivation_clusters",
        "g2p_register_cultivation_clusters",
        True,
    ),
    "cropsown_sowing_details_section_01": ("g2p_intake_form_sowings", "g2p_register_sowings", True),
    "cropsown_infestation_details_section_01": ("g2p_intake_form_infestations", "g2p_register_infestations", True),
    "cropsown_harvest_details_section_01": ("g2p_intake_form_harvests", "g2p_register_harvests", True),
}

INGEST_ORDER: tuple[tuple[str, str], ...] = (
    ("g2p_intake_form_crop_sowns", "g2p_register_crop_sowns"),
    ("g2p_intake_form_plannings", "g2p_register_plannings"),
    ("g2p_intake_form_clusters", "g2p_register_clusters"),
    ("g2p_intake_form_cultivations", "g2p_register_cultivations"),
    ("g2p_intake_form_cultivation_clusters", "g2p_register_cultivation_clusters"),
    ("g2p_intake_form_sowings", "g2p_register_sowings"),
    ("g2p_intake_form_infestations", "g2p_register_infestations"),
    ("g2p_intake_form_harvests", "g2p_register_harvests"),
)


def _load_required_fields(path: Path):
    if not path.is_file():
        raise RuntimeError(f"required_fields.py is required for sample-loader validation; not found at {path}")
    spec = importlib.util.spec_from_file_location("standin_crop_required_fields", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["standin_crop_required_fields"] = module
    spec.loader.exec_module(module)
    if not hasattr(module, "section_problems"):
        raise RuntimeError(f"required_fields.py at {path} does not export section_problems")
    return module


class StandinState:
    def __init__(
        self,
        *,
        base_url: str,
        pg_kwargs: dict,
        password: str,
        approver_1: str,
        approver_2: str,
        required_fields_path: Path,
    ):
        self.base_url = base_url.rstrip("/")
        self.pg_kwargs = pg_kwargs
        self.password = password
        self.approvers = (approver_1, approver_2)
        self.lock = threading.Lock()
        self.required_fields = _load_required_fields(required_fields_path)

        self._table_columns: dict[str, dict[str, dict]] = {}
        self._table_pks: dict[str, list[str]] = {}
        self._form_sections_cache: dict[str, list[dict]] = {}
        self._messages: dict | None = None

        self.tokens: dict[str, str] = {}
        self.tasks: dict[str, dict] = {}
        self.submissions: dict[str, dict] = {}
        self.next_cs_id = 1
        self.stats = self._empty_stats()

    @staticmethod
    def _empty_stats() -> dict[str, int]:
        return {
            "iam_logins": 0,
            "save_calls": 0,
            "finalize_calls": 0,
            "required_field_checks": 0,
            "list_tasks_calls": 0,
            "claim_calls": 0,
            "decision_calls": 0,
            "crop_sowns_ingested": 0,
        }

    def reset_stats(self) -> None:
        with self.lock:
            self.stats = self._empty_stats()

    def connect(self):
        return psycopg2.connect(**self.pg_kwargs)

    def _columns_of(self, conn, table: str) -> dict[str, dict]:
        if table not in self._table_columns:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT column_name, data_type, is_nullable, column_default, character_maximum_length "
                    "FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = %s",
                    (table,),
                )
                self._table_columns[table] = {
                    row[0]: {
                        "data_type": row[1],
                        "nullable": row[2] == "YES",
                        "default": row[3],
                        "max_len": row[4],
                    }
                    for row in cur.fetchall()
                }
        return self._table_columns[table]

    def _primary_keys_of(self, conn, table: str) -> list[str]:
        if table not in self._table_pks:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT a.attname FROM pg_index i "
                    "JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) "
                    "WHERE i.indrelid = %s::regclass AND i.indisprimary "
                    "ORDER BY a.attnum",
                    (f'public."{table}"',),
                )
                self._table_pks[table] = [row[0] for row in cur.fetchall()]
        return self._table_pks[table]

    def _default_messages(self, conn) -> dict:
        if self._messages is None:
            with conn.cursor() as cur:
                cur.execute("SELECT domain_translation FROM registry_languages WHERE is_default LIMIT 1")
                row = cur.fetchone()
            raw = row[0] if row else None
            parsed = json.loads(raw) if isinstance(raw, str) else raw
            self._messages = parsed if isinstance(parsed, dict) else {}
        return self._messages

    def _form_sections(self, conn, form_id: str) -> list[dict]:
        if form_id not in self._form_sections_cache:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT s.section_id, s.section_register_id, s.is_list, s.section_ui_schema "
                    "FROM g2p_intake_form_ui_tabs t "
                    "JOIN g2p_intake_form_ui_tab_sections ts ON ts.tab_id = t.tab_id "
                    "JOIN g2p_register_sections s ON s.section_id = ts.section_id "
                    "WHERE t.form_id = %s "
                    "ORDER BY t.tab_order, ts.section_order",
                    (form_id,),
                )
                sections = []
                for sec_id, reg_id, is_list, schema in cur.fetchall():
                    if isinstance(schema, str):
                        schema = json.loads(schema)
                    sections.append(
                        {
                            "section_id": str(sec_id),
                            "register_id": str(reg_id),
                            "is_list": bool(is_list),
                            "schema": schema,
                        }
                    )
                self._form_sections_cache[form_id] = sections
        return self._form_sections_cache[form_id]

    @staticmethod
    def _coerce_value(value, meta: dict):
        if value is None:
            return None
        dtype = meta["data_type"]
        if dtype in ("json", "jsonb"):
            return json.dumps(value) if not isinstance(value, str) else value
        if dtype == "boolean":
            if isinstance(value, bool):
                return value
            return str(value).lower() in ("true", "1", "yes")
        if dtype in ("character varying", "character", "text"):
            text = str(value)
            if meta["max_len"] is not None:
                text = text[: meta["max_len"]]
            return text
        return value

    @staticmethod
    def _default_for_required(meta: dict, now: datetime):
        dtype = meta["data_type"]
        if dtype in ("timestamp without time zone", "timestamp with time zone"):
            return now
        if dtype == "date":
            return date(2027, 1, 1)
        if dtype == "boolean":
            return False
        if dtype in ("integer", "bigint", "smallint", "numeric", "double precision", "real"):
            return 0
        if dtype in ("json", "jsonb"):
            return "{}"
        if dtype == "uuid":
            return str(uuid.uuid4())
        val = f"s_{uuid.uuid4().hex[:12]}"
        if meta["max_len"] is not None:
            val = val[: meta["max_len"]]
        return val

    def _upsert_row(self, conn, table: str, values: dict, now: datetime) -> None:
        cols_meta = self._columns_of(conn, table)
        if not cols_meta:
            raise RuntimeError(f"Table {table} does not exist")
        row: dict = {}
        for col, val in values.items():
            if col in cols_meta:
                row[col] = self._coerce_value(val, cols_meta[col])
        for col, meta in cols_meta.items():
            if col not in row and not meta["nullable"] and meta["default"] is None:
                row[col] = self._default_for_required(meta, now)
        if "internal_record_id" not in row:
            raise RuntimeError(f"Missing internal_record_id for {table}")

        pk_cols = self._primary_keys_of(conn, table)
        if pk_cols and all(c in values for c in pk_cols):
            match_cols = pk_cols
        elif "submission_id" in cols_meta and "submission_id" in values:
            match_cols = ["submission_id", "internal_record_id"]
        else:
            match_cols = ["internal_record_id"]

        update_cols = [c for c in values if c in cols_meta and c not in match_cols]
        where_sql = " AND ".join(f'"{c}" = %s' for c in match_cols)
        where_params = [row[c] for c in match_cols]
        with conn.cursor() as cur:
            if update_cols:
                set_sql = ", ".join(f'"{c}" = %s' for c in update_cols)
                cur.execute(
                    f'UPDATE "public"."{table}" SET {set_sql} WHERE {where_sql}',
                    [row[c] for c in update_cols] + where_params,
                )
                if cur.rowcount > 0:
                    return
            else:
                cur.execute(f'SELECT 1 FROM "public"."{table}" WHERE {where_sql}', where_params)
                if cur.fetchone() is not None:
                    return
            columns = list(row.keys())
            col_sql = ", ".join(f'"{c}"' for c in columns)
            placeholders = ", ".join(["%s"] * len(columns))
            cur.execute(
                f'INSERT INTO "public"."{table}" ({col_sql}) VALUES ({placeholders})',
                [row[c] for c in columns],
            )

    def _allocate_cs_id(self, conn) -> str:
        while True:
            candidate = f"CS-{self.next_cs_id:010d}"
            self.next_cs_id += 1
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT 1 FROM public.g2p_register_crop_sowns WHERE functional_record_id = %s",
                    (candidate,),
                )
                if cur.fetchone() is None:
                    return candidate

    def save_section(self, payload: dict, username: str) -> str:
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        section_id = payload["section_id"]
        if section_id not in SECTION_TABLES:
            raise ValueError(f"Unsupported section: {section_id}")
        intake_table, _, is_list = SECTION_TABLES[section_id]
        form_id = str(payload["form_id"])
        register_id = str(payload["register_id"])
        rows = payload.get("section_payload") or []
        submission_id = payload.get("submission_id") or str(uuid.uuid4())

        with closing(self.connect()) as conn:
            conn.autocommit = False
            try:
                sub_cols = self._columns_of(conn, "g2p_intake_form_submissions")
                sub_row = {
                    "submission_id": submission_id,
                    "submission_reference": f"CS-STANDIN-{submission_id[:10]}",
                    "register_id": register_id,
                    "form_id": form_id,
                    "draft_status": "DRAFT",
                    "approval_status": "PENDING",
                    "register_ingest_process_status": "PENDING",
                    "created_by": username,
                    "created_at": now,
                }
                for col, meta in sub_cols.items():
                    if col not in sub_row and not meta["nullable"] and meta["default"] is None:
                        sub_row[col] = self._default_for_required(meta, now)
                cols = [c for c in sub_row if c in sub_cols]
                col_sql = ", ".join(f'"{c}"' for c in cols)
                placeholders = ", ".join(["%s"] * len(cols))
                with conn.cursor() as cur:
                    cur.execute(
                        f'INSERT INTO "public"."g2p_intake_form_submissions" '
                        f"({col_sql}) VALUES ({placeholders}) "
                        'ON CONFLICT ("submission_id") DO NOTHING',
                        [self._coerce_value(sub_row[c], sub_cols[c]) for c in cols],
                    )

                if is_list:
                    with conn.cursor() as cur:
                        cur.execute(
                            f'DELETE FROM "public"."{intake_table}" WHERE submission_id = %s',
                            (submission_id,),
                        )

                for raw_row in rows:
                    row_values = {
                        **raw_row,
                        "submission_id": submission_id,
                        "record_status": "ACTIVE",
                        "created_by": username,
                        "created_at": now,
                    }
                    if not raw_row.get("functional_record_id"):
                        row_values["functional_record_id"] = "TEMP-" + str(raw_row["internal_record_id"])[:8]
                    self._upsert_row(conn, intake_table, row_values, now)

                sub_state = self.submissions.setdefault(
                    submission_id,
                    {"form_id": form_id, "register_id": register_id, "sections": {}, "single_rows": {}},
                )
                form_sections = self._form_sections(conn, form_id)
                sec_meta = next((s for s in form_sections if s["section_id"] == section_id), None)
                if not sec_meta:
                    raise RuntimeError(f"Section {section_id} not found in seeded form metadata for {form_id}")

                sec_reg = sec_meta["register_id"]
                if is_list:
                    sub_state["sections"][section_id] = list(rows)
                else:
                    prev = sub_state["single_rows"].get(sec_reg) or {}
                    merged = {**prev, **(rows[0] if rows else {})}
                    sub_state["single_rows"][sec_reg] = merged
                    sub_state["sections"][section_id] = [merged]

                self.stats["required_field_checks"] += 1
                problems = self.required_fields.section_problems(
                    sec_meta["schema"],
                    sec_meta["is_list"],
                    sub_state["sections"][section_id],
                    sub_state["single_rows"],
                    messages=self._default_messages(conn),
                    fallback_title=section_id,
                )
                if problems:
                    raise ValueError("; ".join(problems))

                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return submission_id

    def finalize_submission(self, payload: dict) -> None:
        submission_id = str(payload["submission_id"])
        with closing(self.connect()) as conn:
            conn.autocommit = False
            try:
                sub_state = self.submissions.get(submission_id)
                if not sub_state:
                    raise RuntimeError(f"Submission {submission_id} was not saved through the stand-in")
                form_sections = self._form_sections(conn, sub_state["form_id"])
                messages = self._default_messages(conn)
                for sec_meta in form_sections:
                    sec_id = sec_meta["section_id"]
                    if sec_id not in sub_state["sections"]:
                        continue
                    self.stats["required_field_checks"] += 1
                    problems = self.required_fields.section_problems(
                        sec_meta["schema"],
                        sec_meta["is_list"],
                        sub_state["sections"][sec_id],
                        sub_state["single_rows"],
                        messages=messages,
                        fallback_title=sec_id,
                    )
                    if problems:
                        raise ValueError("; ".join(problems))

                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE g2p_intake_form_submissions "
                        "SET draft_status = 'FINAL', approval_status = 'PENDING' "
                        "WHERE submission_id = %s",
                        (submission_id,),
                    )
                conn.commit()
            except Exception:
                conn.rollback()
                raise

        task_id = str(uuid.uuid4())
        self.tasks[task_id] = {
            "id": task_id,
            "artifact_id": submission_id,
            "artifact_type": "registry.intake_form",
            "stage_order": 1,
            "status": "open",
        }

    def list_tasks(self, username: str, payload: dict) -> list[dict]:
        wanted_artifact = payload.get("artifact_type")
        wanted_status = payload.get("status")
        page = max(1, int(payload.get("page") or 1))
        page_size = max(1, int(payload.get("page_size") or 100))
        items = []
        for task in self.tasks.values():
            if wanted_status and task["status"] != wanted_status:
                continue
            if wanted_artifact and task["artifact_type"] != wanted_artifact:
                continue
            stage = task["stage_order"]
            if self.approvers[stage - 1] == username:
                items.append(dict(task))
        start = (page - 1) * page_size
        return items[start : start + page_size]

    def claim_task(self, task_id: str) -> None:
        task = self.tasks.get(task_id)
        if task is None:
            raise ValueError(f"Unknown task {task_id}")
        task["status"] = "claimed"

    def submit_decision(self, username: str, payload: dict) -> None:
        task_id = str(payload["task_id"])
        stage = int(payload["current_stage"])
        if payload.get("action") != "approve":
            raise ValueError(f"Unsupported action: {payload.get('action')}")
        task = self.tasks.pop(task_id, None)
        if task is None:
            raise ValueError(f"Unknown task {task_id}")
        if self.approvers[stage - 1] != username:
            raise PermissionError(f"User {username} is not approver for stage {stage}")
        submission_id = task["artifact_id"]
        if stage < len(self.approvers):
            next_id = str(uuid.uuid4())
            self.tasks[next_id] = {
                "id": next_id,
                "artifact_id": submission_id,
                "artifact_type": "registry.intake_form",
                "stage_order": stage + 1,
                "status": "open",
            }
            return
        self._approve_and_ingest(submission_id, username)

    def _approve_and_ingest(self, submission_id: str, approved_by: str) -> None:
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        with closing(self.connect()) as conn:
            conn.autocommit = False
            try:
                for intake_table, register_table in INGEST_ORDER:
                    intake_cols = self._columns_of(conn, intake_table)
                    reg_cols = self._columns_of(conn, register_table)
                    shared = [c for c in intake_cols if c in reg_cols]
                    shared_sql = ", ".join(f'"{c}"' for c in shared)
                    with conn.cursor() as cur:
                        cur.execute(
                            f'SELECT {shared_sql} FROM "public"."{intake_table}" WHERE submission_id = %s',
                            (submission_id,),
                        )
                        rows = cur.fetchall()
                    for raw_values in rows:
                        data = dict(zip(shared, raw_values))
                        data["record_status"] = "ACTIVE"
                        data["last_approved_by"] = approved_by
                        data["last_approved_at"] = now
                        if register_table == "g2p_register_crop_sowns":
                            fid = data.get("functional_record_id") or ""
                            if not fid or str(fid).startswith("TEMP-"):
                                data["functional_record_id"] = self._allocate_cs_id(conn)
                        self._upsert_row(conn, register_table, data, now)
                        if register_table == "g2p_register_crop_sowns":
                            self.stats["crop_sowns_ingested"] += 1

                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE g2p_intake_form_submissions "
                        "SET approval_status = 'APPROVED', approved_at = %s, "
                        "register_ingest_process_status = 'PROCESSED' "
                        "WHERE submission_id = %s",
                        (now, submission_id),
                    )
                conn.commit()
            except Exception:
                conn.rollback()
                raise


def _envelope(payload: dict | None) -> dict:
    return {
        "response_header": {"response_status": "SUCCESS"},
        "response_body": {"response_payload": payload if payload is not None else {}},
    }


def _error_envelope(code: str, message: str) -> dict:
    return {
        "response_header": {
            "response_status": "ERROR",
            "response_error_code": code,
            "response_error_message": message,
        },
        "response_body": {},
    }


def make_handler(state: StandinState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):  # noqa: A002
            return

        def _send_json(self, status: int, body: dict) -> None:
            raw = json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _send_html(self, status: int, html_body: str) -> None:
            raw = html_body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _auth_user(self) -> str | None:
            auth = self.headers.get("Authorization") or ""
            if auth.startswith("Bearer "):
                return state.tokens.get(auth[len("Bearer ") :].strip())
            return None

        def _read_body(self) -> bytes:
            length = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(length) if length else b""

        def do_GET(self):  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)
            if path == "/__health__":
                self._send_json(200, {"ok": True})
                return
            if path == "/__stats__":
                with state.lock:
                    self._send_json(200, dict(state.stats))
                return
            if path == "/kc/auth":
                form = (
                    f'<form id="kc-form-login" action="{state.base_url}/kc/login" method="POST">'
                    '<input name="username"><input name="password"></form>'
                )
                self._send_html(200, f"<html><body>{form}</body></html>")
                return
            if path == "/auth/callback":
                token = (qs.get("token") or [""])[0]
                if not token or token not in state.tokens:
                    self._send_json(401, {"error": "invalid session token"})
                    return
                self.send_response(302)
                self.send_header("Location", "/en")
                self.send_header("Set-Cookie", f"X-Access-Token={token}; Path=/")
                self.end_headers()
                return
            self._send_json(404, {"error": "not found"})

        def do_POST(self):  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            raw = self._read_body()

            if path == "/__reset_stats__":
                state.reset_stats()
                self._send_json(200, {"ok": True})
                return

            if path == "/auth/start_authentication_transaction":
                self._send_json(200, {"redirectUrl": f"{state.base_url}/kc/auth?state=standin"})
                return

            if path == "/kc/login":
                params = parse_qs(raw.decode("utf-8", "replace"))
                username = (params.get("username") or [""])[0]
                password = (params.get("password") or [""])[0]
                if not username or password != state.password:
                    self._send_html(200, '<div class="kc-feedback-text">Invalid credentials</div>')
                    return
                token = uuid.uuid4().hex
                with state.lock:
                    state.tokens[token] = username
                    state.stats["iam_logins"] += 1
                self.send_response(302)
                self.send_header("Location", f"{state.base_url}/auth/callback?token={token}")
                self.end_headers()
                return

            user = self._auth_user()
            if not user:
                self._send_json(401, _error_envelope("AUTH-401", "Missing or invalid token"))
                return

            req = json.loads(raw or b"{}")
            payload = (req.get("request_body") or {}).get("request_payload") or {}
            try:
                with state.lock:
                    if path == "/intake-form-data/save_intake_form_submission":
                        state.stats["save_calls"] += 1
                        sid = state.save_section(payload, user)
                        self._send_json(200, _envelope({"submission_id": sid}))
                        return
                    if path == "/intake-form-data/finalize_intake_form_submission":
                        state.stats["finalize_calls"] += 1
                        state.finalize_submission(payload)
                        self._send_json(200, _envelope({}))
                        return
                    if path == "/awe/list_my_tasks":
                        state.stats["list_tasks_calls"] += 1
                        items = state.list_tasks(user, payload)
                        self._send_json(200, _envelope({"data": {"items": items}}))
                        return
                    if path == "/awe/claim_task":
                        state.stats["claim_calls"] += 1
                        state.claim_task(str(payload["task_id"]))
                        self._send_json(200, _envelope({}))
                        return
                    if path == "/awe/submit_task_decision":
                        state.stats["decision_calls"] += 1
                        state.submit_decision(user, payload)
                        self._send_json(200, _envelope({}))
                        return
            except Exception as exc:
                self._send_json(400, _error_envelope("STANDIN-400", f"{type(exc).__name__}: {exc}"))
                return

            self._send_json(404, _error_envelope("STANDIN-404", f"Unknown path {path}"))

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--required-fields", required=True)
    args = parser.parse_args()

    pg_kwargs = {
        "host": os.environ["PGHOST"],
        "port": os.environ.get("PGPORT", "5432"),
        "dbname": os.environ["PGDATABASE"],
        "user": os.environ["PGUSER"],
        "password": os.environ.get("PGPASSWORD", ""),
    }
    state = StandinState(
        base_url=args.base_url,
        pg_kwargs=pg_kwargs,
        password=os.environ.get("INTAKE_SEED_PASSWORD", "standin-password"),
        approver_1=os.environ.get("INTAKE_SEED_APPROVER_1", "alex.carter"),
        approver_2=os.environ.get("INTAKE_SEED_APPROVER_2", "nina.patel"),
        required_fields_path=Path(args.required_fields),
    )
    server = ThreadingHTTPServer((args.bind, args.port), make_handler(state))
    print(f"standin listening on {args.bind}:{args.port} (base_url={args.base_url})", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
