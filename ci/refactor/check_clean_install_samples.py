"""Clean-install verification for Crop Sown on a disposable PostgreSQL database.

Part A (samples off):
  - Starts a fresh PostgreSQL 15 instance in an owned Docker network.
  - Runs the staff-api image's ``migrate`` command against the empty database.
  - Extracts ``/seed/meta_data`` from the db-seed image (building it if not
    present) and replays all SQL files twice with ``ON_ERROR_STOP=1``, asserting
    both passes succeed and leave identical table snapshots.
  - Verifies zero crop, cluster, farmer, or intake records exist.
  - Verifies all 10 approval policy bindings in
    ``g2p_registry_awe_policy_configurations`` and notes that the policy
    definition tables live in the separate AWE database.
  - Verifies a synthetic crop intake can be created and rolled back via the
    installed ORM models.

Parts B and C (samples on, through the unmodified load_sample_data.py):
  - Uses ``ci/refactor/sample_loader_standin.py`` inside the staff-api test
    image to run the real Crop extension save and submit checks
    (``CropIntakeService``, ``RequiredFieldsMixin``, and every registered
    ``G2PRegisterDomainService*`` validator) against PostgreSQL 15. Stands in
    only for external services absent from the GitHub checks job (Staff
    IAM/Keycloak, Redis/CSRF/JWT, AWE task queue, Celery ingestion, and
    placeholder ``CS-STANDIN-*`` IDs whose format/uniqueness are NOT proven
    for the real ID Generator).
  - Part B1: no farmers in ``g2p_register_farmers`` yet; every sample person is
    counted as waiting, nothing is entered, zero failures.
  - Part B2: sample farmers inserted with 10-digit ``FR-`` IDs; every stage
    intake is entered, checked by the real save/finalize/approval-hold rules,
    approved, and ingested, and child table counts match the pack.
  - Part C1: second load adds, changes, and deletes nothing (0 mutating calls,
    0 row diffs).
  - Part C2: unrelated non-sample records and a draft intake entered by another
    user for a sample person are untouched.
  - Part C3: rewritten pack copy gives every person and every
    ``da_mobile_number`` / ``supervisor_mobile_number`` a different invented
    number; 0 mutating calls, 0 row diffs, stored numbers stay the old ones.
  - Checksum sensitivity self-test: mutating one field of one unrelated row
    reports exactly one modified row, then restoring returns zero diffs.
  - Part C4: on a fresh template database holding last crop year's samples,
    running the unmodified loader for the current crop year reports plainly what
    is added and verifies no old row is changed or deleted.

Not proven (stand-in used):
  - Real Keycloak sign-in, JWT verification, Redis sessions, CSRF, and MinIO.
  - Real AWE policy evaluation, role checks, and webhook callback delivery.
  - Real Celery ingestion worker and ID Generator service.
  - Real Farmer Registry DCI search/sync (farmers are inserted directly for B2).
  - Full Helm chart hook ordering and non-Crop registries.

Never prints sample personal data or phone numbers to logs.
"""
from __future__ import annotations

import argparse
from datetime import date
import importlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[2]
DATABASE = "clean_install"
DATABASE_C4 = "clean_install_c4"
OWNER_LABEL = "oan.cropsown.clean-install.owner"

DOMAIN_TABLES = (
    "g2p_register_farmers",
    "g2p_register_crop_sowns",
    "g2p_register_plannings",
    "g2p_register_clusters",
    "g2p_register_cultivations",
    "g2p_register_cultivation_clusters",
    "g2p_register_sowings",
    "g2p_register_infestations",
    "g2p_register_harvests",
    "g2p_register_productions",
    "g2p_intake_form_submissions",
    "g2p_intake_form_farmers",
    "g2p_intake_form_crop_sowns",
    "g2p_intake_form_plannings",
    "g2p_intake_form_clusters",
    "g2p_intake_form_cultivations",
    "g2p_intake_form_cultivation_clusters",
    "g2p_intake_form_sowings",
    "g2p_intake_form_infestations",
    "g2p_intake_form_harvests",
    "g2p_intake_form_productions",
)

WRITABLE_TABLES = frozenset(
    {
        "g2p_intake_form_submissions",
        "g2p_intake_form_crop_sowns",
        "g2p_register_crop_sowns",
        "g2p_intake_form_plannings",
        "g2p_register_plannings",
        "g2p_intake_form_clusters",
        "g2p_register_clusters",
        "g2p_intake_form_cultivations",
        "g2p_register_cultivations",
        "g2p_intake_form_cultivation_clusters",
        "g2p_register_cultivation_clusters",
        "g2p_intake_form_sowings",
        "g2p_register_sowings",
        "g2p_intake_form_infestations",
        "g2p_register_infestations",
        "g2p_intake_form_harvests",
        "g2p_register_harvests",
    }
)

EXPECTED_BINDINGS = {
    "34e0fb1a-ca18-5a5e-a5d7-b80181daf491": ("INTAKE_FORM", "registry.intake_form", "registry.intake_form.cropsown.default"),
    "443011c9-9669-54b1-a610-048d7cbf2a9e": ("INTAKE_FORM", "registry.intake_form", "registry.intake_form.cropsown.default"),
    "45cbfacb-532e-5553-90b0-1c040222cda7": ("REGISTER", "registry.change_request", "registry.change_request.cropsown.default"),
    "536d68b8-c1d9-5d08-b778-9e99b46bc1cc": ("INTAKE_FORM", "registry.intake_form", "registry.intake_form.cropsown.default"),
    "7152f77c-ec06-5b48-80b1-3aa387a66810": ("INTAKE_FORM", "registry.intake_form", "registry.intake_form.cropsown.default"),
    "ad0e761a-4b36-58e3-94c0-83b55a3afd25": ("REGISTER", "registry.intake_form", "registry.intake_form.cropsown.default"),
    "b268668d-3091-5529-9508-38fe67bdea73": ("REGISTER", "registry.change_request", "registry.change_request.cropsown-farmer.default"),
    "d15e4f21-838b-58d4-92b4-59de4bcd7a4e": ("INTAKE_FORM", "registry.intake_form", "registry.intake_form.cropsown-farmer.auto-approve"),
    "d7114c08-d44a-5977-a6b7-e3ca91ad582d": ("SECTION", "registry.change_request", "registry.change_request.cropsown-farmer.default"),
    "7af4ac39-0f53-5340-8fcd-6ec3d3b4604b": ("SECTION", "registry.change_request", "registry.change_request.cropsown-farmer.default"),
}

NOT_PROVEN = (
    "real Keycloak sign-in, JWT verification, Redis sessions, CSRF and MinIO storage",
    "core Master Data attribute/code-list validation (REGISTRY_CORE_VALIDATE_ATTRIBUTE_VALUES=false)",
    "super().finalize_submission_with_session (Keycloak service_bearer and AWE submit call)",
    "real AWE policy evaluation, role checks and webhook callback delivery",
    "real Celery ingestion worker and ID Generator service (stand-in CS-STANDIN-* IDs do not prove real ID format or uniqueness)",
    "real Farmer Registry DCI search and sync (DCI_URL unset; farmers inserted directly for B2, so registry_identity_problem and request_farmer do not run)",
    "full Helm chart hook ordering across services and non-Crop registries",
)

DONE_RE = re.compile(r"^\[load-sample-data\] Done: (.+)\.$")
COUNTER_RE = re.compile(r"^(\d+) (.+)$")
STAGE_LIST_TABLES = (
    ("planning", "g2p_register_plannings"),
    ("clusters", "g2p_register_clusters"),
    ("cultivation", "g2p_register_cultivations"),
    ("cultivation_clusters", "g2p_register_cultivation_clusters"),
    ("sowing", "g2p_register_sowings"),
    ("infestations", "g2p_register_infestations"),
    ("harvest", "g2p_register_harvests"),
)
PLANNING_FORM_ID = "5bf0068c-ce19-46f8-874c-7147997f793b"
CROP_SOWN_REGISTER_ID = "6b06a95a-9a6c-5a33-a33d-c1625716c59c"


def _command(*args: str, data: bytes | None = None, timeout: int = 300) -> str:
    result = subprocess.run(args, input=data, capture_output=True, timeout=timeout)
    if result.returncode:
        output = (result.stderr or result.stdout).decode(errors="replace")
        raise RuntimeError(f"{' '.join(args[:4])} failed ({result.returncode}): {output[-4000:]}")
    return result.stdout.decode(errors="replace")


def _probe_create_intake(host: str) -> None:
    """Create and roll back a synthetic crop intake via the installed ORM models."""
    from datetime import datetime

    from sqlalchemy import Boolean, Date, DateTime, Integer, JSON, Numeric, Uuid, create_engine, text

    sys.path.insert(0, "/work/cropsown-extension/src")
    sys.modules["openg2p_registry_extensions"] = importlib.import_module("openg2p_registry_cropsown_extension")
    importlib.import_module("openg2p_registry_staff_api.config").Settings.get_config()
    importlib.import_module("openg2p_registry_extensions.app").Initializer()

    from openg2p_registry_core.models import G2PIntakeFormSubmission
    from openg2p_registry_extensions.register_domain.models import G2PIntakeFormCropSown

    engine = create_engine(f"postgresql+psycopg2://postgres@{host}/{DATABASE}")
    try:
        with engine.connect() as conn:
            tx = conn.begin()
            try:
                form_row = conn.execute(
                    text(
                        "SELECT form_id, register_id FROM g2p_intake_form_definitions "
                        "WHERE form_mnemonic = 'Crop 1 planning intake'"
                    )
                ).one()
                form_id, register_id = str(form_row[0]), str(form_row[1])
                submission_id = str(uuid.uuid4())
                now = datetime(2027, 1, 1, 0, 0, 0)

                def defaults(table, overrides):
                    vals = {}
                    for col in table.columns:
                        if col.nullable or col.default is not None or col.server_default is not None:
                            continue
                        kind = col.type
                        if isinstance(kind, DateTime):
                            vals[col.name] = now
                        elif isinstance(kind, Date):
                            vals[col.name] = date(2027, 1, 1)
                        elif isinstance(kind, Boolean):
                            vals[col.name] = False
                        elif isinstance(kind, (Integer, Numeric)):
                            vals[col.name] = 0
                        elif isinstance(kind, JSON):
                            vals[col.name] = {}
                        elif isinstance(kind, Uuid):
                            vals[col.name] = str(uuid.uuid4())
                        else:
                            vals[col.name] = ("t_" + col.name)[: getattr(kind, "length", None)]
                    vals.update({k: v for k, v in overrides.items() if k in table.c})
                    return vals

                sub_table = G2PIntakeFormSubmission.__table__
                conn.execute(
                    sub_table.insert().values(
                        **defaults(
                            sub_table,
                            {
                                "submission_id": submission_id,
                                "submission_reference": "TEST-CROP-0001",
                                "register_id": register_id,
                                "form_id": form_id,
                                "draft_status": "DRAFT",
                                "approval_status": "PENDING",
                                "created_by": "clean-install-check",
                                "created_at": now,
                            },
                        )
                    )
                )
                crop_id = str(uuid.uuid4())
                crop_table = G2PIntakeFormCropSown.__table__
                conn.execute(
                    crop_table.insert().values(
                        **defaults(
                            crop_table,
                            {
                                "internal_record_id": crop_id,
                                "submission_id": submission_id,
                                "functional_record_id": "TEMP-" + crop_id[:8],
                                "farmer_id": "FR-0000000001",
                                "crop_year": "2027",
                                "record_status": "ACTIVE",
                                "created_by": "clean-install-check",
                                "created_at": now,
                            },
                        )
                    )
                )
                inserted = conn.execute(
                    text(
                        "SELECT count(*) FROM g2p_intake_form_crop_sowns "
                        "WHERE submission_id = :sid AND internal_record_id = :cid"
                    ),
                    {"sid": submission_id, "cid": crop_id},
                ).scalar_one()
                assert inserted == 1, f"Expected 1 inserted crop intake row, got {inserted}"
            finally:
                tx.rollback()

            remaining = conn.execute(text("SELECT count(*) FROM g2p_intake_form_submissions")).scalar_one()
            assert remaining == 0, f"Rollback did not clear intake submissions: {remaining}"

        print(json.dumps({"part_a_intake_creation": "PASS", "rolled_back": True}), flush=True)
    finally:
        engine.dispose()


def _resolve_seed_image(built_tags: list[str]) -> str:
    explicit = os.environ.get("OAN_DB_SEED_TEST_IMAGE")
    if explicit:
        return explicit
    probe = subprocess.run(["docker", "image", "inspect", "cropsown-registry-db-seed:ci"], capture_output=True)
    if probe.returncode == 0:
        return "cropsown-registry-db-seed:ci"
    tag = f"cropsown-registry-db-seed:clean-install-{uuid.uuid4().hex[:8]}"
    print(f"Building db-seed image {tag} for clean-install verification...", flush=True)
    _command("docker", "build", "--quiet", "-f", str(ROOT / "docker/db-seed/Dockerfile"), "-t", tag, str(ROOT), timeout=300)
    built_tags.append(tag)
    return tag


def _row_checksums(psql) -> tuple[dict[str, dict[str, str]], list[str]]:
    """Return ({table: {pk: md5(to_jsonb(row)::text)}}, tables_without_pk)."""
    tables = psql(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' "
        "AND (table_name LIKE 'g2p_register_%' OR table_name LIKE 'g2p_intake_form_%') "
        "ORDER BY table_name"
    ).split()
    checksums: dict[str, dict[str, str]] = {}
    no_pk_tables: list[str] = []
    empty = "''"
    for table in tables:
        pk_cols = psql(
            "SELECT a.attname FROM pg_index i "
            "JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) "
            f"WHERE i.indrelid = 'public.\"{table}\"'::regclass AND i.indisprimary "
            "ORDER BY a.attnum"
        ).split()
        if not pk_cols:
            no_pk_tables.append(table)
            whole_hash = psql(
                "SELECT md5(coalesce(string_agg(row, chr(10) ORDER BY row), '')) FROM "
                f'(SELECT to_jsonb(t)::text AS row FROM "public"."{table}" t) rows'
            ).strip()
            checksums[table] = {"__whole_table__": whole_hash}
            continue
        pk_expr = " || '|' || ".join(f'COALESCE(t."{col}"::text, {empty})' for col in pk_cols)
        raw = psql(
            f"SELECT json_object_agg(pk, digest)::text FROM ("
            f"SELECT ({pk_expr}) AS pk, md5(to_jsonb(t)::text) AS digest "
            f'FROM "public"."{table}" t) rows'
        ).strip()
        checksums[table] = json.loads(raw) if raw else {}
    writable_without_pk = sorted(set(no_pk_tables) & WRITABLE_TABLES)
    assert not writable_without_pk, f"Writable tables lack a primary key: {writable_without_pk}"
    return checksums, no_pk_tables


def _diff_checksums(before: dict[str, dict[str, str]], after: dict[str, dict[str, str]]) -> dict[str, dict[str, int]]:
    diffs: dict[str, dict[str, int]] = {}
    for table in sorted(set(before) | set(after)):
        old_rows = before.get(table, {})
        new_rows = after.get(table, {})
        added = len(set(new_rows) - set(old_rows))
        removed = len(set(old_rows) - set(new_rows))
        modified = sum(1 for pk in set(old_rows) & set(new_rows) if old_rows[pk] != new_rows[pk])
        if added or removed or modified:
            diffs[table] = {"added": added, "removed": removed, "modified": modified}
    return diffs


def _parse_done(stdout: str, stderr: str) -> dict[str, int]:
    if "FAILED before loading sample data" in stderr:
        raise RuntimeError(stderr.strip()[-1000:])
    lines = [line.strip() for line in stdout.splitlines() if line.strip()]
    done_line = next((line for line in reversed(lines) if DONE_RE.match(line)), "")
    if not done_line:
        raise RuntimeError(f"Loader did not emit Done line; stderr tail: {stderr[-600:]}")
    counters: dict[str, int] = {}
    body = DONE_RE.match(done_line).group(1)
    # Counter labels can contain commas (e.g. "intakes approved, ingest pending").
    for part in re.split(r",\s+(?=\d+\s)", body):
        match = COUNTER_RE.match(part)
        if not match:
            raise RuntimeError(f"Unparseable Done counter: {part!r}")
        counters[match.group(2)] = int(match.group(1))
    return counters


def _rewrite_mobile_fields(node, counter: list[int], counts: dict[str, int]):
    if isinstance(node, list):
        return [_rewrite_mobile_fields(item, counter, counts) for item in node]
    if isinstance(node, dict):
        result = {}
        for key, value in node.items():
            if key in ("da_mobile_number", "supervisor_mobile_number") and value not in (None, ""):
                counter[0] += 1
                new_val = f"091{counter[0]:07d}"
                if new_val == str(value):
                    new_val = f"092{counter[0]:07d}"
                assert new_val != str(value)
                result[key] = new_val
                counts[key] += 1
            else:
                result[key] = _rewrite_mobile_fields(value, counter, counts)
        return result
    return node


def _check_part_a(psql, api_image: str, seed_image: str, network: str, database: str, suffix: str, owned: list[str]) -> dict:
    psql("CREATE EXTENSION IF NOT EXISTS pg_trgm;")

    settings = {
        "HOSTNAME": database,
        "DBNAME": DATABASE,
        "USERNAME": "postgres",
        "PASSWORD": "unused",
    }
    env_args = [arg for key, value in settings.items() for arg in ("-e", f"REGISTRY_STAFF_PORTAL_API_DB_{key}={value}")]
    _command(
        "docker",
        "run",
        "--rm",
        "--memory=768m",
        "--network",
        network,
        *env_args,
        "-v",
        f"{ROOT.as_posix()}:/work:ro",
        "-e",
        "PYTHONPATH=/work/cropsown-extension/src",
        "-e",
        "REGISTRY_EXTENSION_MODULE=openg2p_registry_cropsown_extension",
        "--entrypoint",
        "python",
        api_image,
        "-m",
        "openg2p_registry_staff_api.main",
        "migrate",
        timeout=180,
    )
    print(json.dumps({"part_a_migrate": "PASS", "database": DATABASE}), flush=True)

    def snapshot() -> dict[str, str]:
        tables = psql(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' "
            "ORDER BY table_name"
        ).split()
        return {
            table: psql(
                "SELECT md5(coalesce(string_agg(row, chr(10) ORDER BY row), '')) FROM "
                f"(SELECT (to_jsonb(t) - ARRAY['created_at', 'updated_at'])::text AS row FROM \"{table}\" t) rows"
            ).strip()
            for table in tables
        }

    seed_container = f"cropsown-clean-seed-{suffix}"
    with tempfile.TemporaryDirectory() as directory:
        _command("docker", "create", "--name", seed_container, "--label", f"{OWNER_LABEL}={suffix}", seed_image)
        owned.append(seed_container)
        _command("docker", "cp", f"{seed_container}:/seed/meta_data", directory)
        meta_root = Path(directory) / "meta_data"
        sql_files = sorted(meta_root.rglob("*.sql"), key=lambda path: path.relative_to(meta_root).as_posix())
        if not sql_files:
            raise RuntimeError("The db-seed image holds no SQL files under /seed/meta_data")

        snapshots = []
        for attempt in (1, 2):
            for path in sql_files:
                try:
                    psql(path.read_bytes())
                except RuntimeError as error:
                    raise RuntimeError(
                        f"seed pass {attempt}, {path.relative_to(meta_root).as_posix()}: {error}"
                    ) from error
            snapshots.append(snapshot())

    first, second = snapshots
    changed = sorted(table for table in first if first[table] != second.get(table))
    if changed:
        raise RuntimeError(f"Second seed pass changed tables: {', '.join(changed)}")
    print(
        json.dumps(
            {
                "part_a_seed_replay": "PASS",
                "sql_files_per_pass": len(sql_files),
                "passes": 2,
                "tables_checked": len(second),
                "tables_changed_on_replay": changed,
            }
        ),
        flush=True,
    )

    present_tables = set(second)
    missing_tables = [t for t in DOMAIN_TABLES if t not in present_tables]
    assert not missing_tables, f"Expected domain tables missing after migrate: {missing_tables}"
    counts = {table: int(psql(f'SELECT count(*) FROM "public"."{table}"').strip()) for table in DOMAIN_TABLES}
    non_empty = {table: count for table, count in counts.items() if count != 0}
    assert not non_empty, f"Clean install with samples off has unexpected records: {non_empty}"
    print(json.dumps({"part_a_empty_domain_tables": "PASS", "table_count": len(counts), "non_empty": non_empty}), flush=True)

    awe_tables = {
        name: bool(psql(f"SELECT to_regclass('public.{name}') IS NOT NULL").strip() == "t")
        for name in ("approval_policy", "approval_stage", "approver_rule")
    }
    raw_bindings = psql(
        "SELECT json_agg(json_build_object("
        "'id', awe_policy_config_id, 'scope', policy_scope, 'type', policy_type, 'key', policy_key) "
        "ORDER BY awe_policy_config_id)::text FROM public.g2p_registry_awe_policy_configurations"
    ).strip()
    bindings = json.loads(raw_bindings) if raw_bindings else []
    by_id = {row["id"]: row for row in bindings}
    for config_id, (scope, policy_type, policy_key) in EXPECTED_BINDINGS.items():
        assert config_id in by_id, f"Missing approval policy binding {config_id} ({policy_key})"
        row = by_id[config_id]
        assert (row["scope"], row["type"], row["key"]) == (scope, policy_type, policy_key), row
    print(
        json.dumps(
            {
                "part_a_approval_policies": "PASS",
                "policy_bindings_verified": len(EXPECTED_BINDINGS),
                "policy_bindings_total": len(bindings),
                "awe_tables_in_registry_db": awe_tables,
                "awe_policy_definitions_location": "separate AWE database (seeded from awe_meta_data/*.sql)",
            }
        ),
        flush=True,
    )

    _command(
        "docker",
        "run",
        "--rm",
        "--memory=768m",
        "--network",
        network,
        "--entrypoint",
        "python",
        "-v",
        f"{ROOT.as_posix()}:/work:ro",
        "-e",
        "PYTHONPATH=/work/cropsown-extension/src",
        "-e",
        "REGISTRY_EXTENSION_MODULE=openg2p_registry_cropsown_extension",
        api_image,
        "/work/ci/refactor/check_clean_install_samples.py",
        "--probe-intake",
        database,
        timeout=180,
    )
    print(json.dumps({"part_a_clean_install_samples_off": "PASS"}), flush=True)
    return {"part_a": "PASS", "seed_container": seed_container}


def _start_standin(name: str, dbname: str, network: str, database: str, suffix: str, api_image: str, password: str, owned: list[str]) -> str:
    url = f"http://{name}:8080"
    _command(
        "docker",
        "run",
        "--detach",
        "--memory=768m",
        "--name",
        name,
        "--network",
        network,
        "--label",
        f"{OWNER_LABEL}={suffix}",
        "-v",
        f"{ROOT.as_posix()}:/work:ro",
        "-e",
        f"PGHOST={database}",
        "-e",
        "PGPORT=5432",
        "-e",
        f"PGDATABASE={dbname}",
        "-e",
        "PGUSER=postgres",
        "-e",
        "PGPASSWORD=unused",
        "-e",
        f"REGISTRY_STAFF_PORTAL_API_DB_HOSTNAME={database}",
        "-e",
        "REGISTRY_STAFF_PORTAL_API_DB_PORT=5432",
        "-e",
        f"REGISTRY_STAFF_PORTAL_API_DB_DBNAME={dbname}",
        "-e",
        "REGISTRY_STAFF_PORTAL_API_DB_USERNAME=postgres",
        "-e",
        "REGISTRY_STAFF_PORTAL_API_DB_PASSWORD=unused",
        "-e",
        "REGISTRY_CORE_VALIDATE_ATTRIBUTE_VALUES=false",
        "-e",
        f"INTAKE_SEED_PASSWORD={password}",
        "--entrypoint",
        "python3",
        api_image,
        "/work/ci/refactor/sample_loader_standin.py",
        "--port",
        "8080",
        "--base-url",
        url,
        "--ext-src",
        "/work/cropsown-extension/src",
    )
    owned.append(name)
    for _ in range(90):
        probe = subprocess.run(
            [
                "docker",
                "exec",
                name,
                "python3",
                "-c",
                f"import urllib.request; urllib.request.urlopen('{url}/__health__', timeout=5).read()",
            ],
            capture_output=True,
        )
        if probe.returncode == 0:
            return url
        time.sleep(0.25)
    logs = _command("docker", "logs", name)
    raise RuntimeError(f"Stand-in {name} did not become ready: {logs[-2000:]}")


def _standin_json(name: str, url: str, path: str, method: str = "GET") -> dict:
    code = (
        "import urllib.request; "
        f"req = urllib.request.Request('{url}{path}', method='{method}'); "
        "print(urllib.request.urlopen(req, timeout=10).read().decode())"
    )
    return json.loads(_command("docker", "exec", name, "python3", "-c", code, timeout=30))


def _check_parts_b_and_c(psql_fn, api_image: str, seed_image: str, seed_container: str, network: str, database: str, suffix: str, owned: list[str]) -> dict:
    password = "standin-test-password"
    psql = psql_fn(DATABASE)
    psql_c4 = psql_fn(DATABASE_C4)
    current_year = date.today().year
    previous_year = current_year - 1

    # Extract pack sample files once (for expected counts and C3 rewritten copy).
    with tempfile.TemporaryDirectory() as pack_tmp:
        _command("docker", "cp", f"{seed_container}:/openg2p-data/packs/ETH-OAN/samples", pack_tmp)
        samples_dir = Path(pack_tmp) / "samples"
        individuals = json.loads((samples_dir / "individuals.json").read_text(encoding="utf-8"))
        crop_sown = json.loads((samples_dir / "crop_sown.json").read_text(encoding="utf-8"))

        by_id = {p["individual_id"]: p for p in individuals}
        expected_farmers = len(crop_sown)
        stage_keys = (
            ("planning", ("planning", "clusters")),
            ("cultivation", ("cultivation", "cultivation_clusters")),
            ("sowing", ("sowing", "infestations")),
            ("harvest", ("harvest",)),
        )
        expected_stages = sum(
            1 for sample in crop_sown for own, _ in stage_keys if sample.get(own)
        )
        expected_list_counts = {
            table: sum(len(sample.get(key) or []) for sample in crop_sown)
            for key, table in STAGE_LIST_TABLES
        }

        standin_name = f"cropsown-clean-standin-{suffix}"
        standin_url = _start_standin(standin_name, DATABASE, network, database, suffix, api_image, password, owned)

        def run_loader(dbname: str, api_url: str, *, extra_mounts: list[str] | None = None, data_dir: str | None = None, force_year: int | None = None) -> dict[str, int]:
            mounts = list(extra_mounts or [])
            env = [
                "-e", f"PGHOST={database}",
                "-e", "PGPORT=5432",
                "-e", f"PGDATABASE={dbname}",
                "-e", "PGUSER=postgres",
                "-e", "PGPASSWORD=unused",
                "-e", f"STAFF_IAM_URL={api_url}",
                "-e", f"STAFF_API_URL={api_url}",
                "-e", f"INTAKE_SEED_PASSWORD={password}",
                "-e", "INTAKE_SEED_APPROVE_TIMEOUT=30",
                "-e", "INTAKE_SEED_INGEST_TIMEOUT=30",
                "-e", "INTAKE_SEED_TIME_BUDGET=120",
                "-e", "INTAKE_SEED_HARD_LIMIT=180",
            ]
            if data_dir:
                env += ["-e", f"OPENG2P_DATA_DIR={data_dir}"]
            if force_year is not None:
                # Only used to seed last crop year's baseline before running the unmodified loader.
                cmd = [
                    "python3", "-c",
                    (
                        "import importlib.util, datetime\n"
                        "class _D(datetime.date):\n"
                        "    @classmethod\n"
                        f"    def today(cls): return cls({force_year}, 6, 15)\n"
                        "spec = importlib.util.spec_from_file_location('crop_loader_prev', '/seed/load_sample_data.py')\n"
                        "m = importlib.util.module_from_spec(spec)\n"
                        "spec.loader.exec_module(m)\n"
                        "m.date = _D\n"
                        "m.main()\n"
                    ),
                ]
            else:
                cmd = ["python3", "/seed/load_sample_data.py"]
            result = subprocess.run(
                [
                    "docker", "run", "--rm", "--memory=512m", "--network", network,
                    *mounts, *env, "--entrypoint", cmd[0], seed_image, *cmd[1:],
                ],
                capture_output=True,
                timeout=240,
            )
            stdout = result.stdout.decode(errors="replace")
            stderr = result.stderr.decode(errors="replace")
            if result.returncode:
                raise RuntimeError(f"Loader exited {result.returncode}: {stderr[-1000:]}")
            return _parse_done(stdout, stderr)

        # --- Part B1: no farmers in g2p_register_farmers yet ---
        _standin_json(standin_name, standin_url, "/__reset_stats__", method="POST")
        b1_done = run_loader(DATABASE, standin_url)
        b1_stats = _standin_json(standin_name, standin_url, "/__stats__")
        assert b1_done["farmers waiting for the Farmer Registry"] == expected_farmers, b1_done
        assert b1_done["farmers found in the Farmer Registry"] == 0, b1_done
        assert b1_done["farmers failed"] == 0, b1_done
        assert b1_done["intakes submitted"] == 0, b1_done
        assert b1_stats["save_calls"] == 0 and b1_stats["finalize_calls"] == 0, b1_stats
        assert int(psql("SELECT count(*) FROM public.g2p_register_crop_sowns").strip()) == 0
        print(
            json.dumps(
                {
                    "part_b1_no_farmers_yet": "PASS",
                    "sample_farmers": expected_farmers,
                    "waiting": b1_done["farmers waiting for the Farmer Registry"],
                    "found": b1_done["farmers found in the Farmer Registry"],
                    "failed": b1_done["farmers failed"],
                    "intakes_submitted": b1_done["intakes submitted"],
                }
            ),
            flush=True,
        )

        # Insert the sample farmers into g2p_register_farmers with 10-digit FR- IDs.
        farmer_sql_parts = []
        sample_farmer_ids: dict[str, str] = {}
        for index, sample in enumerate(crop_sown, start=1):
            person = by_id[sample["individual_id"]]
            fid = f"FR-{index:010d}"
            sample_farmer_ids[sample["individual_id"]] = fid
            nid = str(person["national_id"]).replace("'", "''")
            fan_col, fan_val = ("fayda_fan_id", nid) if len(nid) == 16 else ("fayda_fin", nid)
            phone = str(person.get("phone") or "").replace("'", "''")
            rec_id = f"00000000-0000-4000-8000-{index:012d}"
            farmer_sql_parts.append(
                f"('{rec_id}', '{fid}', '{fid}', '{fan_val}', 'Sample{index}', 'ACTIVE', '{phone}', 'seed', NOW(), 'seed', NOW())"
                if fan_col == "fayda_fan_id"
                else None
            )
            if fan_col == "fayda_fin":
                psql(
                    "INSERT INTO public.g2p_register_farmers "
                    "(internal_record_id, functional_record_id, farmer_id, fayda_fin, farmer_name, "
                    "record_status, mobile_number, created_by, created_at, last_approved_by, last_approved_at) "
                    f"VALUES ('{rec_id}', '{fid}', '{fid}', '{nid}', 'Sample{index}', 'ACTIVE', '{phone}', 'seed', NOW(), 'seed', NOW());"
                )
        fan_rows = [row for row in farmer_sql_parts if row]
        if fan_rows:
            psql(
                "INSERT INTO public.g2p_register_farmers "
                "(internal_record_id, functional_record_id, farmer_id, fayda_fan_id, farmer_name, "
                "record_status, mobile_number, created_by, created_at, last_approved_by, last_approved_at) VALUES "
                + ", ".join(fan_rows)
                + ";"
            )

        # Clone clean DB (Part A + farmers, 0 crops) for Part C4 before loading B2.
        psql(
            f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            f"WHERE datname = '{DATABASE}' AND pid <> pg_backend_pid();"
        )
        psql(f"CREATE DATABASE {DATABASE_C4} TEMPLATE {DATABASE};")

        # --- Part B2: farmers present with 10-digit FR- IDs ---
        _standin_json(standin_name, standin_url, "/__reset_stats__", method="POST")
        b2_done = run_loader(DATABASE, standin_url)
        b2_stats = _standin_json(standin_name, standin_url, "/__stats__")
        b2_errors = _standin_json(standin_name, standin_url, "/__errors__")
        assert b2_done["farmers found in the Farmer Registry"] == expected_farmers, b2_done
        assert b2_done["farmers waiting for the Farmer Registry"] == 0, b2_done
        assert b2_stats["real_save_checks"] > 0, b2_stats
        b2_approved = b2_done["intakes approved and in the register"]
        b2_failed = b2_done["farmers failed"]
        assert b2_stats["real_finalize_checks"] == b2_done["intakes submitted"], b2_stats
        assert b2_stats["real_approval_hold_checks"] == b2_approved, b2_stats
        reg_count = int(psql("SELECT count(*) FROM public.g2p_register_crop_sowns").strip())
        assert reg_count == b2_approved, f"Expected {b2_approved} crop_sowns, got {reg_count}"
        actual_list_counts = {
            table: int(psql(f'SELECT count(*) FROM "public"."{table}"').strip())
            for _, table in STAGE_LIST_TABLES
        }
        print(
            json.dumps(
                {
                    "part_b2_farmers_present": "PASS" if b2_failed == 0 else "FAIL",
                    "crop_year": current_year,
                    "sample_farmers": expected_farmers,
                    "farmers_failed": b2_failed,
                    "expected_stages": expected_stages,
                    "crop_sowns_in_register": reg_count,
                    "real_id_generator_proven": False,
                    "list_counts": actual_list_counts,
                    "expected_list_counts": expected_list_counts,
                    "standin_stats": b2_stats,
                    "errors": b2_errors.get("errors") or [],
                    "standin_used": True,
                    "not_proven": list(NOT_PROVEN),
                }
            ),
            flush=True,
        )

        def register_diffs(diffs: dict[str, dict[str, int]]) -> dict[str, dict[str, int]]:
            return {t: d for t, d in diffs.items() if t.startswith("g2p_register_")}

        # --- Part C1: second load ---
        checksums_before_c1, no_pk_c1 = _row_checksums(psql)
        _standin_json(standin_name, standin_url, "/__reset_stats__", method="POST")
        c1_done = run_loader(DATABASE, standin_url)
        c1_stats = _standin_json(standin_name, standin_url, "/__stats__")
        c1_errors = _standin_json(standin_name, standin_url, "/__errors__")
        checksums_after_c1, _ = _row_checksums(psql)
        c1_diffs = _diff_checksums(checksums_before_c1, checksums_after_c1)
        assert c1_done["intakes already approved"] == b2_approved, c1_done
        assert c1_done["intakes submitted"] == 0 and c1_done["farmers failed"] == b2_failed, c1_done
        assert not register_diffs(c1_diffs), f"Second load modified register rows: {c1_diffs}"
        if b2_failed == 0:
            assert c1_stats["save_calls"] == 0 and c1_stats["finalize_calls"] == 0, c1_stats
            assert c1_stats["claim_calls"] == 0 and c1_stats["decision_calls"] == 0, c1_stats
            assert not c1_diffs, f"Second load modified rows: {c1_diffs}"
        print(
            json.dumps(
                {
                    "part_c1_second_load": "PASS" if not register_diffs(c1_diffs) else "FAIL",
                    "already_approved": c1_done["intakes already approved"],
                    "farmers_failed": c1_done["farmers failed"],
                    "tables_checksummed": len(checksums_before_c1),
                    "rows_checksummed": sum(len(v) for v in checksums_before_c1.values()),
                    "tables_without_pk": no_pk_c1,
                    "row_diffs": c1_diffs,
                    "errors": c1_errors.get("errors") or [],
                    "mutating_calls": {
                        k: c1_stats[k] for k in ("save_calls", "finalize_calls", "claim_calls", "decision_calls")
                    },
                }
            ),
            flush=True,
        )

        # --- Part C2: unrelated non-sample records + another user's draft for a sample person ---
        first_farmer_id = psql(
            "SELECT farmer_id FROM public.g2p_register_crop_sowns ORDER BY internal_record_id LIMIT 1"
        ).strip()
        assert first_farmer_id, "Expected at least one loaded crop_sowns row for part C2"
        psql(
            f"""
            INSERT INTO public.g2p_register_farmers
            (internal_record_id, functional_record_id, farmer_id, fayda_fan_id, farmer_name,
             record_status, mobile_number, created_by, created_at, last_approved_by, last_approved_at)
            VALUES ('00000000-0000-4000-8000-990000000001', 'FR-9000000001', 'FR-9000000001',
                    '9999000000000001', 'UnrelatedFarmer', 'ACTIVE', '+251900000001', 'other.officer', NOW(), 'other.officer', NOW());

            INSERT INTO public.g2p_register_crop_sowns
            SELECT (jsonb_populate_record(NULL::public.g2p_register_crop_sowns, to_jsonb(c) ||
              jsonb_build_object(
                'internal_record_id', '00000000-0000-4000-8000-990000000011',
                'functional_record_id', 'CS-9000000001',
                'farmer_id', 'FR-9000000001',
                'fayda_fan_id', '9999000000000001',
                'crop_year', '{current_year}',
                'record_status', 'ACTIVE',
                'search_text', 'CS-9000000001'
              ))).*
            FROM (SELECT * FROM public.g2p_register_crop_sowns ORDER BY functional_record_id LIMIT 1) c;

            INSERT INTO public.g2p_intake_form_submissions
            SELECT (jsonb_populate_record(NULL::public.g2p_intake_form_submissions, to_jsonb(s) ||
              jsonb_build_object(
                'submission_id', '00000000-0000-4000-8000-990000000021',
                'submission_reference', 'OTHER-DRAFT-0001',
                'application_reference', 'OTHER-DRAFT-APP-0001',
                'form_id', '{PLANNING_FORM_ID}',
                'register_id', '{CROP_SOWN_REGISTER_ID}',
                'draft_status', 'DRAFT',
                'approval_status', 'PENDING',
                'register_ingest_process_status', 'PENDING',
                'created_by', 'other.officer'
              ))).*
            FROM (SELECT * FROM public.g2p_intake_form_submissions LIMIT 1) s;

            INSERT INTO public.g2p_intake_form_crop_sowns
            SELECT (jsonb_populate_record(NULL::public.g2p_intake_form_crop_sowns, to_jsonb(c) ||
              jsonb_build_object(
                'internal_record_id', '00000000-0000-4000-8000-990000000022',
                'submission_id', '00000000-0000-4000-8000-990000000021',
                'functional_record_id', 'TEMP-OTHER-01',
                'farmer_id', '{first_farmer_id}',
                'crop_year', '{current_year}',
                'created_by', 'other.officer'
              ))).*
            FROM (SELECT * FROM public.g2p_intake_form_crop_sowns LIMIT 1) c;
            """
        )
        checksums_before_c2, no_pk_c2 = _row_checksums(psql)
        _standin_json(standin_name, standin_url, "/__reset_stats__", method="POST")
        c2_done = run_loader(DATABASE, standin_url)
        c2_stats = _standin_json(standin_name, standin_url, "/__stats__")
        checksums_after_c2, _ = _row_checksums(psql)
        c2_diffs = _diff_checksums(checksums_before_c2, checksums_after_c2)
        assert c2_done["intakes already approved"] == b2_approved, c2_done
        assert c2_done["drafts completed"] == 0 and c2_done["intakes submitted"] == 0, c2_done
        assert not register_diffs(c2_diffs), f"Reload modified register rows: {c2_diffs}"
        # Explicitly verify the unrelated records and other user's draft are untouched.
        # Match by PK component so composite primary keys (e.g. internal_record_id|submission_id) work.
        for tbl, rec_id in (
            ("g2p_register_farmers", "00000000-0000-4000-8000-990000000001"),
            ("g2p_register_crop_sowns", "00000000-0000-4000-8000-990000000011"),
            ("g2p_intake_form_submissions", "00000000-0000-4000-8000-990000000021"),
            ("g2p_intake_form_crop_sowns", "00000000-0000-4000-8000-990000000022"),
        ):
            before_keys = [k for k in checksums_before_c2[tbl] if rec_id in k.split("|")]
            after_keys = [k for k in checksums_after_c2[tbl] if rec_id in k.split("|")]
            assert len(before_keys) == 1 and before_keys == after_keys, (
                f"Expected untouched row {rec_id} in {tbl}: before={before_keys}, after={after_keys}"
            )
            assert checksums_before_c2[tbl][before_keys[0]] == checksums_after_c2[tbl][after_keys[0]], (
                f"Row {rec_id} modified in {tbl}"
            )
        if b2_failed == 0:
            assert c2_stats["save_calls"] == 0 and c2_stats["finalize_calls"] == 0, c2_stats
            assert c2_stats["claim_calls"] == 0 and c2_stats["decision_calls"] == 0, c2_stats
            assert not c2_diffs, f"Reload touched unrelated records or draft intake: {c2_diffs}"
        print(
            json.dumps(
                {
                    "part_c2_unrelated_and_other_draft": "PASS",
                    "already_approved": c2_done["intakes already approved"],
                    "drafts_completed": c2_done["drafts completed"],
                    "other_user_draft_unchanged": True,
                    "tables_checksummed": len(checksums_before_c2),
                    "rows_checksummed": sum(len(v) for v in checksums_before_c2.values()),
                    "tables_without_pk": no_pk_c2,
                    "row_diffs": c2_diffs,
                    "mutating_calls": {
                        k: c2_stats[k] for k in ("save_calls", "finalize_calls", "claim_calls", "decision_calls")
                    },
                }
            ),
            flush=True,
        )

        # --- Part C3: rewritten pack gives new phone, da_mobile_number, supervisor_mobile_number ---
        def stored_phones_digest() -> dict[str, dict[str, int | str]]:
            result: dict[str, dict[str, int | str]] = {}
            farmer_count = int(psql("SELECT count(*) FROM public.g2p_register_farmers WHERE mobile_number IS NOT NULL").strip())
            farmer_md5 = psql(
                "SELECT md5(coalesce(string_agg(row, chr(10) ORDER BY row), '')) FROM "
                "(SELECT json_build_object('id', internal_record_id, 'mobile', mobile_number, 'phones', phones)::text AS row "
                "FROM public.g2p_register_farmers) rows"
            ).strip()
            result["g2p_register_farmers"] = {"count": farmer_count, "md5": farmer_md5}
            staff_phone_tables = psql(
                "SELECT DISTINCT table_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name LIKE 'g2p_register_%' "
                "AND column_name IN ('da_mobile_number', 'supervisor_mobile_number') "
                "ORDER BY table_name"
            ).split()
            for table in staff_phone_tables:
                cols = psql(
                    "SELECT column_name FROM information_schema.columns "
                    f"WHERE table_schema = 'public' AND table_name = '{table}' "
                    "AND column_name IN ('da_mobile_number', 'supervisor_mobile_number') ORDER BY column_name"
                ).split()
                expr = ", ".join(f"'{col}', \"{col}\"" for col in cols)
                cnt = int(
                    psql(
                        f'SELECT count(*) FROM "public"."{table}" WHERE '
                        + " OR ".join(f'"{col}" IS NOT NULL' for col in cols)
                    ).strip()
                )
                md5 = psql(
                    "SELECT md5(coalesce(string_agg(row, chr(10) ORDER BY row), '')) FROM "
                    f"(SELECT json_build_object('id', internal_record_id, {expr})::text AS row "
                    f'FROM "public"."{table}") rows'
                ).strip()
                result[table] = {"count": cnt, "md5": md5}
            return result

        phones_before_c3 = stored_phones_digest()
        with tempfile.TemporaryDirectory() as mod_root:
            mod_samples = Path(mod_root) / "packs" / "ETH-OAN" / "samples"
            mod_samples.mkdir(parents=True)
            ind_changed = 0
            new_individuals = []
            for idx, person in enumerate(individuals, start=1):
                old_phone = person.get("phone")
                new_phone = f"+25191{idx:07d}"
                if new_phone == old_phone:
                    new_phone = f"+25192{idx:07d}"
                assert new_phone != old_phone
                new_individuals.append({**person, "phone": new_phone})
                ind_changed += 1
            mobile_counts = {"da_mobile_number": 0, "supervisor_mobile_number": 0}
            new_crop_sown = _rewrite_mobile_fields(crop_sown, [0], mobile_counts)
            assert ind_changed == len(individuals) and ind_changed > 0
            assert mobile_counts["da_mobile_number"] > 0, mobile_counts
            assert mobile_counts["supervisor_mobile_number"] > 0, mobile_counts
            (mod_samples / "individuals.json").write_text(json.dumps(new_individuals), encoding="utf-8")
            (mod_samples / "crop_sown.json").write_text(json.dumps(new_crop_sown), encoding="utf-8")

            checksums_before_c3, no_pk_c3 = _row_checksums(psql)
            _standin_json(standin_name, standin_url, "/__reset_stats__", method="POST")
            c3_done = run_loader(
                DATABASE,
                standin_url,
                extra_mounts=["-v", f"{Path(mod_root).as_posix()}:/modified-data:ro"],
                data_dir="/modified-data",
            )
            c3_stats = _standin_json(standin_name, standin_url, "/__stats__")
            checksums_after_c3, _ = _row_checksums(psql)
            c3_diffs = _diff_checksums(checksums_before_c3, checksums_after_c3)
            phones_after_c3 = stored_phones_digest()
            assert c3_done["intakes already approved"] == b2_approved, c3_done
            assert not register_diffs(c3_diffs), f"Reload with changed mobile numbers modified register rows: {c3_diffs}"
            assert phones_after_c3 == phones_before_c3, "Stored phone/mobile numbers changed"
            if b2_failed == 0:
                assert c3_stats["save_calls"] == 0 and c3_stats["finalize_calls"] == 0, c3_stats
                assert c3_stats["claim_calls"] == 0 and c3_stats["decision_calls"] == 0, c3_stats
                assert not c3_diffs, f"Reload with changed mobile numbers modified rows: {c3_diffs}"
            print(
                json.dumps(
                    {
                        "part_c3_new_phone_numbers": "PASS",
                        "individual_phones_changed_at_source": ind_changed,
                        "da_mobile_changed_at_source": mobile_counts["da_mobile_number"],
                        "supervisor_mobile_changed_at_source": mobile_counts["supervisor_mobile_number"],
                        "stored_phone_tables_unchanged": {k: v["count"] for k, v in phones_after_c3.items()},
                        "tables_checksummed": len(checksums_before_c3),
                        "rows_checksummed": sum(len(v) for v in checksums_before_c3.values()),
                        "tables_without_pk": no_pk_c3,
                        "row_diffs": c3_diffs,
                        "mutating_calls": {
                            k: c3_stats[k] for k in ("save_calls", "finalize_calls", "claim_calls", "decision_calls")
                        },
                    }
                ),
                flush=True,
            )

        # --- Checksum sensitivity self-test ---
        psql(
            "UPDATE public.g2p_register_crop_sowns "
            "SET crop_year = '2099' "
            "WHERE internal_record_id = '00000000-0000-4000-8000-990000000011'"
        )
        checksums_mutated, _ = _row_checksums(psql)
        detected_diffs = _diff_checksums(checksums_after_c3, checksums_mutated)
        assert detected_diffs == {"g2p_register_crop_sowns": {"added": 0, "removed": 0, "modified": 1}}, detected_diffs
        psql(
            f"UPDATE public.g2p_register_crop_sowns "
            f"SET crop_year = '{current_year}' "
            "WHERE internal_record_id = '00000000-0000-4000-8000-990000000011'"
        )
        checksums_restored, _ = _row_checksums(psql)
        restored_diffs = _diff_checksums(checksums_after_c3, checksums_restored)
        assert not restored_diffs, restored_diffs
        print(
            json.dumps(
                {
                    "part_c_checksum_sensitivity": "PASS",
                    "detected_diffs": detected_diffs,
                    "restored_diffs": restored_diffs,
                }
            ),
            flush=True,
        )

        # --- Part C4: last crop year's samples stored, unmodified loader runs for current crop year ---
        standin_c4 = f"cropsown-clean-standin-c4-{suffix}"
        standin_c4_url = _start_standin(standin_c4, DATABASE_C4, network, database, suffix, api_image, password, owned)
        prev_done = run_loader(DATABASE_C4, standin_c4_url, force_year=previous_year)
        prev_approved = prev_done["intakes approved and in the register"]

        checksums_before_c4, no_pk_c4 = _row_checksums(psql_c4)
        before_cs_count = int(psql_c4("SELECT count(*) FROM public.g2p_register_crop_sowns").strip())
        _standin_json(standin_c4, standin_c4_url, "/__reset_stats__", method="POST")
        c4_done = run_loader(DATABASE_C4, standin_c4_url)
        c4_stats = _standin_json(standin_c4, standin_c4_url, "/__stats__")
        checksums_after_c4, _ = _row_checksums(psql_c4)
        c4_diffs = _diff_checksums(checksums_before_c4, checksums_after_c4)
        after_cs_count = int(psql_c4("SELECT count(*) FROM public.g2p_register_crop_sowns").strip())
        prev_year_rows = int(
            psql_c4(f"SELECT count(*) FROM public.g2p_register_crop_sowns WHERE crop_year = '{previous_year}'").strip()
        )
        curr_year_rows = int(
            psql_c4(f"SELECT count(*) FROM public.g2p_register_crop_sowns WHERE crop_year = '{current_year}'").strip()
        )
        for table, diff in register_diffs(c4_diffs).items():
            assert diff["removed"] == 0 and diff["modified"] == 0, (table, diff)
        assert prev_year_rows == prev_approved, (prev_year_rows, prev_approved)
        assert curr_year_rows == c4_done["intakes approved and in the register"], (curr_year_rows, c4_done)
        assert after_cs_count == before_cs_count + curr_year_rows, (before_cs_count, after_cs_count)
        print(
            json.dumps(
                {
                    "part_c4_previous_crop_year": "PASS",
                    "previous_year": previous_year,
                    "current_year": current_year,
                    "crop_sowns_before": before_cs_count,
                    "crop_sowns_after": after_cs_count,
                    "previous_year_rows_kept": prev_year_rows,
                    "current_year_rows_added": curr_year_rows,
                    "previous_year_farmers_failed": prev_done["farmers failed"],
                    "current_year_farmers_failed": c4_done["farmers failed"],
                    "already_approved": c4_done["intakes already approved"],
                    "intakes_submitted": c4_done["intakes submitted"],
                    "tables_without_pk": no_pk_c4,
                    "row_diffs": c4_diffs,
                    "standin_stats": c4_stats,
                    "note": (
                        "Loader keys sample records by (person, form, crop_year) and moves dates to today's year, "
                        "so running in a new crop year adds a full new set of rows for the new year while keeping "
                        "all previous-year rows unchanged."
                    ),
                }
            ),
            flush=True,
        )

        if b2_failed:
            raise AssertionError(
                f"Real Crop validation refused {b2_failed} sample farmer(s) in part B2 "
                f"(see part_b2_farmers_present errors): {b2_errors.get('errors')}"
            )
        assert reg_count == expected_stages, f"Expected {expected_stages} crop_sowns, got {reg_count}"
        assert actual_list_counts == expected_list_counts, (
            f"List counts mismatch: actual={actual_list_counts}, expected={expected_list_counts}"
        )

    return {"part_b": "PASS", "part_c": "PASS", "expected_farmers": expected_farmers, "expected_stages": expected_stages}


def run(api_image: str | None = None) -> dict:
    api_image = api_image or os.environ.get("OAN_REFACTOR_TEST_IMAGE", "registry-reference-tests")
    suffix = uuid.uuid4().hex[:10]
    network = f"oan-crop-clean-{suffix}"
    database = f"{network}-db"
    created_network = False
    owned: list[str] = []
    built_tags: list[str] = []

    def make_psql(dbname: str):
        def psql(sql: str | bytes) -> str:
            return _command(
                "docker", "exec", "-i", database, "psql", "-X", "-U", "postgres",
                "-d", dbname, "-v", "ON_ERROR_STOP=1", "-At",
                data=sql.encode() if isinstance(sql, str) else sql,
                timeout=120,
            )
        return psql

    try:
        seed_image = _resolve_seed_image(built_tags)
        _command("docker", "network", "create", "--label", f"{OWNER_LABEL}={suffix}", network)
        created_network = True
        _command(
            "docker", "run", "--detach", "--memory=512m", "--name", database, "--network", network,
            "--label", f"{OWNER_LABEL}={suffix}",
            "-e", "POSTGRES_HOST_AUTH_METHOD=trust",
            "-e", f"POSTGRES_DB={DATABASE}",
            "postgres:15-alpine",
        )
        owned.append(database)
        for _ in range(120):
            ready = subprocess.run(
                ["docker", "exec", database, "psql", "-X", "-h", "127.0.0.1", "-U", "postgres", "-d", DATABASE, "-Atc", "SELECT 1"],
                capture_output=True,
            )
            if ready.returncode == 0:
                break
            time.sleep(0.25)
        else:
            raise RuntimeError("Disposable PostgreSQL startup timed out")

        part_a = _check_part_a(make_psql(DATABASE), api_image, seed_image, network, database, suffix, owned)
        part_bc = _check_parts_b_and_c(make_psql, api_image, seed_image, part_a["seed_container"], network, database, suffix, owned)
        return {**part_a, **part_bc}
    finally:
        for container in reversed(owned):
            actual = subprocess.run(
                ["docker", "inspect", "--format", f'{{{{index .Config.Labels "{OWNER_LABEL}"}}}}', container],
                capture_output=True, text=True,
            )
            if actual.returncode == 0 and actual.stdout.strip() == suffix:
                subprocess.run(["docker", "rm", "--force", "--volumes", container], capture_output=True)
        if created_network:
            actual = subprocess.run(
                ["docker", "network", "inspect", "--format", f'{{{{index .Labels "{OWNER_LABEL}"}}}}', network],
                capture_output=True, text=True,
            )
            if actual.returncode == 0 and actual.stdout.strip() == suffix:
                subprocess.run(["docker", "network", "rm", network], capture_output=True)
        for tag in built_tags:
            subprocess.run(["docker", "image", "rm", tag], capture_output=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe-intake", metavar="HOST")
    args = parser.parse_args()
    if args.probe_intake:
        _probe_create_intake(args.probe_intake)
    else:
        run()
