"""Profile notices follow the Farmer Registry's signed search answer against a real database.

Runs the shipped template through the platform's transform function, the platform's change-request worker
with Crop's wrapper, the platform's change-request service, history service, Farmer domain service, and
signed search verification (real RSA keys over MockTransport) against SQLite.
"""
import asyncio
import importlib
import json
import sys
import types
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from seed_rows import rows
from sqlalchemy import event, select
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.pool import NullPool, StaticPool
from sqlalchemy.schema import CreateSchema, CreateTable, DropSchema

import openg2p_registry_cropsown_extension as package
from openg2p_registry_cropsown_extension import pipeline_change_request
from openg2p_registry_cropsown_extension.ingestion_pipeline.enricher_services import (
    g2p_cropsown_enricher_services as enricher,
)

SOURCE = Path(package.__file__).resolve().parent
FARMER_REGISTER = "fa120001-0000-4000-8000-000000000001"
PROFILE_MODEL_ID = "ff2f9803-5f2a-51e2-ab70-225cb58c01e6"
TEMPLATE_DOC_ID = "crop_farmer_search_response_intake_document"
IDENTITY = "cropsown_farmer_identity_section_01"
STATUS = "cropsown_farmer_record_header"
LOCATION = "cropsown_farmer_location_section_02"
FARMER_ID = "FR-0123456789"
FAN = "0012345678901234"
STORED = {"first_name": "Abebe", "middle_name": "Kebede", "last_name": "Alemu", "farmer_name": "Abebe Kebede Alemu"}


def _pem(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()).decode()


CROP_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
SOURCE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
SOURCE_PUBLIC = SOURCE_KEY.public_key().public_bytes(
    serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()


@compiles(UUID, "sqlite")
def _uuid_on_sqlite(element, compiler, **kw):
    return "CHAR(36)"


@compiles(JSONB, "sqlite")
def _jsonb_on_sqlite(element, compiler, **kw):
    return "JSON"


def _ensure_celery_worker_modules():
    """Allow importing the platform's Celery worker task modules when celery/psycopg2 extras are absent."""
    sys.modules.setdefault("openg2p_registry_extensions", package)
    sys.modules.setdefault("openg2p_registry_extensions.config",
                           importlib.import_module(package.__name__ + ".config"))
    try:
        import celery  # noqa: F401
    except ImportError:
        celery_mod = types.ModuleType("celery")

        class _Celery:
            def __init__(self, *args, **kwargs):
                self.conf = SimpleNamespace(beat_schedule={}, update=lambda **kw: None)

            def task(self, *args, **kwargs):
                return lambda fn: fn

        celery_mod.Celery = _Celery
        signals_mod = types.ModuleType("celery.signals")

        class _Signal:
            def __init__(self):
                self.receivers = []

            def connect(self, fn=None, **kwargs):
                if fn is not None:
                    self.receivers.append(fn)
                return fn

        signals_mod.worker_ready = _Signal()
        signals_mod.worker_process_init = _Signal()
        signals_mod.beat_init = _Signal()
        sys.modules["celery"] = celery_mod
        sys.modules["celery.signals"] = signals_mod

    try:
        import xmltodict  # noqa: F401
    except ImportError:
        sys.modules.setdefault("xmltodict", types.ModuleType("xmltodict"))
    try:
        from psycopg2 import extras  # noqa: F401
    except ImportError:
        psycopg2_mod = sys.modules.setdefault("psycopg2", types.ModuleType("psycopg2"))
        psycopg2_mod.extras = types.ModuleType("psycopg2.extras")
        engine_mod = importlib.import_module("openg2p_registry_celery_worker.engine")
        engine_mod.Engine.get_engine = classmethod(lambda cls: None)

    return importlib.import_module("openg2p_registry_celery_worker.tasks.change_request_ingest_worker")


def seeded(model, row):
    values = {}
    for column in model.__table__.columns:
        value = row.get(column.name)
        if value is None or value == "now()":
            continue
        is_json = column.type.__class__.__name__ in ("JSON", "JSONB")
        values[column.name] = json.loads(value) if is_json else value
    return model(**values)


def signed_answer(request, records, *, status="succ", key=SOURCE_KEY, kid="farmer-kid",
                  message_ts=None):
    header = {
        "version": "1.0.0", "message_id": request["header"]["message_id"],
        "message_ts": (message_ts or datetime.now(timezone.utc)).isoformat(),
        "action": "search", "status": status, "sender_id": "farmer-registry", "receiver_id": "crop",
        "is_msg_encrypted": False,
        "meta": {"signature_validation": "enabled", "consent_enforcement": "enabled"},
    }
    message = {
        "transaction_id": request["message"]["transaction_id"],
        "search_response": [{
            "reference_id": request["message"]["search_request"][0]["reference_id"],
            "status": "succ", "data": {"reg_records": records},
        }],
    }
    signature = enricher.detached_sign(
        enricher.canonical({"header": header, "message": message}), _pem(key), "RS256", kid)
    return {"signature": signature, "header": header, "message": message}


def registry_record(farmer_id=FARMER_ID, *, record_status="ACTIVE", approved_at="2026-10-01T10:00:00Z",
                    **fields):
    block = {
        "source_record_id": "src-1", "farmer_id": farmer_id, "fan": FAN,
        "approved_at": approved_at, "record_status": record_status, **fields,
    }
    return {"farmer_personal_details": {}, "farmer_reference": block}


def make_env(monkeypatch, tmp_path, postgres_url=None):
    """Build an isolated real-DB environment running the platform worker, services, and template.

    SQLite in memory, or a schema of its own on the PostgreSQL server of postgres_url."""
    from openg2p_fastapi_common import context as common_context
    from openg2p_fastapi_common.context import component_registry

    models = importlib.import_module(package.__name__ + ".register_domain.models")
    schemas = importlib.import_module(package.__name__ + ".register_domain.schemas")
    services = importlib.import_module(package.__name__ + ".register_domain.services")
    for name, module in (("", package),
                         (".register_domain", importlib.import_module(package.__name__ + ".register_domain")),
                         (".register_domain.models", models),
                         (".register_domain.schemas", schemas),
                         (".register_domain.services", services)):
        monkeypatch.setitem(sys.modules, "openg2p_registry_extensions" + name, module)

    from openg2p_registry_core import models as core
    from openg2p_registry_core.helpers import TemplateHelper
    from openg2p_registry_core.helpers.notification import NotificationHelper
    from openg2p_registry_core.interfaces import G2PRegisterDomainFactory
    from openg2p_registry_core.services import (
        G2PAweIntegrationService,
        G2PRegisterHistoryService,
        g2p_register_change_request_service as cr_service_mod,
    )
    from openg2p_registry_core.services.g2p_attribute_value_validator import G2PAttributeValueValidator
    from openg2p_registry_core.services.g2p_change_request_worker_service import G2PChangeRequestWorkerService
    from openg2p_registry_core.services.g2p_register_change_request_service import G2PRegisterChangeRequestService

    worker = _ensure_celery_worker_modules()

    key_file = tmp_path / "crop.pem"
    key_file.write_text(_pem(CROP_KEY))
    settings = {
        "DCI_URL": "https://farmer.invalid/dci/registry/sync/search",
        "SENDER_ID": "crop", "SOURCE_ID": "farmer-registry", "SIGNING_KID": "crop-kid",
        "SOURCE_PUBLIC_KEY": SOURCE_PUBLIC, "SOURCE_KID": "farmer-kid",
        "SIGNING_KEY_FILE": str(key_file),
        "CONSENT_AUDIENCE": "farmer", "CONSENT_CONTROLLER": "crop",
        "CONSENT_PURPOSE": "check", "CONSENT_SCOPES": "farmer.read",
    }
    for name, value in settings.items():
        monkeypatch.setenv("REGISTRY_FARMER_REFERENCE_" + name, value)

    state = {"respond": lambda req: httpx.Response(200, json=signed_answer(req, [registry_record(**STORED)])),
             "searches": 0, "awe": []}
    real_client = httpx.Client

    def transport_handler(http_request):
        state["searches"] += 1
        return state["respond"](json.loads(http_request.content))

    monkeypatch.setattr(enricher.httpx, "Client",
                        lambda **kw: real_client(transport=httpx.MockTransport(transport_handler), **kw))

    async def capture_workflow(self, session, change_request, domain_fields, **kwargs):
        state["awe"].append({
            "change_request_id": change_request.change_request_id,
            "section_id": change_request.section_id,
            "created_by": change_request.created_by,
            "requester": kwargs.get("requester"),
            "facts": [dict(item) for item in domain_fields or []],
        })

    async def noop(*args, **kwargs):
        return None

    async def no_outgest(self, *args, **kwargs):
        return None

    monkeypatch.setattr(G2PAweIntegrationService, "start_change_request_workflow", capture_workflow)
    monkeypatch.setattr(NotificationHelper, "dispatch_change_request_notification", noop)
    monkeypatch.setattr(G2PRegisterChangeRequestService, "_fanout_outgest_for_change_request", no_outgest)
    monkeypatch.setattr(worker, "_process_change_request_ingest_async", worker._process_change_request_ingest_async)
    monkeypatch.setattr(worker._config, "worker_max_attempts", 2)

    if postgres_url:
        schema = "farmer_copy_" + uuid4().hex
        engine = create_async_engine(postgres_url, poolclass=NullPool,
                                     connect_args={"server_settings": {"search_path": schema}})
    else:
        engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)

        @event.listens_for(engine.sync_engine, "connect")
        def _sqlite_pg_funcs(connection, _):
            connection.create_function("hashtextextended", 2, lambda key, seed: 0)
            connection.create_function("pg_advisory_xact_lock", 1, lambda key: None)

    sessions = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(worker, "_session_maker", sessions)
    monkeypatch.setattr(cr_service_mod, "get_async_session_maker", lambda: sessions)
    monkeypatch.setattr(common_context, "get_async_session_maker", lambda: sessions)

    saved_components = list(component_registry)
    G2PRegisterDomainFactory()
    G2PAttributeValueValidator()
    G2PAweIntegrationService()
    G2PRegisterHistoryService()
    G2PRegisterChangeRequestService()
    G2PChangeRequestWorkerService()
    template_helper = TemplateHelper()
    monkeypatch.setattr(
        template_helper, "get_template",
        lambda doc_store_id, bucket=None: (SOURCE / "templates/crop_farmer_search_response_intake.j2").read_text(encoding="utf-8"),
    )
    assert pipeline_change_request.install()

    async def setup(farmer_fields=None, record_status="ACTIVE"):
        tables = (
            core.G2PRegisterDefinition, core.G2PRegisterSection, core.G2PRegisterUITab,
            core.G2PRegisterUITabSection, core.G2PRegisterChangeRequest,
            core.G2PRegisterChangeRequestPayload, core.G2PRegisterChangeRequestDocument,
            core.G2PRegisterVerification,
            core.G2PRegistryDocument, core.IncomingTemplate, core.IncomingClassifiedData,
            core.IncomingEnrichedTransformedData, core.IncomingRawDataPayload,
            core.G2PRegisterSectionDocument,
            models.G2PRegisterFarmer, models.G2PRegisterHistoryFarmer, models.G2PRegisterCropSown,
        )
        async with engine.begin() as connection:
            if postgres_url:
                await connection.execute(CreateSchema(schema))
            for model in tables:
                await connection.execute(CreateTable(model.__table__))
        async with sessions.begin() as session:
            for model, table in ((core.G2PRegisterDefinition, "g2p_register_definitions"),
                                 (core.G2PRegisterSection, "g2p_register_sections"),
                                 (core.G2PRegisterUITab, "g2p_register_ui_tabs"),
                                 (core.G2PRegisterUITabSection, "g2p_register_ui_tab_sections")):
                found = {}
                for row in rows(table):
                    if row["register_id"] != FARMER_REGISTER:
                        continue
                    if "section_id" in row and row["section_id"] not in (IDENTITY, STATUS, LOCATION):
                        continue
                    found[row[model.__table__.primary_key.columns.keys()[0]]] = row
                session.add_all(seeded(model, row) for row in found.values())
            session.add(core.G2PRegistryDocument(
                document_id=TEMPLATE_DOC_ID, document_store_id=TEMPLATE_DOC_ID,
                bucket="templates", source_filename="crop_farmer_search_response_intake.j2",
                created_by="seed", created_at=datetime.now(),
            ))
            session.add(core.IncomingTemplate(
                template_id="tpl-1", register_id=FARMER_REGISTER, data_model_id=PROFILE_MODEL_ID,
                template_document_id=TEMPLATE_DOC_ID, jsonld_expansion_required=False,
                created_at=datetime.now(),
            ))
            data = {**STORED, **(farmer_fields or {})}
            session.add(models.G2PRegisterFarmer(
                internal_record_id="farmer-1", functional_record_id=FARMER_ID, farmer_id=FARMER_ID,
                fayda_fan_id=FAN, record_name=data["farmer_name"], search_text=data["farmer_name"],
                record_status=record_status, record_status_reason="Moved" if record_status == "INACTIVE" else None,
                created_by="officer", created_at=datetime.now(),
                last_approved_at=datetime.now(), last_approved_by="officer", **data,
            ))

    async def add_notice(ingest_id, *, farmer_id=FARMER_ID, notice_names=None, partner_id="crop",
                         status_value="PENDING", transformation_status="PROCESSED", error=None,
                         transformed=None):
        notice = {"event_id": ingest_id, "farmer_id": farmer_id,
                  "event_type": "farmer-registry.farmer-profile.v1",
                  "farmer_reference": {"farmer_id": farmer_id, **(notice_names or {})}}
        async with sessions.begin() as session:
            session.add(core.IncomingClassifiedData(
                ingest_id=ingest_id, data_model_id=PROFILE_MODEL_ID, semantic_pattern_id="profile",
                partner_id=partner_id, register_id=FARMER_REGISTER, section_id=IDENTITY,
                internal_record_id="farmer-1", pipeline_action="UPDATE",
                classified_date_time=datetime.now(), transformation_status=transformation_status,
                ingestion_status=status_value, ingestion_number_of_attempts=0,
                ingestion_latest_error_code=error,
            ))
            session.add(core.IncomingRawDataPayload(
                ingest_id=ingest_id, raw_data_json={"body": {"message": {"payload": notice}}},
            ))
            if transformation_status == "PROCESSED":
                session.add(core.IncomingEnrichedTransformedData(
                    ingest_id=ingest_id, enriched_data_json=notice,
                    transformed_data_json=transformed or {"cs_farmer_identity": [{}]},
                ))

    async def run_worker(ingest_id):
        try:
            await worker._process_change_request_ingest_async(ingest_id)
        except Exception as err:  # noqa: BLE001
            return str(err)
        return None

    async def approve(cr_id, actor="officer"):
        return await G2PRegisterChangeRequestService.get_component().approve_change_request(cr_id, approved_by=actor)

    async def reject(cr_id, reason="Rejected", actor="officer"):
        return await G2PRegisterChangeRequestService.get_component().reject_change_request(
            cr_id, reason=reason, rejected_by=actor)

    async def cancel(cr_id, actor="officer"):
        async with sessions.begin() as session:
            cr = await session.get(core.G2PRegisterChangeRequest, cr_id)
            G2PRegisterChangeRequestService.get_component()._set_change_request_approval_state(
                cr, approval_status="CANCELLED", actor_name=actor, session=session)

    async def add_person_cr(cr_id, section_id, payload, *, created_by="alex.carter",
                            partner_id="PARTNER_FARMER_REGISTRY"):
        async with sessions.begin() as session:
            tab_id = (await session.execute(
                select(core.G2PRegisterUITabSection.tab_id)
                .where(core.G2PRegisterUITabSection.section_id == section_id))).scalar_one()
            session.add(core.G2PRegisterChangeRequest(
                change_request_id=cr_id, record_name="stored", register_id=FARMER_REGISTER, tab_id=tab_id,
                internal_record_id="farmer-1", section_id=section_id, section_register_id=FARMER_REGISTER,
                source_partner_id=partner_id, change_request_source="STAFF_PORTAL",
                created_by=created_by, created_at=datetime.now(),
                no_of_verifications_required=0, no_of_verifications_done=0, approval_status="PENDING",
            ))
            session.add(core.G2PRegisterChangeRequestPayload(
                change_request_id=cr_id,
                change_payload=[{"edit_action": "UPDATE", "internal_record_id": "farmer-1", **payload}],
                search_text="stored",
            ))

    async def drain():
        """Run any PENDING notices until none remain PENDING (simulating the scheduler)."""
        while True:
            async with sessions() as session:
                ids = (await session.execute(
                    select(core.IncomingClassifiedData.ingest_id)
                    .where(core.IncomingClassifiedData.ingestion_status == "PENDING")
                    .order_by(core.IncomingClassifiedData.ingest_id))).scalars().all()
            if not ids:
                return
            for ingest_id in ids:
                await run_worker(ingest_id)

    async def snapshot():
        async with sessions() as session:
            farmer = await session.get(models.G2PRegisterFarmer, "farmer-1")
            crs = (await session.execute(select(core.G2PRegisterChangeRequest))).scalars().all()
            notices = (await session.execute(select(core.IncomingClassifiedData))).scalars().all()
            enriched = (await session.execute(select(core.IncomingEnrichedTransformedData))).scalars().all()
            history = (await session.execute(select(models.G2PRegisterHistoryFarmer))).scalars().all()
            return SimpleNamespace(farmer=farmer, crs=crs, notices=notices, enriched=enriched, history=history)

    # Wire score services as no-ops so approve_change_request works without score queue setup.
    from openg2p_registry_core.services.g2p_completion_score_service import G2PCompletionScoreService
    from openg2p_registry_core.services.g2p_score_compute_service import G2PScoreComputeService
    monkeypatch.setattr(G2PCompletionScoreService, "enqueue_completion_score_computations", noop)
    monkeypatch.setattr(G2PScoreComputeService, "enqueue_score_computations_for_change_request", noop)
    G2PScoreComputeService()

    def cleanup():
        component_registry[:] = saved_components

        async def close():
            if postgres_url:
                async with engine.begin() as connection:
                    await connection.execute(DropSchema(schema, cascade=True, if_exists=True))
            await engine.dispose()

        asyncio.run(close())

    return SimpleNamespace(
        core=core, models=models, sessions=sessions, state=state,
        setup=setup, add_notice=add_notice, run_worker=run_worker, drain=drain,
        approve=approve, reject=reject, cancel=cancel, add_person_cr=add_person_cr,
        snapshot=snapshot, cleanup=cleanup,
    )


@pytest.fixture()
def env(monkeypatch, tmp_path):
    instance = make_env(monkeypatch, tmp_path)
    yield instance
    instance.cleanup()


def test_only_the_signed_answer_counts_and_stored_data_is_overwritten(env):
    async def run():
        await env.setup()
        await env.add_notice("ing-1", notice_names={"first_name": "MessageName", "last_name": "MessageLast"})
        env.state["respond"] = lambda req: httpx.Response(200, json=signed_answer(
            req, [registry_record(first_name="Dawit", middle_name="Kebede", last_name="Alemu")]))
        assert await env.run_worker("ing-1") is None
        snap = await env.snapshot()
        assert len(snap.crs) == 1
        assert snap.crs[0].created_by == "Farmer Registry"
        assert env.state["awe"][0]["requester"] == "Farmer Registry"
        assert env.state["awe"][0]["facts"][0]["source"] == "farmer-registry"
        assert snap.enriched[0].enriched_data_json["farmer_reference"]["first_name"] == "Dawit"
        assert snap.enriched[0].transformed_data_json["cs_farmer_identity"][0]["first_name"] == "Dawit"
        await env.approve(snap.crs[0].change_request_id, actor="approver")
        await env.drain()
        snap = await env.snapshot()
        assert snap.farmer.first_name == "Dawit"
        assert snap.farmer.farmer_name == "Dawit Kebede Alemu"
        assert snap.notices[0].ingestion_status == "PROCESSED"
        assert snap.history[0].created_by == "Farmer Registry"
    asyncio.run(run())


@pytest.mark.parametrize("bad_respond, expected", [
    (lambda req: httpx.Response(200, json=signed_answer(req, [registry_record(**STORED)], key=OTHER_KEY)), "could not be verified"),
    (lambda req: httpx.Response(200, json=signed_answer(req, [registry_record(farmer_id="FR-9999999999", **STORED)])), "different farmers"),
    (lambda req: httpx.Response(503), "could not be reached"),
], ids=["wrong_signature", "another_farmer", "unavailable"])
def test_bad_search_answer_makes_no_request_and_retries(env, bad_respond, expected):
    async def run():
        await env.setup()
        await env.add_notice("ing-1")
        env.state["respond"] = bad_respond
        err = await env.run_worker("ing-1")
        assert err and expected in err
        snap = await env.snapshot()
        assert snap.crs == []
        assert snap.notices[0].ingestion_status == "PENDING"
        assert snap.notices[0].ingestion_number_of_attempts == 1
        # Next call succeeds.
        env.state["respond"] = lambda req: httpx.Response(200, json=signed_answer(
            req, [registry_record(first_name="Dawit", middle_name="Kebede", last_name="Alemu")]))
        assert await env.run_worker("ing-1") is None
        snap = await env.snapshot()
        assert len(snap.crs) == 1
        await env.approve(snap.crs[0].change_request_id)
        await env.drain()
        assert (await env.snapshot()).farmer.first_name == "Dawit"
    asyncio.run(run())


def test_inactive_and_back_marks_crop_sown_records(env):
    async def run():
        await env.setup()
        async with env.sessions.begin() as session:
            session.add(env.models.G2PRegisterCropSown(
                internal_record_id="crop-1", link_internal_record_id="farmer-1",
                farmer_id=FARMER_ID, record_status="ACTIVE", record_status_reason=None,
                created_by="officer", created_at=datetime.now(),
                last_approved_at=datetime.now(), last_approved_by="officer",
            ))
        await env.add_notice("ing-1")
        env.state["respond"] = lambda req: httpx.Response(200, json=signed_answer(
            req, [registry_record(**STORED, record_status="INACTIVE", record_status_reason="Moved")]))
        assert await env.run_worker("ing-1") is None
        cr1 = (await env.snapshot()).crs[0]
        assert cr1.section_id == STATUS
        await env.approve(cr1.change_request_id)
        await env.drain()
        async with env.sessions() as session:
            crop = await session.get(env.models.G2PRegisterCropSown, "crop-1")
            assert crop.record_status_reason == pipeline_change_request.INACTIVE_REASON
        assert (await env.snapshot()).farmer.record_status == "INACTIVE"

        # Back to ACTIVE
        await env.add_notice("ing-2")
        env.state["respond"] = lambda req: httpx.Response(200, json=signed_answer(
            req, [registry_record(**STORED, record_status="ACTIVE", approved_at="2026-10-02T10:00:00Z")]))
        assert await env.run_worker("ing-2") is None
        cr2 = [c for c in (await env.snapshot()).crs if c.change_request_id != cr1.change_request_id][0]
        await env.approve(cr2.change_request_id)
        await env.drain()
        async with env.sessions() as session:
            crop = await session.get(env.models.G2PRegisterCropSown, "crop-1")
            assert crop.record_status_reason is None
        assert (await env.snapshot()).farmer.record_status == "ACTIVE"
    asyncio.run(run())


def test_name_and_status_together_go_one_after_the_other(env):
    async def run():
        await env.setup(record_status="ACTIVE")
        await env.add_notice("ing-1")
        env.state["respond"] = lambda req: httpx.Response(200, json=signed_answer(
            req, [registry_record(first_name="Marta", middle_name="Kebede", last_name="Alemu",
                                  record_status="INACTIVE", approved_at="2026-10-01T12:00:00Z")]))
        assert await env.run_worker("ing-1") is None
        snap = await env.snapshot()
        assert len(snap.crs) == 1 and snap.crs[0].section_id == IDENTITY
        assert snap.notices[0].ingestion_status == "NOT_APPLICABLE"
        assert FARMER_ID in snap.notices[0].ingestion_latest_error_code
        await env.approve(snap.crs[0].change_request_id)
        # Woken in the same transaction
        assert (await env.snapshot()).notices[0].ingestion_status == "PENDING"
        assert await env.run_worker("ing-1") is None
        snap = await env.snapshot()
        assert len(snap.crs) == 2
        cr_status = [c for c in snap.crs if c.section_id == STATUS][0]
        assert snap.notices[0].ingestion_status == "NOT_APPLICABLE"
        await env.approve(cr_status.change_request_id)
        assert await env.run_worker("ing-1") is None
        snap = await env.snapshot()
        assert snap.farmer.first_name == "Marta" and snap.farmer.record_status == "INACTIVE"
        assert snap.notices[0].ingestion_status == "PROCESSED"
    asyncio.run(run())


def test_two_notices_at_once_and_older_answer_ignored(env):
    async def run():
        await env.setup()
        await env.add_notice("ing-1")
        await env.add_notice("ing-2")
        # Both notices arrive; ing-1 starts first with the newer answer.
        env.state["respond"] = lambda req: httpx.Response(200, json=signed_answer(
            req, [registry_record(first_name="Dawit", middle_name="Kebede", last_name="Alemu",
                                  approved_at="2026-10-02T10:00:00Z")]))
        assert await env.run_worker("ing-1") is None
        assert await env.run_worker("ing-2") is None
        snap = await env.snapshot()
        assert len(snap.crs) == 1
        n2 = next(n for n in snap.notices if n.ingest_id == "ing-2")
        assert n2.ingestion_status == "NOT_APPLICABLE"
        assert n2.ingestion_number_of_attempts == 0
        await env.approve(snap.crs[0].change_request_id)
        await env.drain()
        # Repeated notice with the same answer makes no second request.
        await env.add_notice("ing-3")
        assert await env.run_worker("ing-3") is None
        # Delayed older answer changes nothing.
        await env.add_notice("ing-old")
        env.state["respond"] = lambda req: httpx.Response(200, json=signed_answer(
            req, [registry_record(first_name="OldName", middle_name="Kebede", last_name="Alemu",
                                  approved_at="2026-10-01T00:00:00Z")]))
        assert await env.run_worker("ing-old") is None
        snap = await env.snapshot()
        assert len(snap.crs) == 1
        assert snap.farmer.first_name == "Dawit"
        assert all(n.ingestion_status == "PROCESSED" for n in snap.notices)
    asyncio.run(run())


@pytest.mark.parametrize("section_id, payload, decision", [
    (IDENTITY, {"first_name": "Manual"}, "approve"),
    (IDENTITY, {"first_name": "Manual"}, "reject"),
    (LOCATION, {"latitude": 9.0}, "approve"),
    (LOCATION, {"latitude": 9.0}, "reject"),
])
def test_person_request_on_same_or_other_section_keeps_both_history_entries(env, section_id, payload, decision):
    async def run():
        await env.setup()
        await env.add_person_cr("person-cr", section_id, payload, created_by="alex.carter")
        await env.add_notice("ing-1")
        env.state["respond"] = lambda req: httpx.Response(200, json=signed_answer(
            req, [registry_record(first_name="Dawit", middle_name="Kebede", last_name="Alemu")]))
        assert await env.run_worker("ing-1") is None
        snap = await env.snapshot()
        assert [c.change_request_id for c in snap.crs] == ["person-cr"]
        assert snap.notices[0].ingestion_status == "NOT_APPLICABLE"
        assert snap.notices[0].ingestion_number_of_attempts == 0
        if decision == "approve":
            await env.approve("person-cr", actor="nina.patel")
        else:
            await env.reject("person-cr", actor="nina.patel")
        assert (await env.snapshot()).notices[0].ingestion_status == "PENDING"
        assert await env.run_worker("ing-1") is None
        reg_cr = next(c for c in (await env.snapshot()).crs if c.change_request_id != "person-cr")
        assert reg_cr.created_by == "Farmer Registry"
        await env.approve(reg_cr.change_request_id, actor="nina.patel")
        await env.drain()
        snap = await env.snapshot()
        assert snap.farmer.first_name == "Dawit"
        person_cr = next(c for c in snap.crs if c.change_request_id == "person-cr")
        assert person_cr.approval_status == ("APPROVED" if decision == "approve" else "REJECTED")
        assert person_cr.created_by == "alex.carter"
        creators = [h.created_by for h in snap.history]
        assert "Farmer Registry" in creators
        if decision == "approve":
            assert "alex.carter" in creators
    asyncio.run(run())


def test_middle_name_emptied_and_missing_middle_name_preserved(env):
    async def run():
        await env.setup()
        # Missing middle_name changes nothing and preserves existing middle_name.
        await env.add_notice("ing-missing")
        env.state["respond"] = lambda req: httpx.Response(200, json=signed_answer(
            req, [registry_record(first_name="Abebe", last_name="Alemu")]))
        assert await env.run_worker("ing-missing") is None
        snap = await env.snapshot()
        assert snap.crs == [] and snap.farmer.middle_name == "Kebede"
        # Empty / null middle_name empties it in Crop.
        await env.add_notice("ing-empty")
        env.state["respond"] = lambda req: httpx.Response(200, json=signed_answer(
            req, [registry_record(first_name="Abebe", middle_name=None, last_name="Alemu")]))
        assert await env.run_worker("ing-empty") is None
        cr = (await env.snapshot()).crs[0]
        await env.approve(cr.change_request_id)
        await env.drain()
        snap = await env.snapshot()
        assert snap.farmer.middle_name is None
        assert snap.farmer.farmer_name == "Abebe Alemu"
    asyncio.run(run())


def test_rejected_request_does_not_loop_and_restart_wakes_only_waiting_notices(env):
    async def run():
        await env.setup()
        await env.add_notice("ing-1")
        # Platform NOT_APPLICABLE notice (not transformed yet) must never be woken.
        await env.add_notice("ing-untransformed", status_value="NOT_APPLICABLE",
                             transformation_status="PENDING", error=None)
        # Simulated restart with a waiting notice whose record has no pending CR.
        await env.add_notice("ing-restart", status_value="NOT_APPLICABLE",
                             transformation_status="PROCESSED",
                             error=f"Waiting for another request of farmer {FARMER_ID}")
        env.state["respond"] = lambda req: httpx.Response(200, json=signed_answer(
            req, [registry_record(first_name="Dawit", middle_name="Kebede", last_name="Alemu")]))
        assert await env.run_worker("ing-1") is None
        snap = await env.snapshot()
        by_id = {n.ingest_id: n for n in snap.notices}
        assert by_id["ing-restart"].ingestion_status == "PENDING"
        assert by_id["ing-untransformed"].ingestion_status == "NOT_APPLICABLE"
        cr = snap.crs[0]
        await env.reject(cr.change_request_id)
        assert await env.run_worker("ing-1") is None
        by_id = {n.ingest_id: n for n in (await env.snapshot()).notices}
        assert by_id["ing-1"].ingestion_status == "FAILED"
        assert "rejected" in by_id["ing-1"].ingestion_latest_error_code
        assert len((await env.snapshot()).crs) == 1
    asyncio.run(run())


def test_wake_failure_does_not_break_person_approval(env, monkeypatch):
    async def run():
        await env.setup()
        await env.add_person_cr("person-cr", IDENTITY, {"first_name": "Manual"})
        await env.add_notice("ing-1", status_value="NOT_APPLICABLE",
                             transformation_status="PROCESSED",
                             error=f"Waiting for another request of farmer {FARMER_ID}")

        def boom(*_args, **_kwargs):
            raise RuntimeError("wake failed")

        monkeypatch.setattr(pipeline_change_request, "_wake_waiting_notices", boom)
        await env.approve("person-cr", actor="nina.patel")
        snap = await env.snapshot()
        assert snap.crs[0].approval_status == "APPROVED"
        assert snap.farmer.first_name == "Manual"
    asyncio.run(run())


def test_cancelled_request_wakes_waiting_notice_and_does_not_loop(env):
    async def run():
        await env.setup()
        await env.add_notice("ing-1")
        env.state["respond"] = lambda req: httpx.Response(200, json=signed_answer(
            req, [registry_record(first_name="Dawit", middle_name="Kebede", last_name="Alemu")]))
        assert await env.run_worker("ing-1") is None
        cr = (await env.snapshot()).crs[0]
        await env.cancel(cr.change_request_id)
        assert (await env.snapshot()).notices[0].ingestion_status == "PENDING"
        assert await env.run_worker("ing-1") is None
        notice = (await env.snapshot()).notices[0]
        assert notice.ingestion_status == "FAILED"
        assert "cancelled" in notice.ingestion_latest_error_code
        assert len((await env.snapshot()).crs) == 1
    asyncio.run(run())


def answers_with(**fields):
    names = {**STORED, **fields}
    names.pop("farmer_name")
    return lambda request: httpx.Response(200, json=signed_answer(request, [registry_record(**names)]))


@pytest.mark.parametrize("decided", [True, False], ids=["approved", "still_open"])
def test_a_persons_change_during_the_search_is_seen(env, decided):
    async def run():
        await env.setup()
        await env.add_notice("ing-1")
        loop, answer = asyncio.get_running_loop(), answers_with(first_name="Dawit")

        async def person():
            await env.add_person_cr("person-cr", IDENTITY, {"first_name": "Dawit", "farmer_name": "Dawit Kebede Alemu"})
            if decided:
                await env.approve("person-cr")

        def respond(request):
            asyncio.run_coroutine_threadsafe(person(), loop).result(timeout=20)
            return answer(request)

        env.state["respond"] = respond
        assert await env.run_worker("ing-1") is None
        snap = await env.snapshot()
        assert [cr.change_request_id for cr in snap.crs] == ["person-cr"]
        assert snap.notices[0].ingestion_status == ("PROCESSED" if decided else "NOT_APPLICABLE")
    asyncio.run(run())


def test_a_time_that_no_answer_gave_does_not_hold_back_the_farmer(env):
    async def run():
        await env.setup()
        # An earlier notice whose stored data names a far time; its request was not made from an answer.
        await env.add_person_cr("earlier", IDENTITY, {"first_name": "Abebe"}, created_by="system")
        await env.approve("earlier")
        await env.add_notice("ing-0", status_value="PROCESSED", notice_names={"approved_at": "2099-01-01T00:00:00Z"})
        async with env.sessions.begin() as session:
            (await session.get(env.core.IncomingClassifiedData, "ing-0")).change_request_id = "earlier"
        await env.add_notice("ing-1")
        env.state["respond"] = answers_with(first_name="Dawit")
        assert await env.run_worker("ing-1") is None
        assert [cr.created_by for cr in (await env.snapshot()).crs] == ["system", "Farmer Registry"]
    asyncio.run(run())


def test_a_persons_later_change_is_followed_by_the_farmers_state_again(env):
    async def run():
        await env.setup()
        await env.add_notice("ing-1")
        env.state["respond"] = answers_with(first_name="Dawit")
        await env.run_worker("ing-1")
        await env.approve((await env.snapshot()).crs[0].change_request_id)
        await env.add_person_cr("person-cr", IDENTITY, {"first_name": "Manual"})
        await env.run_worker("ing-1")
        await env.approve("person-cr")
        await env.run_worker("ing-1")
        (last,) = [cr for cr in (await env.snapshot()).crs if cr.approval_status == "PENDING"]
        await env.approve(last.change_request_id)
        await env.drain()
        snap = await env.snapshot()
        assert snap.farmer.first_name == "Dawit" and snap.notices[0].ingestion_status == "PROCESSED"
        assert len(snap.crs) == 3
    asyncio.run(run())


def test_two_notices_do_not_keep_each_other_going_over_a_difference_that_stays(env, monkeypatch):
    async def run():
        await env.setup()
        await env.add_notice("ing-1")
        await env.add_notice("ing-2")
        env.state["respond"] = answers_with()
        monkeypatch.setattr(pipeline_change_request, "_identity_changed", lambda row, farmer: True)
        for _ in range(6):
            await env.drain()
            for cr in (await env.snapshot()).crs:
                if cr.approval_status == "PENDING":
                    await env.approve(cr.change_request_id)
        snap = await env.snapshot()
        assert {notice.ingestion_status for notice in snap.notices} == {"FAILED"} and len(snap.crs) == 2
    asyncio.run(run())


def test_an_answer_without_identity_data_is_not_taken_as_no_change(env, monkeypatch):
    transform = importlib.import_module("openg2p_registry_celery_worker.tasks.ingest_data_transformation_worker")
    monkeypatch.setattr(transform, "_transform_enriched_data_json", lambda *args: {"cs_farmer_identity": [{}]})

    async def run():
        await env.setup()
        await env.add_notice("ing-1")
        assert await env.run_worker("ing-1")
        assert (await env.snapshot()).notices[0].ingestion_status == "PENDING"
    asyncio.run(run())


def test_the_start_of_the_worker_takes_up_waiting_notices(env, monkeypatch):
    signals = importlib.import_module("celery.signals")
    worker = importlib.import_module("openg2p_registry_celery_worker.tasks.change_request_ingest_worker")
    connected = []
    monkeypatch.setattr(signals, "worker_ready",
                        SimpleNamespace(connect=lambda receiver, **options: connected.append((receiver, options))))

    async def original(ingest_id):
        return None

    monkeypatch.setattr(worker, "_process_change_request_ingest_async", original)
    assert pipeline_change_request._install_profile_status_hook()
    ((receiver, options),) = connected
    assert options == {"weak": False}  # else Celery drops the function at once

    async def prepare():
        await env.setup()
        await env.add_notice("ing-1", status_value="NOT_APPLICABLE", error=f"Waiting for another request of farmer {FARMER_ID}")
        await env.add_notice("ing-2", status_value="NOT_APPLICABLE", transformation_status="PENDING")

    disposed = []

    async def dispose():
        disposed.append(True)

    loop = asyncio.new_event_loop()
    monkeypatch.setattr(worker, "_loop", loop)
    loop.run_until_complete(prepare())
    engine = SimpleNamespace(dispose=dispose)
    monkeypatch.setattr(worker, "_session_maker", type("Maker", (), {"kw": {"bind": engine}, "__call__": lambda self: env.sessions()})())
    receiver()
    states = {n.ingest_id: n.ingestion_status for n in loop.run_until_complete(env.snapshot()).notices}
    loop.close()
    assert states == {"ing-1": "PENDING", "ing-2": "NOT_APPLICABLE"} and disposed == [True]


def test_a_name_crop_refuses_leaves_the_full_reason_on_the_notice(env):
    async def run():
        await env.setup()
        await env.add_notice("ing-1")
        env.state["respond"] = lambda req: httpx.Response(200, json=signed_answer(
            req, [registry_record(first_name="W/Mariam", middle_name="Kebede", last_name="Alemu",
                                  record_status="INACTIVE")]))
        await env.run_worker("ing-1")
        snap = await env.snapshot()
        reason = snap.notices[0].ingestion_latest_error_code
        assert "First name: use 1 to 100 letters" in reason  # the field and the rule, never the value
        assert "Mariam" not in reason and "Kebede" not in reason
        assert snap.crs == []
        assert snap.farmer.record_status == "ACTIVE"
    asyncio.run(run())
