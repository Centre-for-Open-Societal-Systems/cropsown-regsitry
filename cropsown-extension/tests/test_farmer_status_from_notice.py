"""Farmer status policy, hook installation, normalization, and approval-side effects."""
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

from openg2p_registry_cropsown_extension import pipeline_change_request as status

FARMER = "FR-0123456789"
SEEDS = Path(__file__).parents[1] / "src" / "openg2p_registry_cropsown_extension" / "meta_data"


class Base(DeclarativeBase):
    pass


class Farmer(Base):
    __tablename__ = "farmers"
    internal_record_id: Mapped[str] = mapped_column(String, primary_key=True)
    functional_record_id: Mapped[str] = mapped_column(String, nullable=True)
    record_status: Mapped[str] = mapped_column(String)
    fayda_fan_id: Mapped[str] = mapped_column(String, nullable=True)
    gender: Mapped[str] = mapped_column(String, nullable=True)
    mobile_number: Mapped[str] = mapped_column(String, nullable=True)
    registration_date: Mapped[date] = mapped_column(Date, nullable=True)


class CropSown(Base):
    __tablename__ = "crop_sown"
    internal_record_id: Mapped[str] = mapped_column(String, primary_key=True)
    link_internal_record_id: Mapped[str] = mapped_column(String, nullable=True)
    farmer_id: Mapped[str] = mapped_column(String, nullable=True)
    record_status: Mapped[str] = mapped_column(String)
    record_status_reason: Mapped[str] = mapped_column(String, nullable=True)


def _fake_module(name, **attrs):
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    return mod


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


class WorkerProfileHookTests(unittest.IsolatedAsyncioTestCase):
    async def test_worker_wrapper_is_installed_idempotently(self):
        calls = []

        async def original(ingest_id):
            calls.append(ingest_id)

        worker_mod = _fake_module(
            "openg2p_registry_celery_worker.tasks.change_request_ingest_worker",
            _process_change_request_ingest_async=original,
            _session_maker=lambda: None,
        )
        tasks_pkg = _fake_module(
            "openg2p_registry_celery_worker.tasks",
            change_request_ingest_worker=SimpleNamespace(name="change_request_ingest_worker"),
        )
        with mock.patch.dict(sys.modules, {
            "openg2p_registry_celery_worker": _fake_module("openg2p_registry_celery_worker"),
            "openg2p_registry_celery_worker.tasks": tasks_pkg,
            "openg2p_registry_celery_worker.tasks.change_request_ingest_worker": worker_mod,
        }), mock.patch.object(status, "_handle_profile_update",
                               mock.AsyncMock(return_value=False)) as handler:
            self.assertTrue(status._install_profile_status_hook())
            wrapped = worker_mod._process_change_request_ingest_async
            self.assertTrue(status._install_profile_status_hook())
            self.assertIs(worker_mod._process_change_request_ingest_async, wrapped)
            await worker_mod._process_change_request_ingest_async("ing-42")
        self.assertEqual(calls, ["ing-42"])
        handler.assert_awaited_once_with("ing-42", worker_mod._session_maker, None)

    def test_identity_changed_normalises_mobile_number_and_gender(self):
        farmer = Farmer(
            internal_record_id="f-1", functional_record_id=FARMER, record_status="ACTIVE",
            gender="Male", mobile_number="912345678", fayda_fan_id="1234567890123456",
            registration_date=date(2019, 4, 12),
        )
        for mobile in ("+251912345678", "+251 912-345-678", "251912345678", "0912345678", "912345678"):
            self.assertFalse(status._identity_changed({"mobile_number": mobile}, farmer), mobile)
        self.assertTrue(status._identity_changed({"mobile_number": "+251999999999"}, farmer))
        farmer_local = Farmer(internal_record_id="f-2", functional_record_id=FARMER, record_status="ACTIVE",
                              mobile_number="0912345678", gender="Female")
        self.assertFalse(status._identity_changed({"mobile_number": "912345678", "gender": "FEMALE"}, farmer_local))
        self.assertFalse(status._identity_changed({"gender": "MALE"}, farmer))
        self.assertTrue(status._identity_changed({"gender": "FEMALE"}, farmer))
        self.assertFalse(status._identity_changed({"fayda_fan_id": "1234 5678 9012 3456"}, farmer))
        self.assertFalse(status._identity_changed({"registration_date": "2019-04-12"}, farmer))
        self.assertFalse(status._identity_changed({"registration_date": "2020-01-01"}, farmer))
        self.assertTrue(status._identity_changed({"registration_date": "2020-01-01", "gender": "FEMALE"}, farmer))

    def test_missing_worker_hook_target_logs_error_and_does_not_crash(self):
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
                self.assertFalse(status._install_profile_status_hook())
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
        from openg2p_registry_cropsown_extension.register_domain.services import (
            G2PRegisterDomainServiceFarmer,
            crop_intake_service,
        )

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
                self.assertEqual((await session.get(CropSown, "c-1")).record_status_reason, status.INACTIVE_REASON)
                self.assertEqual((await session.get(CropSown, "c-2")).record_status_reason, status.INACTIVE_REASON)
                self.assertEqual((await session.get(CropSown, "c-3")).record_status_reason, "Closed")
                held = await crop_intake_service.farmer_gate(session, FARMER, ask=False)
                self.assertIn("inactive in the Farmer Registry", held)

            async with self.sessions.begin() as session:
                farmer = await session.get(Farmer, "f-1")
                farmer.record_status = "ACTIVE"
                (await session.get(CropSown, "c-2")).record_status_reason = "Manual note"
                await service.post_approve(cr, session)
            async with self.sessions() as session:
                self.assertIsNone((await session.get(CropSown, "c-1")).record_status_reason)
                self.assertEqual((await session.get(CropSown, "c-2")).record_status_reason, "Manual note")
                self.assertIsNone(await crop_intake_service.farmer_gate(session, FARMER, ask=False))

    def test_registration_date_stays_unchanged_on_status_or_update_event(self):
        from openg2p_registry_cropsown_extension.register_domain.services import G2PRegisterDomainServiceFarmer

        service = G2PRegisterDomainServiceFarmer()
        status_only = {"internal_record_id": "f-1", "edit_action": "UPDATE", "record_status": "INACTIVE"}
        identity_update = {"internal_record_id": "f-1", "edit_action": "UPDATE", "first_name": "Abebe"}
        new_farmer = {"edit_action": "ADD", "first_name": "Abebe"}
        asyncio.run(service.validate_domain_attributes([status_only, identity_update, new_farmer]))
        self.assertNotIn("registration_date", status_only)
        self.assertNotIn("registration_date", identity_update)
        self.assertEqual(new_farmer["registration_date"], date.today().isoformat())


if __name__ == "__main__":
    unittest.main()
