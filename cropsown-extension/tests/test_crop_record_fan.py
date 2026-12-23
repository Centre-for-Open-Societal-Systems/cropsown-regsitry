"""A crop record entered with only a Farmer ID takes the FAN of that farmer, so a search by FAN finds it."""
import importlib
import os
from pathlib import Path

import pytest

pytest.importorskip("openg2p_registry_core")
from native_db_fixture import NativeDbFixture  # noqa: E402
from sqlalchemy import text  # noqa: E402

PACKAGE = os.environ.get("REGISTRY_EXTENSION_MODULE", "openg2p_registry_cropsown_extension")
models = importlib.import_module(PACKAGE + ".register_domain.models")
intake = importlib.import_module(PACKAGE + ".register_domain.services.crop_intake_service")
FIX = Path(intake.__file__).resolve().parents[2] / "meta_data" / "data-fixes" / "crop_sown_farmer_fan.sql"

FARMER, FAN = "FR-0000000001", "1234" * 4


class CropRecordFanDatabaseTests(NativeDbFixture):
    async def farmer(self, session, farmer_id=FARMER, fan=FAN):
        await self.add(session, models.G2PRegisterFarmer, functional_record_id=farmer_id, fayda_fan_id=fan,
                       farmer_name="Test Farmer", record_status="ACTIVE")

    async def add(self, session, model, **values):
        for column in model.__table__.columns:
            if column.name not in values and not column.nullable and column.default is None:
                kind = column.type.python_type
                values[column.name] = {str: os.urandom(8).hex(), int: 0, float: 0.0, bool: False}.get(
                    kind, "2026-01-01")
                if column.type.__class__.__name__ == "DateTime":
                    values[column.name] = importlib.import_module("datetime").datetime(2026, 1, 1)
        row = model(**values)
        session.add(row)
        await session.flush()
        return row

    async def test_an_intake_with_only_the_farmer_id_takes_the_fan_and_name_of_the_farmer(self):
        async with self.sessions() as session:
            await self.farmer(session)
            row = models.G2PIntakeFormCropSown(farmer_id=FARMER)
            await intake.CropIntakeService._fill_farmer_name(row, session)
            self.assertEqual((row.fayda_fan_id, row.farmer_name), (FAN, "Test Farmer"))

    async def test_a_name_already_entered_stays_and_the_fan_is_still_filled(self):
        async with self.sessions() as session:
            await self.farmer(session)
            row = models.G2PIntakeFormCropSown(farmer_id=FARMER, farmer_name="As Entered")
            await intake.CropIntakeService._fill_farmer_name(row, session)
            self.assertEqual((row.fayda_fan_id, row.farmer_name), (FAN, "As Entered"))

    async def test_the_seed_lets_a_search_by_fan_find_older_records_and_changes_nothing_on_a_second_run(self):
        async with self.sessions() as session:
            await self.farmer(session)
            old = await self.add(session, models.G2PRegisterCropSown, farmer_id=FARMER, record_status="ACTIVE")
            own = await self.add(session, models.G2PRegisterCropSown, farmer_id=FARMER, fayda_fan_id="5678" * 4,
                                 record_status="ACTIVE")
            stranger = await self.add(session, models.G2PRegisterCropSown, farmer_id="FR-9999999999",
                                      record_status="ACTIVE")
            search = text("SELECT internal_record_id FROM g2p_register_crop_sowns WHERE search_text ILIKE :q")
            self.assertEqual((await session.execute(search, {"q": f"%{FAN}%"})).scalars().all(), [])

            # The test schema is on the search path, so the seed's "public." prefix is dropped.
            statement = text(FIX.read_text(encoding="utf-8").replace('"public".', "").strip().rstrip(";"))
            self.assertEqual((await session.execute(statement)).rowcount, 1)
            self.assertEqual((await session.execute(statement)).rowcount, 0)

            found = (await session.execute(search, {"q": f"%{FAN}%"})).scalars().all()
            self.assertEqual(found, [old.internal_record_id])
            for row in (own, stranger):
                await session.refresh(row)
            self.assertEqual((own.fayda_fan_id, stranger.fayda_fan_id), ("5678" * 4, None))
