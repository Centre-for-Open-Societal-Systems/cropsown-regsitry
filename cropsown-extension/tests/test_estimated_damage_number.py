"""Estimated Crop Damage is stored as the number its Numeric(5, 2) column holds."""

import importlib

import pytest

pytest.importorskip("openg2p_registry_core")
module = importlib.import_module(
    "openg2p_registry_cropsown_extension.register_domain.services.g2p_register_domain_service_infestation"
)
service = object.__new__(module.G2PRegisterDomainServiceInfestation)


@pytest.mark.parametrize(
    ("value", "stored"),
    [("12%", 12.0), (" 50 % ", 50.0), ("10.5", 10.5), (7, 7.0), ("0%", 0.0), ("", None), ("  ", None), (None, None)],
)
def test_damage_is_stored_as_a_number(value, stored):
    row = {"estimated_damage_pct": value}
    service._validate_estimated_damage(row)
    assert row["estimated_damage_pct"] == stored
