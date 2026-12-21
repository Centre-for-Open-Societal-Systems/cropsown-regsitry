"""A Farmer's status follows the Farmer Registry's profile notice (record status section)."""
import asyncio
import sys
import types
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sqlalchemy import Date, String
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from openg2p_registry_cropsown_extension.farmer_reference import request, status

FARMER = "FR-0123456789"
SEEDS = Path(__file__).parents[1] / "src" / "openg2p_registry_cropsown_extension" / "meta_data"


class Base(DeclarativeBase):
    pass


class Farmer(Base):
    __tablename__ = "farmers"
    internal_record_id: Mapped[str] = mapped_column(String, primary_key=True)
    functional_record_id: Mapped[str] = mapped_column(String, nullable=True)
    record_status: Mapped[str] = mapped_column(String)
    farmer_id: Mapped[str] = mapped_column(String, nullable=True)
    fayda_fan_id: Mapped[str] = mapped_column(String, nullable=True)
    fayda_fin: Mapped[str] = mapped_column(String, nullable=True)
    first_name: Mapped[str] = mapped_column(String, nullable=True)
    middle_name: Mapped[str] = mapped_column(String, nullable=True)
    last_name: Mapped[str] = mapped_column(String, nullable=True)
    gender: Mapped[str] = mapped_column(String, nullable=True)
    date_of_birth: Mapped[date] = mapped_column(Date, nullable=True)
    mobile_number: Mapped[str] = mapped_column(String, nullable=True)
    marital_status: Mapped[str] = mapped_column(String, nullable=True)
    registration_date: Mapped[date] = mapped_column(Date, nullable=True)


class CropSown(Base):
    __tablename__ = "crop_sown"
    internal_record_id: Mapped[str] = mapped_column(String, primary_key=True)
    link_internal_record_id: Mapped[str] = mapped_column(String, nullable=True)
    farmer_id: Mapped[str] = mapped_column(String, nullable=True)
    record_status: Mapped[str] = mapped_column(String)
    record_status_reason: Mapped[str] = mapped_column(String, nullable=True)


def notice(record_status, farmer_id=FARMER, reason=None):
    ref = {"farmer_id": farmer_id, "record_status": record_status}
    if reason is not None:
        ref["record_status_reason"] = reason
    return {"event_type": "farmer-registry.farmer-profile.v1", "farmer_id": farmer_id,
            "farmer_reference": ref}


def _fake_module(name, **attrs):
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    return mod


class StatusFromNoticeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine = create_async_engine("sqlite+aiosqlite://")
        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        self.original_model = status._farmer_model
        status._farmer_model = lambda: Farmer
        self.requests = []

    async def asyncTearDown(self):
        status._farmer_model = self.original_model
        await self.engine.dispose()

    async def follow(self, farmers, message):
        async def create(session, internal_record_id, new_status):
            self.requests.append((internal_record_id, new_status))
        async with self.sessions.begin() as session:
            session.add_all([Farmer(internal_record_id=i, functional_record_id=f, record_status=s)
                             for i, f, s in farmers])
        async with self.sessions() as session:
            return await status.follow_notice_status(session, message, create)

    async def test_deactivation_is_applied(self):
        self.assertTrue(await self.follow([("a", FARMER, "ACTIVE")], notice("INACTIVE")))
        self.assertEqual(self.requests, [("a", "INACTIVE")])

    async def test_reactivation_is_applied(self):
        self.assertTrue(await self.follow([("a", FARMER, "INACTIVE")], notice("ACTIVE")))
        self.assertEqual(self.requests, [("a", "ACTIVE")])

    async def test_same_status_is_ignored(self):
        self.assertFalse(await self.follow([("a", FARMER, "INACTIVE")], notice("INACTIVE")))
        self.assertEqual(self.requests, [])

    async def test_other_values_are_ignored(self):
        for value in ("ARCHIVED", "", None, 5, "active"):
            self.assertFalse(await self.follow([], notice(value)))
        self.assertEqual(self.requests, [])

    async def test_unknown_or_archived_farmer_is_ignored(self):
        self.assertFalse(await self.follow([("b", FARMER, "ARCHIVED")], notice("INACTIVE")))
        self.assertFalse(await self.follow([], notice("INACTIVE", "FR-9999999999")))
        self.assertEqual(self.requests, [])

    async def test_notice_without_a_profile_is_ignored(self):
        self.assertFalse(await self.follow([], {"farmer_id": FARMER}))
        self.assertEqual(self.requests, [])

    async def test_status_reason_from_notice_is_carried_and_trimmed(self):
        seen = []

        async def create(session, internal_record_id, new_status, reason=None):
            seen.append((internal_record_id, new_status, reason))

        async with self.sessions.begin() as session:
            session.add(Farmer(internal_record_id="a", functional_record_id=FARMER, record_status="ACTIVE"))
        async with self.sessions() as session:
            self.assertTrue(await status.follow_notice_status(
                session, notice("INACTIVE", reason="  Moved out of district  "), create
            ))
        self.assertEqual(seen, [("a", "INACTIVE", "Moved out of district")])
        self.assertIsNone(status.notice_reason(notice("INACTIVE", reason="   ")))
        self.assertIsNone(status.notice_reason(notice("INACTIVE")))


class StatusPolicyTests(unittest.TestCase):
    def test_status_section_uses_the_same_approval_policy_as_the_identity_section(self):
        text = (SEEDS / "awe-integration" / "g2p_registry_awe_policy_configurations.sql").read_text()
        rows = [line for line in text.splitlines() if "verified-update-skips-review" in line]
        sections = {"cropsown_farmer_identity_section_01", "cropsown_farmer_record_header"}
        self.assertEqual({s for s in sections for line in rows if s in line}, sections)

    def test_registration_date_widget_does_not_default_to_today(self):
        text = (SEEDS / "register-metadata" / "g2p_register_sections.sql").read_text()
        start = text.index("'cropsown_farmer_identity_section_01'")
        end = text.index("'cropsown_farmer_location_section_02'", start)
        identity_section = text[start:end]
        reg_date = identity_section[identity_section.index('"widget-id": "registration_date"'):]
        reg_date = reg_date[:reg_date.index("}")]
        self.assertNotIn('"widget-data-default"', reg_date)


class WorkerProfileStatusHookTests(unittest.IsolatedAsyncioTestCase):
    """Profile notices processed by the Celery worker create the companion status change request."""

    async def _run_hook(self, classified, raw_payload):
        from openg2p_registry_cropsown_extension import pipeline_change_request

        class Session:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def get(self, model, key):
                return classified if model is Classified else raw_payload

            async def commit(self):
                self.committed = True

        class Classified:
            pass

        class RawPayload:
            pass

        class Action:
            UPDATE = SimpleNamespace(value="UPDATE")

        session = Session()
        session.committed = False
        core_models = _fake_module(
            "openg2p_registry_core.models",
            IncomingClassifiedData=Classified,
            IncomingRawDataPayload=RawPayload,
            PipelineActionEnum=Action,
        )
        with mock.patch.dict(sys.modules, {"openg2p_registry_core.models": core_models}), \
                mock.patch.object(status, "follow_notice_status", mock.AsyncMock(return_value=True)) as follow, \
                mock.patch.object(status, "create_status_request", mock.AsyncMock()) as create:
            await pipeline_change_request._follow_profile_status("ing-1", lambda: session)
        return follow, create, session.committed

    async def test_update_profile_notice_triggers_status_request_without_verify_signature(self):
        classified = SimpleNamespace(
            change_request_id="cr-1", pipeline_action="UPDATE", partner_id="Crop_sown_partner_internal"
        )
        raw = SimpleNamespace(raw_data_json={"body": {"message": {"payload": notice("INACTIVE")}}})
        follow, _, committed = await self._run_hook(classified, raw)
        follow.assert_awaited_once()
        self.assertTrue(committed)
        self.assertEqual(follow.await_args.args[1]["farmer_reference"]["record_status"], "INACTIVE")
        self.assertEqual(follow.await_args.args[2].keywords["source_partner_id"], "Crop_sown_partner_internal")

    async def test_non_update_or_other_events_are_ignored(self):
        for classified, raw_json in (
            (SimpleNamespace(change_request_id=None, pipeline_action="UPDATE", partner_id="p"),
             {"body": {"message": {"payload": notice("INACTIVE")}}}),
            (SimpleNamespace(change_request_id="cr-1", pipeline_action="ADD", partner_id="p"),
             {"body": {"message": {"payload": notice("INACTIVE")}}}),
            (SimpleNamespace(change_request_id="cr-1", pipeline_action="UPDATE", partner_id="p"),
             {"body": {"message": {"payload": {**notice("INACTIVE"), "event_type": "other"}}}}),
        ):
            follow, _, committed = await self._run_hook(classified, SimpleNamespace(raw_data_json=raw_json))
            follow.assert_not_awaited()
            self.assertFalse(committed)

    async def test_worker_wrapper_is_installed_idempotently(self):
        from openg2p_registry_cropsown_extension import pipeline_change_request

        calls = []

        async def original(ingest_id):
            calls.append(ingest_id)

        worker_mod = _fake_module(
            "openg2p_registry_celery_worker.tasks.change_request_ingest_worker",
            _process_change_request_ingest_async=original,
            _session_maker=lambda: None,
        )
        # Mirror openg2p_registry_celery_worker/tasks/__init__.py:1, which shadows the submodule with the task object.
        tasks_pkg = _fake_module(
            "openg2p_registry_celery_worker.tasks",
            change_request_ingest_worker=SimpleNamespace(name="change_request_ingest_worker"),
        )
        with mock.patch.dict(sys.modules, {
            "openg2p_registry_celery_worker": _fake_module("openg2p_registry_celery_worker"),
            "openg2p_registry_celery_worker.tasks": tasks_pkg,
            "openg2p_registry_celery_worker.tasks.change_request_ingest_worker": worker_mod,
        }), mock.patch.object(pipeline_change_request, "_handle_status_only_profile_update",
                               mock.AsyncMock(return_value=False)) as status_only, \
                mock.patch.object(pipeline_change_request, "_follow_profile_status", mock.AsyncMock()) as follow:
            self.assertTrue(pipeline_change_request._install_profile_status_hook())
            wrapped = worker_mod._process_change_request_ingest_async
            self.assertTrue(pipeline_change_request._install_profile_status_hook())
            self.assertIs(worker_mod._process_change_request_ingest_async, wrapped)
            await worker_mod._process_change_request_ingest_async("ing-42")
        self.assertEqual(calls, ["ing-42"])
        status_only.assert_awaited_once_with("ing-42", worker_mod._session_maker)
        follow.assert_awaited_once_with("ing-42", worker_mod._session_maker)

    async def _run_status_only_worker(self, farmer_row, transformed_row, msg):
        from openg2p_registry_cropsown_extension import pipeline_change_request

        class Classified:
            pass

        class RawPayload:
            pass

        class Enriched:
            pass

        class Section:
            pass

        class Action:
            UPDATE = SimpleNamespace(value="UPDATE")

        class ProcessStatus:
            PROCESSED = SimpleNamespace(value="PROCESSED")

        classified = SimpleNamespace(
            change_request_id=None, pipeline_action="UPDATE", partner_id="Crop_sown_partner_internal",
            section_id="cropsown_farmer_identity_section_01", internal_record_id=farmer_row.internal_record_id,
            ingestion_number_of_attempts=0, ingestion_status="PENDING",
            ingestion_latest_error_code="old", ingestion_date_time=None,
        )
        raw = SimpleNamespace(raw_data_json={"body": {"message": {"payload": msg}}})
        enriched = SimpleNamespace(transformed_data_json={"cs_farmer_identity": [transformed_row]})
        section = SimpleNamespace(section_mnemonic="cs_farmer_identity")
        objects = {Classified: classified, RawPayload: raw, Enriched: enriched, Section: section, Farmer: farmer_row}

        class Session:
            def __init__(self):
                self.committed = False
                self.added = []

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def get(self, model, key):
                return objects.get(model)

            def add(self, obj):
                self.added.append(obj)

            async def commit(self):
                self.committed = True

        session = Session()
        core_models = _fake_module(
            "openg2p_registry_core.models",
            G2PRegisterSection=Section,
            IncomingClassifiedData=Classified,
            IncomingEnrichedTransformedData=Enriched,
            IncomingRawDataPayload=RawPayload,
            PipelineActionEnum=Action,
            ProcessStatusEnum=ProcessStatus,
        )
        original_model = status._farmer_model
        status._farmer_model = lambda: Farmer
        original_calls = []

        async def original(ingest_id):
            original_calls.append(ingest_id)

        worker_mod = _fake_module(
            "openg2p_registry_celery_worker.tasks.change_request_ingest_worker",
            _process_change_request_ingest_async=original,
            _session_maker=lambda: session,
        )
        tasks_pkg = _fake_module(
            "openg2p_registry_celery_worker.tasks",
            change_request_ingest_worker=SimpleNamespace(name="change_request_ingest_worker"),
        )
        status_calls = []

        async def fake_create_status(sess, internal_id, new_status, *, source_partner_id, reason=None):
            status_calls.append((internal_id, new_status, source_partner_id, reason))
            return "cr-status-1"

        async def fake_follow(sess, msg_notice, create_req):
            if farmer_row.record_status != msg_notice["farmer_reference"]["record_status"]:
                await create_req(
                    sess, farmer_row.internal_record_id, msg_notice["farmer_reference"]["record_status"],
                    **({"reason": status.notice_reason(msg_notice)}
                       if status.notice_reason(msg_notice) is not None else {}),
                )
                return True
            return False

        try:
            with mock.patch.dict(sys.modules, {
                "openg2p_registry_core.models": core_models,
                "openg2p_registry_celery_worker": _fake_module("openg2p_registry_celery_worker"),
                "openg2p_registry_celery_worker.tasks": tasks_pkg,
                "openg2p_registry_celery_worker.tasks.change_request_ingest_worker": worker_mod,
            }), mock.patch.object(status, "create_status_request", fake_create_status), \
                    mock.patch.object(status, "follow_notice_status", fake_follow), \
                    mock.patch.object(pipeline_change_request, "_follow_profile_status", mock.AsyncMock()) as follow:
                self.assertTrue(pipeline_change_request._install_profile_status_hook())
                await worker_mod._process_change_request_ingest_async("ing-99")
        finally:
            status._farmer_model = original_model
        return original_calls, status_calls, follow.await_count, classified, session.committed

    async def test_status_only_deactivation_raises_single_status_request_with_reason(self):
        farmer_row = Farmer(
            internal_record_id="f-1", functional_record_id=FARMER, record_status="ACTIVE",
            farmer_id=FARMER, fayda_fan_id="1234567890123456", first_name="Abebe",
            middle_name="Kebede", last_name="Tadesse", gender="Male",
            date_of_birth=date(1985, 3, 15), mobile_number="912345678",
            marital_status="MARRIED", registration_date=date(2019, 4, 12),
        )
        # Same identity fields (no registration_date emitted by the template), only status changed.
        transformed = {
            "functional_record_id": FARMER, "farmer_id": FARMER, "fayda_fan_id": "1234 5678 9012 3456",
            "first_name": "Abebe", "middle_name": "Kebede", "last_name": "Tadesse", "gender": "Male",
            "date_of_birth": "1985-03-15", "mobile_number": "912345678", "marital_status": "MARRIED",
            "registration_date": None,
        }
        orig_calls, status_calls, follow_count, classified, committed = await self._run_status_only_worker(
            farmer_row, transformed, notice("INACTIVE", reason="Deactivated by office")
        )
        self.assertEqual(orig_calls, [])
        self.assertEqual(follow_count, 0)
        self.assertEqual(status_calls, [("f-1", "INACTIVE", "Crop_sown_partner_internal", "Deactivated by office")])
        self.assertEqual(classified.change_request_id, "cr-status-1")
        self.assertEqual(classified.ingestion_status, "PROCESSED")
        self.assertEqual(classified.ingestion_number_of_attempts, 1)
        self.assertIsNone(classified.ingestion_latest_error_code)
        self.assertTrue(committed)

    async def test_identity_change_still_runs_original_worker_and_status_hook(self):
        farmer_row = Farmer(
            internal_record_id="f-1", functional_record_id=FARMER, record_status="ACTIVE",
            farmer_id=FARMER, first_name="Abebe", date_of_birth=date(1985, 3, 15),
        )
        transformed = {"functional_record_id": FARMER, "farmer_id": FARMER, "first_name": "Kebede",
                       "date_of_birth": "1985-03-15"}
        orig_calls, status_calls, follow_count, classified, committed = await self._run_status_only_worker(
            farmer_row, transformed, notice("INACTIVE")
        )
        self.assertEqual(orig_calls, ["ing-99"])
        self.assertEqual(status_calls, [])
        self.assertEqual(follow_count, 1)
        self.assertFalse(committed)
        self.assertIsNone(classified.change_request_id)

    async def test_unchanged_identity_and_status_raises_no_requests_and_marks_processed(self):
        farmer_row = Farmer(
            internal_record_id="f-1", functional_record_id=FARMER, record_status="ACTIVE",
            farmer_id=FARMER, first_name="Abebe",
        )
        transformed = {"functional_record_id": FARMER, "farmer_id": FARMER, "first_name": "Abebe"}
        orig_calls, status_calls, follow_count, classified, committed = await self._run_status_only_worker(
            farmer_row, transformed, notice("ACTIVE")
        )
        self.assertEqual(orig_calls, [])
        self.assertEqual(status_calls, [])
        self.assertEqual(follow_count, 0)
        self.assertIsNone(classified.change_request_id)
        self.assertEqual(classified.ingestion_status, "PROCESSED")
        self.assertTrue(committed)

    async def test_create_status_request_includes_reason_in_payload(self):
        captured = {}

        class FakeDef:
            register_id = "reg-1"

        class FakeSection:
            section_id = "cropsown_farmer_record_header"

        class FakeChangePayload:
            def __init__(self, **kwargs):
                captured["payload_kwargs"] = kwargs
                self.__dict__.update(kwargs)

        class FakeRequestPayload:
            def __init__(self, **kwargs):
                self.__dict__.update(kwargs)

        class FakeCR:
            change_request_id = "cr-new-1"
            _payload = SimpleNamespace()

        class FakeCRService:
            @classmethod
            def get_component(cls):
                return cls()

            async def construct_change_request(self, request, *args, **kwargs):
                return FakeCR()

        class FakeAwe:
            @classmethod
            def get_component(cls):
                return cls()

            async def start_change_request_workflow(self, *args, **kwargs):
                captured["awe_fields"] = args[2]

        def make_result(scalar_one=None, all_rows=None, scalars_all=None):
            return SimpleNamespace(
                scalar_one=lambda: scalar_one,
                all=lambda: all_rows or [],
                scalars=lambda: SimpleNamespace(all=lambda: scalars_all or []),
            )

        results = iter([
            make_result(scalar_one=FakeDef()),
            make_result(all_rows=[(FakeSection(), "tab-1")]),
            make_result(scalars_all=[]),
        ])

        class Session:
            async def execute(self, stmt):
                return next(results)

            def add(self, obj):
                pass

            async def flush(self):
                pass

        class Col:
            def __eq__(self, other):
                return True

            def like(self, other):
                return True

        core_models = _fake_module(
            "openg2p_registry_core.models",
            ApprovalStatusEnum=SimpleNamespace(PENDING=SimpleNamespace(value="PENDING")),
            ChangeRequestSourceEnum=SimpleNamespace(INGESTION_PIPELINE=SimpleNamespace(value="INGESTION_PIPELINE")),
            G2PRegisterChangeRequest=SimpleNamespace(
                change_request_id=Col(), internal_record_id=Col(), section_id=Col(), approval_status=Col()
            ),
            G2PRegisterChangeRequestPayload=SimpleNamespace(change_payload=Col(), change_request_id=Col()),
            G2PRegisterDefinition=SimpleNamespace(register_mnemonic=Col()),
            G2PRegisterSection=SimpleNamespace(register_id=Col(), section_register_id=Col(), section_id=Col()),
            G2PRegisterUITabSection=SimpleNamespace(section_id=Col(), tab_id=Col()),
        )
        core_schemas = _fake_module(
            "openg2p_registry_core.schemas",
            ChangePayload=FakeChangePayload, ChangeRequestRequestPayload=FakeRequestPayload,
        )
        core_services = _fake_module("openg2p_registry_core.services", G2PAweIntegrationService=FakeAwe)
        payload_utils = _fake_module(
            "openg2p_registry_core.services.change_request_payload_utils",
            domain_fields_from_change_payload=lambda item: dict(item.__dict__),
        )
        cr_service_mod = _fake_module(
            "openg2p_registry_core.services.g2p_register_change_request_service",
            G2PRegisterChangeRequestService=FakeCRService,
        )
        with mock.patch.dict(sys.modules, {
            "openg2p_registry_core.models": core_models,
            "openg2p_registry_core.schemas": core_schemas,
            "openg2p_registry_core.services": core_services,
            "openg2p_registry_core.services.change_request_payload_utils": payload_utils,
            "openg2p_registry_core.services.g2p_register_change_request_service": cr_service_mod,
        }), mock.patch("openg2p_registry_cropsown_extension.farmer_reference.status.select",
                       lambda *a, **kw: SimpleNamespace(
                           where=lambda *x: SimpleNamespace(join=lambda *y: None),
                           join=lambda *x: SimpleNamespace(where=lambda *y: None),
                       )):
            cr_id = await status.create_status_request(
                Session(), "f-1", "INACTIVE", source_partner_id="p-1", reason="Duplicate record"
            )
        self.assertEqual(cr_id, "cr-new-1")
        self.assertEqual(captured["payload_kwargs"]["record_status"], "INACTIVE")
        self.assertEqual(captured["payload_kwargs"]["record_status_reason"], "Duplicate record")
        self.assertEqual(captured["awe_fields"][0]["record_status_reason"], "Duplicate record")

    def test_missing_worker_hook_target_logs_error_and_does_not_crash(self):
        from openg2p_registry_cropsown_extension import pipeline_change_request

        for attrs in (
            {"_session_maker": lambda: None},
            {"_process_change_request_ingest_async": lambda ingest_id: None},
        ):
            worker_mod = _fake_module("openg2p_registry_celery_worker.tasks.change_request_ingest_worker", **attrs)
            tasks_pkg = _fake_module(
                "openg2p_registry_celery_worker.tasks",
                change_request_ingest_worker=SimpleNamespace(name="change_request_ingest_worker"),
            )
            with mock.patch.dict(sys.modules, {
                "openg2p_registry_celery_worker": _fake_module("openg2p_registry_celery_worker"),
                "openg2p_registry_celery_worker.tasks": tasks_pkg,
                "openg2p_registry_celery_worker.tasks.change_request_ingest_worker": worker_mod,
            }), self.assertLogs("cropsown-pipeline-change-request", level="ERROR") as logs:
                self.assertFalse(pipeline_change_request._install_profile_status_hook())
            self.assertTrue(any("Profile status hook skipped" in line for line in logs.output))


class FarmerStatusApprovalAndDateTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine = create_async_engine("sqlite+aiosqlite://")
        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    async def asyncTearDown(self):
        await self.engine.dispose()

    async def test_after_approval_crop_sown_records_show_inactive_reason_and_new_intake_is_refused(self):
        from openg2p_registry_cropsown_extension.register_domain import models as domain_models
        from openg2p_registry_cropsown_extension.register_domain.services import G2PRegisterDomainServiceFarmer

        async with self.sessions.begin() as session:
            session.add(Farmer(internal_record_id="f-1", functional_record_id=FARMER, record_status="INACTIVE"))
            session.add(CropSown(internal_record_id="c-1", link_internal_record_id="f-1",
                                 farmer_id=FARMER, record_status="ACTIVE", record_status_reason=None))
            session.add(CropSown(internal_record_id="c-2", link_internal_record_id=None,
                                 farmer_id=FARMER, record_status="ACTIVE", record_status_reason=None))
            session.add(CropSown(internal_record_id="c-3", link_internal_record_id="f-1",
                                 farmer_id=FARMER, record_status="INACTIVE", record_status_reason="Closed"))

        service = G2PRegisterDomainServiceFarmer()
        cr = SimpleNamespace(section_id="cropsown_farmer_record_header", internal_record_id="f-1")
        with mock.patch.object(domain_models, "G2PRegisterFarmer", Farmer), \
                mock.patch.object(domain_models, "G2PRegisterCropSown", CropSown):
            async with self.sessions.begin() as session:
                await service.post_approve(cr, session)
            async with self.sessions() as session:
                c1 = await session.get(CropSown, "c-1")
                c2 = await session.get(CropSown, "c-2")
                c3 = await session.get(CropSown, "c-3")
                self.assertEqual(c1.record_status_reason, status.INACTIVE_REASON)
                self.assertEqual(c2.record_status_reason, status.INACTIVE_REASON)
                self.assertEqual(c3.record_status_reason, "Closed")
                held = await request.farmer_gate(session, FARMER, ask=False)
                self.assertIn("inactive in the Farmer Registry", held)

            # Reactivation clears only the inactive-farmer reason.
            async with self.sessions.begin() as session:
                farmer = await session.get(Farmer, "f-1")
                farmer.record_status = "ACTIVE"
                c2 = await session.get(CropSown, "c-2")
                c2.record_status_reason = "Manual note"
                await service.post_approve(cr, session)
            async with self.sessions() as session:
                self.assertIsNone((await session.get(CropSown, "c-1")).record_status_reason)
                self.assertEqual((await session.get(CropSown, "c-2")).record_status_reason, "Manual note")
                self.assertIsNone(await request.farmer_gate(session, FARMER, ask=False))

    def test_registration_date_stays_unchanged_on_status_or_update_event(self):
        from openg2p_registry_cropsown_extension.register_domain.services import G2PRegisterDomainServiceFarmer

        service = G2PRegisterDomainServiceFarmer()
        status_only = {"internal_record_id": "f-1", "edit_action": "UPDATE", "record_status": "INACTIVE"}
        identity_update = {"internal_record_id": "f-1", "edit_action": "UPDATE", "first_name": "Abebe"}
        blank_reg = {"internal_record_id": "f-1", "edit_action": "UPDATE", "first_name": "Abebe",
                     "registration_date": None}
        empty_reg = {"internal_record_id": "f-1", "edit_action": "UPDATE", "first_name": "Abebe",
                     "registration_date": ""}
        new_farmer = {"edit_action": "ADD", "first_name": "Abebe"}
        asyncio.run(service.validate_domain_attributes(
            [status_only, identity_update, blank_reg, empty_reg, new_farmer]
        ))
        self.assertNotIn("registration_date", status_only)
        self.assertNotIn("registration_date", identity_update)
        self.assertNotIn("registration_date", blank_reg)
        self.assertNotIn("registration_date", empty_reg)
        self.assertEqual(new_farmer["registration_date"], date.today().isoformat())

    async def test_blank_registration_date_is_dropped_and_stored_date_preserved_on_identity_cr(self):
        from openg2p_registry_cropsown_extension import pipeline_change_request

        row = {"first_name": "Abebe", "registration_date": ""}
        pipeline_change_request.drop_blank_registration_date(row)
        self.assertEqual(row, {"first_name": "Abebe"})

        class ModelRow:
            __pydantic_extra__ = {"first_name": "Abebe", "registration_date": None}
            model_fields_set = {"first_name", "registration_date"}

        model_row = ModelRow()
        pipeline_change_request.drop_blank_registration_date(model_row)
        self.assertEqual(model_row.__pydantic_extra__, {"first_name": "Abebe"})
        self.assertEqual(model_row.model_fields_set, {"first_name"})

        async with self.sessions.begin() as session:
            session.add(Farmer(internal_record_id="f-1", functional_record_id=FARMER,
                               record_status="ACTIVE", registration_date=date(2019, 4, 12)))
        payload = SimpleNamespace(
            section_id="cropsown_farmer_identity_section_01",
            internal_record_id="f-1",
            change_payload=[{"first_name": "NewName"}],
        )
        original_model = status._farmer_model
        status._farmer_model = lambda: Farmer
        try:
            async with self.sessions() as session:
                await pipeline_change_request._keep_registration_date(payload, session)
        finally:
            status._farmer_model = original_model
        self.assertEqual(payload.change_payload[0]["registration_date"], "2019-04-12")


if __name__ == "__main__":
    unittest.main()
