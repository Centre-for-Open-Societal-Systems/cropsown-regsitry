import asyncio
import importlib
import os
import sys
from unittest.mock import AsyncMock

import pytest

PACKAGE = os.environ.get("REGISTRY_EXTENSION_MODULE", "openg2p_registry_cropsown_extension")
sys.modules.setdefault("openg2p_registry_extensions", importlib.import_module(PACKAGE))
services = importlib.import_module(PACKAGE + ".register_domain.services")


@pytest.mark.parametrize("name", ["crop_sown", "cluster", "cultivation_cluster"])
def test_coordinate_text_numbers_and_blanks_are_coerced_after_validation(name, monkeypatch):
    validation = importlib.import_module(PACKAGE + ".register_domain.services.domain_validation_utils")
    async def no_season(record, session):
        return None
    monkeypatch.setattr(validation, "resolve_production_season", no_season)
    service_type = getattr(services, "G2PRegisterDomainService" + "".join(part.title() for part in name.split("_")))
    service = service_type()
    if name == "crop_sown":
        service._sync_address_names_on_record = AsyncMock()
    row = {"latitude": "8.98", "longitude": 38.7, "altitude": ""}
    asyncio.run(service.validate_domain_attributes([row]))
    assert row == {"latitude": 8.98, "longitude": 38.7, "altitude": None}
    zero = {"latitude": 0, "longitude": "0", "altitude": 0.0}
    asyncio.run(service.validate_domain_attributes([zero]))
    assert zero == {"latitude": 0.0, "longitude": 0.0, "altitude": 0.0}
    blank = {"latitude": "", "longitude": "  ", "altitude": " "}
    asyncio.run(service.validate_domain_attributes([blank]))
    assert blank == {"latitude": None, "longitude": None, "altitude": None}


@pytest.mark.parametrize("name", ["CropSown", "Cluster", "CultivationCluster"])
def test_the_register_schema_keeps_coordinates_as_numbers(name):
    # An approval builds the register row from this schema, so text here would not fit the number columns.
    schema = getattr(importlib.import_module(PACKAGE + ".register_domain.schemas"), "G2PRegisterSchema" + name)
    required = {key: "x" for key, field in schema.model_fields.items() if field.is_required()}
    row = schema(**required, latitude=8.98, longitude=38.7, altitude=None).model_dump()
    assert (row["latitude"], row["longitude"], row["altitude"]) == (8.98, 38.7, None)
    assert isinstance(row["latitude"], float) and isinstance(row["longitude"], float)
