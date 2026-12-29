"""Coordinates pass domain validation and persist as floats or NULL in native PostgreSQL."""
import importlib
import os
import sys
from datetime import date, datetime
from pathlib import Path
from uuid import uuid4

import pytest

pytest.importorskip("openg2p_registry_core")
from native_db_fixture import NativeDbFixture  # noqa: E402
from sqlalchemy import select  # noqa: E402

PACKAGE = os.environ.get("REGISTRY_EXTENSION_MODULE", "openg2p_registry_cropsown_extension")
sys.modules.setdefault("openg2p_registry_extensions", importlib.import_module(PACKAGE))
models = importlib.import_module(PACKAGE + ".register_domain.models")
schemas = importlib.import_module(PACKAGE + ".register_domain.schemas")
services = PACKAGE + ".register_domain.services."
INPUTS = (("text", "8.98", 8.98), ("number", 38.7, 38.7), ("none", None, None),
          ("empty", "", None), ("spaces", "  ", None))
KINDS = ("G2PRegister", "G2PRegisterHistory", "G2PIntakeForm")
REGISTERS = ("CropSown", "Cluster", "CultivationCluster")
FORMS = ("planning", "cultivation", "sowing", "harvesting")
FORM_IDS = ("5bf0068c-ce19-46f8-874c-7147997f793b", "6be15ab9-0f1b-4c38-995f-395d52a1b17a",
            "4a7c2c98-0ffb-41d8-8fea-f22349823675", "52150a37-153d-496d-9cd9-2a3815d6e13b")


def test_crop_intake_form_ids_are_in_the_packaged_seed():
    sql = Path(models.__file__).resolve().parents[2] / "meta_data/register-metadata/g2p_intake_form_definitions.sql"
    text = sql.read_text(encoding="utf-8")
    assert all(form_id in text for form_id in FORM_IDS)


class CoordinateDatabaseSaveTests(NativeDbFixture):
    def blank_record(self, model, **values):
        data = {}
        for column in model.__table__.columns:
            if column.name in values:
                data[column.name] = values[column.name]
            elif not column.nullable and column.default is None and column.server_default is None:
                kind = column.type.python_type
                data[column.name] = {str: uuid4().hex, int: 0, float: 0.0, bool: False, dict: {}, list: [],
                                     date: date(2026, 1, 1), datetime: datetime(2026, 1, 1)}.get(kind)
                if getattr(column.type, "enums", None):
                    data[column.name] = column.type.enums[0]
        return model(**data)

    async def save_through_service(self, session, register, kind, label, value):
        service_name = "G2PRegisterDomainService" + register
        module_name = {"CropSown": "crop_sown", "Cluster": "cluster",
                       "CultivationCluster": "cultivation_cluster"}[register]
        service_module = importlib.import_module(services + "g2p_register_domain_service_" + module_name)
        service = getattr(service_module, service_name)()
        row = {"latitude": value, "longitude": value, "altitude": value}
        if register != "CropSown":
            row["production_season"] = "SEASON_MEHER"
        if kind == "G2PIntakeForm" and register == "CropSown":
            row["submission_id"] = f"coordinate-{label}"
        section = ("cropsown_cropsown_location_section_03" if register == "CropSown" else None)
        await service.validate_domain_attributes([row], session=session, section_id=section)
        if kind != "G2PIntakeForm":
            # As on approval: the register row is built from the schema, not from the form's values.
            schema = getattr(schemas, "G2PRegisterSchema" + register)
            required = {key: "x" for key, field in schema.model_fields.items() if field.is_required()}
            built = schema(**{**required, **{key: row[key] for key in ("latitude", "longitude", "altitude")}}).model_dump()
            row.update({key: built[key] for key in ("latitude", "longitude", "altitude")})
        model = getattr(models, kind + register)
        saved = self.blank_record(model, **row)
        session.add(saved)
        await session.flush()
        stored = (await session.execute(select(model).where(
            model.internal_record_id == saved.internal_record_id))).scalar_one()
        return stored

    async def test_three_registers_and_all_model_forms_persist_coordinate_inputs(self):
        expected = {"text": 8.98, "number": 38.7, "none": None, "empty": None, "spaces": None}
        async with self.sessions.begin() as session:
            for register in REGISTERS:
                for kind in KINDS:
                    for label, value, _ in INPUTS:
                        stored = await self.save_through_service(session, register, kind, f"{register}-{kind}-{label}", value)
                        for column in ("latitude", "longitude", "altitude"):
                            assert getattr(stored, column) == expected[label]
            for form, form_id in zip(FORMS, FORM_IDS):
                for label, value, _ in INPUTS:
                    stored = await self.save_through_service(session, "CropSown", "G2PIntakeForm", f"{form}-{label}", value)
                    for column in ("latitude", "longitude", "altitude"):
                        assert getattr(stored, column) == expected[label]
