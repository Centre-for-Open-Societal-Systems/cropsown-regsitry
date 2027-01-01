#!/usr/bin/env python3
"""HTTP stand-in for Crop clean-install sample-loader checks.

Runs inside the staff-api test image (registry-reference-tests) against the
disposable PostgreSQL database and calls the real Crop extension save and
submit services (CropIntakeService, RequiredFieldsMixin, and every registered
G2PRegisterDomainService* validator including field_rules and cross-section
checks).

Stands in only for external services absent from the GitHub checks job:
  - Staff IAM / Keycloak login handshake (start_authentication_transaction,
    kc-form-login, callback, X-Access-Token cookie)
  - AWE approval task queue (list_my_tasks, claim_task, submit_task_decision)
  - Post-approval ingestion into g2p_register_* (after running the real
    CropIntakeService.approval_hold check), assigning placeholder CS- IDs whose
    format and uniqueness are NOT proven for the real ID Generator service
  - Master Data attribute code-list checks (REGISTRY_CORE_VALIDATE_ATTRIBUTE_VALUES=false)
  - super().finalize_submission_with_session (Keycloak service_bearer and AWE submit)

Fails hard if the real CropIntakeService is not registered or if any save or
submit check raises. Logs only startup status and counts, never personal data.
"""
from __future__ import annotations

import argparse
import asyncio
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib
import json
import os
from pathlib import Path
import re
import sys
import threading
from urllib.parse import parse_qs, urlparse
import uuid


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


def _init_extension(ext_src: Path, db_url: str):
    """Initialize the real Crop extension and bind async SQLAlchemy to the owned DB."""
    os.environ["REGISTRY_EXTENSION_MODULE"] = "openg2p_registry_cropsown_extension"
    os.environ["REGISTRY_CORE_VALIDATE_ATTRIBUTE_VALUES"] = "false"
    os.environ["REGISTRY_CORE_APPLICATION_REFERENCE_FORMAT"] = "{DATE:%Y%b%d|upper}-{SECONDS:5}{RAND:6}"
    if str(ext_src) not in sys.path:
        sys.path.insert(0, str(ext_src))
    sys.modules["openg2p_registry_extensions"] = importlib.import_module("openg2p_registry_cropsown_extension")
    importlib.import_module("openg2p_registry_staff_api.config").Settings.get_config()
    importlib.import_module("openg2p_registry_extensions.app").Initializer()

    from openg2p_fastapi_common.context import dbengine
    from openg2p_registry_core.services.intake_form_data_service import G2PIntakeFormDataService
    from openg2p_registry_extensions.register_domain.services.crop_intake_service import (
        CropIntakeService,
        farmer_gate,
    )
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    engine = create_async_engine(db_url, future=True)
    dbengine.set(engine)
    sessions = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    service = G2PIntakeFormDataService.get_component()
    if not isinstance(service, CropIntakeService):
        raise RuntimeError(f"Expected CropIntakeService to be registered, got {type(service).__name__}")
    return engine, sessions, service, farmer_gate


class StandinState:
    def __init__(
        self,
        *,
        base_url: str,
        ext_src: Path,
        db_url: str,
        password: str,
        approver_1: str,
        approver_2: str,
    ):
        self.base_url = base_url.rstrip("/")
        self.password = password
        self.approvers = (approver_1, approver_2)
        self.lock = threading.Lock()

        self.engine, self.sessions, self.intake_service, self.farmer_gate = _init_extension(ext_src, db_url)
        self._table_columns: dict[str, dict[str, dict]] = {}
        self._table_pks: dict[str, list[str]] = {}

        # Dedicated event loop thread keeps asyncpg connections on one loop.
        self._loop = asyncio.new_event_loop()
        self._loop_thread = threading.Thread(target=self._run_loop, daemon=True)
        self._loop_thread.start()

        self.tokens: dict[str, str] = {}
        self.tasks: dict[str, dict] = {}
        self.errors: list[dict[str, str]] = []
        self.next_cs_seq = 1
        self.stats = self._empty_stats()

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    def run_async(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(timeout=60)

    @staticmethod
    def _empty_stats() -> dict[str, int]:
        return {
            "iam_logins": 0,
            "save_calls": 0,
            "real_save_checks": 0,
            "finalize_calls": 0,
            "real_finalize_checks": 0,
            "list_tasks_calls": 0,
            "claim_calls": 0,
            "decision_calls": 0,
            "real_approval_hold_checks": 0,
            "crop_sowns_ingested": 0,
        }

    def record_error(self, path: str, section_id: str, exc: Exception) -> None:
        msg = re.sub(r"\d{9,16}", "<num>", str(exc))[:300]
        with self.lock:
            self.errors.append({"path": path, "section_id": section_id, "type": type(exc).__name__, "message": msg})

    def reset_stats(self) -> None:
        with self.lock:
            self.stats = self._empty_stats()
            self.errors = []

    async def _columns_of(self, session, table: str) -> dict[str, dict]:
        from sqlalchemy import text

        if table not in self._table_columns:
            res = await session.execute(
                text(
                    "SELECT column_name, data_type, is_nullable, column_default, character_maximum_length "
                    "FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = :t"
                ),
                {"t": table},
            )
            self._table_columns[table] = {
                row[0]: {
                    "data_type": row[1],
                    "nullable": row[2] == "YES",
                    "default": row[3],
                    "max_len": row[4],
                }
                for row in res.fetchall()
            }
        return self._table_columns[table]

    async def _primary_keys_of(self, session, table: str) -> list[str]:
        from sqlalchemy import text

        if table not in self._table_pks:
            res = await session.execute(
                text(
                    "SELECT a.attname FROM pg_index i "
                    "JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) "
                    "WHERE i.indrelid = CAST(:t AS regclass) AND i.indisprimary "
                    "ORDER BY a.attnum"
                ),
                {"t": f'public."{table}"'},
            )
            self._table_pks[table] = [row[0] for row in res.fetchall()]
        return self._table_pks[table]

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
            s = str(value)
            return s[: meta["max_len"]] if meta["max_len"] is not None else s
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
        return val[: meta["max_len"]] if meta["max_len"] is not None else val

    async def _save_section_async(self, payload: dict, username: str) -> str:
        submission_id = payload.get("submission_id")
        async with self.sessions.begin() as session:
            submission = await self.intake_service.save_intake_form_submission_with_session(
                submission_id,
                payload["section_id"],
                payload.get("section_payload") or [],
                payload["section_register_id"],
                str(payload["form_id"]),
                str(payload["register_id"]),
                username,
                session,
                documents=None,
            )
            if submission_id is None:
                # Core's default format can collide when two submissions save in the same second.
                submission.application_reference = "SAMPLE-" + uuid.uuid4().hex[:16]
                await session.flush()
            self.stats["real_save_checks"] += 1
            return str(submission.submission_id)

    async def _finalize_submission_async(self, payload: dict) -> None:
        from sqlalchemy import text

        submission_id = str(payload["submission_id"])
        async with self.sessions.begin() as session:
            await self.intake_service.ensure_form_complete(submission_id, session)
            validation = await self.intake_service.validate_submission_for_approval_with_session(
                submission_id, session
            )
            if not validation.is_valid:
                raise ValueError("; ".join(issue.message for issue in validation.issues))
            row, sections = await self.intake_service._crop_root(submission_id, session)
            if row is None:
                raise RuntimeError(f"Expected Crop Sown root row for submission {submission_id}")
            await self.intake_service._fill_farmer_name(row, session)
            season_problem = self.intake_service._season_problem(row, sections)
            if season_problem:
                raise ValueError(season_problem[1])
            held = await self.farmer_gate(session, row.farmer_id, row.fayda_fan_id, ask=False)
            if held:
                raise ValueError(held)
            await session.execute(
                text(
                    "UPDATE g2p_intake_form_submissions "
                    "SET draft_status = 'FINAL', approval_status = 'PENDING' "
                    "WHERE submission_id = :sid"
                ),
                {"sid": submission_id},
            )
            self.stats["real_finalize_checks"] += 1

        task_id = str(uuid.uuid4())
        self.tasks[task_id] = {
            "id": task_id,
            "artifact_id": submission_id,
            "artifact_type": "registry.intake_form",
            "stage_order": 1,
            "status": "open",
        }

    async def _upsert_row_async(self, session, table: str, values: dict, now: datetime) -> None:
        from sqlalchemy import text

        cols_meta = await self._columns_of(session, table)
        row: dict = {}
        for col, val in values.items():
            if col in cols_meta:
                row[col] = self._coerce_value(val, cols_meta[col])
        for col, meta in cols_meta.items():
            if col not in row and not meta["nullable"] and meta["default"] is None:
                row[col] = self._default_for_required(meta, now)

        def placeholder(col: str, pname: str) -> str:
            dtype = cols_meta[col]["data_type"]
            if dtype in ("json", "jsonb"):
                return f"CAST(:{pname} AS {dtype})"
            return f":{pname}"

        pk_cols = await self._primary_keys_of(session, table)
        if pk_cols and all(c in values for c in pk_cols):
            match_cols = pk_cols
        elif "submission_id" in cols_meta and "submission_id" in values:
            match_cols = ["submission_id", "internal_record_id"]
        else:
            match_cols = ["internal_record_id"]

        params = {f"p_{c}": row[c] for c in row}
        where_sql = " AND ".join(f'"{c}" = {placeholder(c, f"p_{c}")}' for c in match_cols)
        update_cols = [c for c in values if c in cols_meta and c not in match_cols]
        if update_cols:
            set_sql = ", ".join(f'"{c}" = {placeholder(c, f"p_{c}")}' for c in update_cols)
            res = await session.execute(
                text(f'UPDATE "public"."{table}" SET {set_sql} WHERE {where_sql}'),
                params,
            )
            if res.rowcount and res.rowcount > 0:
                return
        else:
            res = await session.execute(
                text(f'SELECT 1 FROM "public"."{table}" WHERE {where_sql}'),
                params,
            )
            if res.fetchone() is not None:
                return

        columns = list(row.keys())
        col_sql = ", ".join(f'"{c}"' for c in columns)
        val_sql = ", ".join(placeholder(c, f"p_{c}") for c in columns)
        await session.execute(
            text(f'INSERT INTO "public"."{table}" ({col_sql}) VALUES ({val_sql})'),
            params,
        )

    async def _approve_and_ingest_async(self, submission_id: str, approved_by: str) -> None:
        from sqlalchemy import text

        now = datetime.now(timezone.utc).replace(tzinfo=None)
        async with self.sessions.begin() as session:
            held = await self.intake_service.approval_hold(submission_id, session, ask=False)
            self.stats["real_approval_hold_checks"] += 1
            if held:
                raise ValueError(held)

            for intake_table, register_table in INGEST_ORDER:
                intake_cols = await self._columns_of(session, intake_table)
                reg_cols = await self._columns_of(session, register_table)
                shared = [c for c in intake_cols if c in reg_cols]
                shared_sql = ", ".join(f'"{c}"' for c in shared)
                res = await session.execute(
                    text(f'SELECT {shared_sql} FROM "public"."{intake_table}" WHERE submission_id = :sid'),
                    {"sid": submission_id},
                )
                for raw_values in res.fetchall():
                    data = dict(zip(shared, raw_values))
                    data["record_status"] = "ACTIVE"
                    data["last_approved_by"] = approved_by
                    data["last_approved_at"] = now
                    if register_table == "g2p_register_crop_sowns":
                        fid = data.get("functional_record_id") or ""
                        if not fid or str(fid).startswith("TEMP-"):
                            # Placeholder stand-in ID; does not prove real ID Generator format or uniqueness.
                            data["functional_record_id"] = f"CS-STANDIN-{self.next_cs_seq:07d}"
                            self.next_cs_seq += 1
                    await self._upsert_row_async(session, register_table, data, now)
                    if register_table == "g2p_register_crop_sowns":
                        self.stats["crop_sowns_ingested"] += 1

            await session.execute(
                text(
                    "UPDATE g2p_intake_form_submissions "
                    "SET approval_status = 'APPROVED', approved_at = :now, "
                    "register_ingest_process_status = 'PROCESSED' "
                    "WHERE submission_id = :sid"
                ),
                {"now": now, "sid": submission_id},
            )

    def save_section(self, payload: dict, username: str) -> str:
        return self.run_async(self._save_section_async(payload, username))

    def finalize_submission(self, payload: dict) -> None:
        self.run_async(self._finalize_submission_async(payload))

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
        self.run_async(self._approve_and_ingest_async(submission_id, username))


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
            if path == "/__errors__":
                with state.lock:
                    self._send_json(200, {"errors": list(state.errors)})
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
                state.record_error(path, str(payload.get("section_id") or ""), exc)
                self._send_json(400, _error_envelope("STANDIN-400", f"{type(exc).__name__}: {exc}"))
                return

            self._send_json(404, _error_envelope("STANDIN-404", f"Unknown path {path}"))

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--ext-src", required=True)
    args = parser.parse_args()

    host = os.environ["PGHOST"]
    port = os.environ.get("PGPORT", "5432")
    dbname = os.environ["PGDATABASE"]
    user = os.environ["PGUSER"]
    password = os.environ.get("PGPASSWORD", "")
    db_url = f"postgresql+asyncpg://{user}:{password}@{host}:{port}/{dbname}"

    state = StandinState(
        base_url=args.base_url,
        ext_src=Path(args.ext_src),
        db_url=db_url,
        password=os.environ.get("INTAKE_SEED_PASSWORD", "standin-password"),
        approver_1=os.environ.get("INTAKE_SEED_APPROVER_1", "alex.carter"),
        approver_2=os.environ.get("INTAKE_SEED_APPROVER_2", "nina.patel"),
    )
    server = ThreadingHTTPServer((args.bind, args.port), make_handler(state))
    print(f"standin listening on {args.bind}:{args.port} (base_url={args.base_url})", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
