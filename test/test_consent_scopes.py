"""Guard: every consent scope id the repository names is one the partner API can release.

At the pinned platform the partner API clamps a DCI search response to the consent's effective data scopes by
matching them against the TOP-LEVEL keys of the rendered search response (openg2p_registry_partner_api,
G2PDciService._clamp_record_fields): any other scope name matches nothing and releases nothing, without an error.
So a valid scope id is a top-level key of templates/openg2p_cropsown_to_dci.json.j2, the CropSown register's
outgoing DCI template (meta_data/registry-outbound-messages-templates/outgoing_templates.sql).

The scope ids named here are the sanity DCI e2e's consented and denied scopes, helm values
registry.sanity.dataScopes / deniedScopes, which the platform chart passes to the sanity image as
SANITY_DATA_SCOPES / SANITY_DENIED_SCOPES. Crop ships no data-scopes catalogue of its own.
"""

import json
from pathlib import Path

import yaml
from jinja2 import Environment

ROOT = Path(__file__).resolve().parents[1]
EXT = ROOT / "cropsown-extension/src/openg2p_registry_cropsown_extension"
VALUES = ROOT / "helm/openg2p-cropsown-registry/values.yaml"
TEMPLATE = "openg2p_cropsown_to_dci.json.j2"


def releasable_scopes():
    template = (EXT / "templates" / TEMPLATE).read_text(encoding="utf-8")
    return set(json.loads(Environment().from_string(template).render()))


def test_crop_subject_uin_is_only_the_fayda_fan():
    template = Environment().from_string((EXT / "templates" / TEMPLATE).read_text(encoding="utf-8"))
    crop = {"crop_year": 2026, "functional_record_id": "CROP-1", "farmer_id": "FR-1",
            "fayda_fin": "123456789012"}
    details = json.loads(template.render(expanded=crop))["crop_sown_details"]
    assert details["record_identifier"][0]["identifier_value"] == "CROP-1"
    assert details["farmer_info"]["farmer_id"] == "FR-1"
    assert details["farmer_info"]["member_identifier"] == []

    crop["fayda_fan_id"] = "1234567890123456"
    details = json.loads(template.render(expanded={"crop_sown": [crop]}))["crop_sown_details"]
    assert details["farmer_info"]["member_identifier"] == [{
        "@type": "Identifier", "identifier_type": "UIN", "identifier_value": "1234567890123456",
    }]


def crop_lines(**stages):
    template = Environment().from_string((EXT / "templates" / TEMPLATE).read_text(encoding="utf-8"))
    return json.loads(template.render(expanded={"crop_year": 2026, **stages}))["crop_production_details"]


def test_a_crop_is_answered_from_whichever_stage_has_it():
    planned = {"commodity": "TEFF", "planned_area": 2.5, "season": "SEASON_MEHER"}
    harvested = {"commodity": "TEFF", "qty_harvested": 12, "harvest_date": "2026-11-01"}

    [line] = crop_lines(planning=[planned])
    assert (line["crop_type"], line["planned_area"], line["season"]) == ("TEFF", 2.5, "season_meher")
    assert [line["quantity_harvested"] for line in crop_lines(harvest=[harvested, harvested | {"qty_harvested": 7}])
            ] == [12, 7]

    [line, maize] = crop_lines(sowing=[{"commodity": "TEFF", "area_sown": 2}], harvest=[harvested],
                               planning=[planned, {"commodity": "MAIZE"}])
    assert (line["planned_area"], line["area_sown"], line["quantity_harvested"]) == (2.5, 2, 12)
    assert maize["crop_type"] == "MAIZE"


def test_a_number_not_given_is_left_out_and_a_real_zero_is_kept():
    [line] = crop_lines(sowing=[{"commodity": "TEFF", "area_sown": 0}])
    assert line["area_sown"] == 0
    assert not {"planned_area", "expected_yield", "seed_quantity", "irrigation", "actual_yield", "yield_per_ha",
                "area_harvested", "quantity_harvested", "post_harvest_loss_pct"} & set(line)


def named_scopes():
    """(where, scope id) for every consent scope id the repository names."""
    sanity = yaml.safe_load(VALUES.read_text(encoding="utf-8"))["registry"]["sanity"]
    for key in ("dataScopes", "deniedScopes"):
        for scope in str(sanity.get(key) or "").split(","):
            if scope.strip():
                yield f"values.yaml registry.sanity.{key}", scope.strip()


def test_consent_scope_ids_are_releasable():
    assert TEMPLATE in (EXT / "meta_data/registry-outbound-messages-templates/outgoing_templates.sql").read_text()
    releasable = releasable_scopes()
    assert {"crop_sown_details", "farm_details"} <= releasable, releasable
    named = set(named_scopes())
    assert ("values.yaml registry.sanity.dataScopes", "crop_sown_details") in named
    invalid = sorted((where, scope) for where, scope in named if scope not in releasable)
    assert not invalid, invalid
