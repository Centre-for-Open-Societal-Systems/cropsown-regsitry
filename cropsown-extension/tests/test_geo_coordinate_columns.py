"""Coordinates are numbers in every table, as in the platform's G2PGeo.

At start-up registry-platform 1.3.2 converts the text latitude, longitude and altitude of every table that has
the G2PGeo columns to double precision. A model that still calls them text then fails on each save.
"""
import importlib
import os
import sys

import pytest
from sqlalchemy import Float

PACKAGE = os.environ.get("REGISTRY_EXTENSION_MODULE", "openg2p_registry_cropsown_extension")
sys.modules.setdefault("openg2p_registry_extensions", importlib.import_module(PACKAGE))
models = importlib.import_module(PACKAGE + ".register_domain.models")
GEO_TABLES = {
    name: model.__table__ for name, model in vars(models).items()
    if {"plus_code", "geo_code_hierarchy_json"} <= set(getattr(getattr(model, "__table__", None), "columns", {}).keys())
}


def test_the_registers_with_an_address_are_checked():
    for register in ("CropSown", "Cluster", "CultivationCluster", "Farmer"):
        assert {f"{kind}{register}" for kind in ("G2PRegister", "G2PRegisterHistory", "G2PIntakeForm")} <= set(GEO_TABLES)


@pytest.mark.parametrize("name", sorted(GEO_TABLES))
def test_coordinates_are_numbers(name):
    for column in ("latitude", "longitude", "altitude"):
        assert isinstance(GEO_TABLES[name].columns[column].type, Float), column


@pytest.mark.parametrize("register", ["CropSown", "Cluster", "CultivationCluster", "Farmer"])
@pytest.mark.parametrize("kind", ["G2PRegister", "G2PRegisterHistory", "G2PIntakeForm"])
def test_schemas_turn_typed_coordinates_into_numbers(kind, register):
    schema = getattr(importlib.import_module(PACKAGE + ".register_domain.schemas"), f"{kind}Schema{register}")
    for name in ("latitude", "longitude", "altitude"):
        for value, expected in (("8.98", 8.98), (38.7, 38.7), (None, None)):
            assert getattr(schema.__pydantic_validator__.validate_assignment(schema.model_construct(), name, value), name) == expected
