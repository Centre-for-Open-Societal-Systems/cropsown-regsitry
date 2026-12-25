"""iFarm activities through the Partner API: the seeded data model, its patterns and its template."""
import json
import re
from datetime import datetime
from pathlib import Path

import pytest
from jinja2 import ChainableUndefined, Environment, Undefined
from jinja2.exceptions import UndefinedError
from seed_rows import rows

ROOT = Path(__file__).resolve().parents[1] / "src/openg2p_registry_cropsown_extension"
MODEL = "ifarm_to_crop_intake"
SCHEMA = "ifarm.datashare.farm-management.v1"
SECTIONS = {
    "planning": ["cs_intake_season", "cs_planning_details", "cs_cluster_details"],
    "cultivation": ["cs_common_intake_season", "cs_cultivation_details", "cs_cultivation_cluster_details"],
    "sowing": ["cs_common_intake_season", "cs_sowing_details", "cs_infestation_details"],
    "harvesting": ["cs_common_intake_season", "cs_harvest_details"],
}


# Every field a section can require, for a row of any section.
FILLED = {"land_id": "P1", "crop_year": "2026", "production_season": "SEASON_MEHER", "season": "SEASON_MEHER",
          "commodity": "teff"}
INDEPENDENT = {**FILLED, "cluster_status": "INDEPENDENT", "area_sown": 1, "sowing_date": "2026-07-08",
               "harvest_date": "2026-11-22", "qty_harvested": 2}
CLUSTERED = {"cluster_status": ["approved"], "cluster_land_id": "C1", "cluster_season": "Meher"}


def render(payload, undefined=ChainableUndefined):
    source = (ROOT / "templates/ifarm_to_crop_intake.j2").read_text(encoding="utf-8")
    return json.loads(Environment(undefined=undefined).from_string(source).render(expanded=payload))


def activity(share_id, farmer=None):
    record = {name: [{**FILLED, "note": 'a "quoted"\nline'}] for name in SECTIONS.get(share_id, [])}
    record["crop_farmer_lookup"] = [farmer or {"farmer_id": "FR-0000000001", "fayda_id": "1234567890123456"}]
    return {"schema": SCHEMA, "share_id": share_id, "record": record}


def seeded(table):
    return [row for row in rows(table) if row.get("data_model_id") == MODEL]


@pytest.mark.parametrize("undefined", [Undefined, ChainableUndefined])
@pytest.mark.parametrize("share_id", SECTIONS)
def test_every_section_reaches_its_form_unchanged(share_id, undefined):
    sent = activity(share_id)
    made = render(sent, undefined)
    assert set(made) == {"crop_farmer_lookup", *SECTIONS[share_id]}
    assert all(made[name] == sent["record"][name] for name in SECTIONS[share_id])
    assert made["crop_farmer_lookup"][0]["lifecycle_stage"] == share_id.upper()


@pytest.mark.parametrize(("farmer", "fan"), [
    ({"fayda_id": "1234 5678 9012 3456"}, "1234567890123456"),
    ({"fayda_fan_id": "1234567890123456", "fayda_fin": "123456789012"}, "1234567890123456"),
    ({"fayda_id": "123456789012"}, None), ({"fayda_id": None}, None)])
def test_the_intake_takes_the_fan_and_never_a_fin(farmer, fan):
    lookup = render(activity("sowing", {"farmer_id": "FR-0000000001", **farmer}))["crop_farmer_lookup"][0]
    assert lookup["fayda_fan_id"] == fan and "fayda_id" not in lookup and "fayda_fin" not in lookup


@pytest.mark.parametrize(("share_id", "section"), [
    ("planning", "cs_cluster_details"), ("cultivation", "cs_cultivation_cluster_details")])
def test_a_cluster_row_with_only_what_ifarm_copies_from_the_activity_is_left_out(share_id, section):
    sent = activity(share_id)
    copied = {"da_name": "ifarm-admin", "season": "Meher", "start_gc": "2026-09-01", "end_gc": "2026-11-30"}
    sent["record"][section] = [{**copied, "cluster_name": None, "land_id": None, "leader": ""}]
    made = render(sent)
    assert section not in made and made[SECTIONS[share_id][1]] == sent["record"][SECTIONS[share_id][1]]
    sent["record"][section] = [{**copied, "cluster_name": "Kalu FPC", "land_id": "PLT-1"}]
    assert render(sent)[section] == [{**copied, "season": "SEASON_MEHER", "cluster_name": "Kalu FPC", "land_id": "PLT-1"}]


@pytest.mark.parametrize(("payload", "message"), [
    (activity("grazing"), "Unknown iFarm share_id: grazing"),
    (activity("sowing", {"fayda_id": "123456789012"}), "no Farmer ID")])
def test_an_activity_the_form_cannot_take_says_why(payload, message):
    with pytest.raises(UndefinedError, match=message):
        render(payload)


@pytest.mark.parametrize("undefined", [Undefined, ChainableUndefined])
@pytest.mark.parametrize(("row", "message"), [
    ({"land_id": "P1", "area_sown": "-1"}, "Area sown"),
    ({"land_id": "P1", "sowing_date": "next week"}, "Sowing date"),
    ({"land_id": "P1", "land_area": 1, "area_sown": 2}, "cannot be more than")])
def test_a_wrong_value_is_refused(row, message, undefined):
    sent = activity("sowing")
    sent["record"]["cs_sowing_details"] = [row]
    with pytest.raises(UndefinedError, match=message):
        render(sent, undefined)


def test_each_activity_type_matches_one_form():
    forms = {row["semantic_pattern_id"]: row for row in seeded("incoming_model_semantic_patterns")}
    for share_id in SECTIONS:
        matched = [row for row in forms.values()
                   if re.fullmatch(row["pattern_for_intake_form"].split("=>")[1], share_id)]
        assert [row["semantic_pattern_id"] for row in matched] == [f"{MODEL}_{share_id}_pattern"]
        assert re.fullmatch(matched[0]["pattern_for_register"].split("=>")[1], SCHEMA)
    assert len({row["intake_form_id"] for row in forms.values()}) == len(forms) == len(SECTIONS)


def test_signature_is_checked_over_the_payload_and_the_template_exists():
    (keys,) = seeded("incoming_model_key_paths")
    assert keys["key_path_for_signature_payload"] == "$.body.message.payload"
    assert keys["key_path_for_signature"] == "$.body.header.signature"
    (template,) = seeded("incoming_templates")
    (document,) = [r for r in rows("g2p_registry_documents") if r["document_id"] == template["template_document_id"]]
    assert (ROOT / "templates" / document["document_store_id"]).is_file()


def test_the_partner_api_can_write_its_reply():
    # Without a reply template the platform stores the message, then answers HTTP 500, so it is sent for ever.
    (model,) = seeded("data_models")
    documents = {row["document_id"]: row["source_filename"] for row in rows("g2p_registry_documents")}
    source = (ROOT / "templates" / documents[model["response_template_document_id"]]).read_text(encoding="utf-8")
    reply = json.loads(Environment().from_string(source).render(expanded={
        "response_header": {"request_id": "", "response_status": "SUCCESS", "response_error_code": "",
                            "response_error_message": "", "response_timestamp": datetime(2026, 1, 1)},
        "response_body": {"response_payload": {"correlation_id": "abc"}}}))
    assert reply["response_header"]["response_status"] == "SUCCESS"
    assert reply["response_body"]["response_payload"]["correlation_id"] == "abc"


def test_values_are_translated_case_insensitively_item_by_item_and_only_once():
    sent = {"schema": SCHEMA, "share_id": "harvesting", "record": {
        "crop_farmer_lookup": [{"farmer_id": "FR-0000000001"}],
        "cs_common_intake_season": [{"crop_year": "2026"}],
        "cs_harvest_details": [{"land_id": "P1", "commodity": " TEF ", "season": "Meher", "fertilizer_type": ["DAP", "Urea"],
                                "cluster_status": "Unknown status", "qty_harvested": 4.5}]}}
    before = json.dumps(sent)
    once = render(sent)
    row = once["cs_harvest_details"][0]
    assert (row["commodity"], row["season"]) == ("teff", "SEASON_MEHER")
    assert row["fertilizer_type"] == ["FERT_DAP", "FERT_UREA"]
    assert row["cluster_status"] == "Unknown status" and row["qty_harvested"] == 4.5
    assert once["cs_common_intake_season"][0]["production_season"] == "SEASON_MEHER"
    assert json.dumps(sent) == before
    again = {**sent, "record": {**once, "crop_farmer_lookup": sent["record"]["crop_farmer_lookup"]}}
    twice = render(again)
    assert twice["cs_harvest_details"] == once["cs_harvest_details"]
    assert twice["cs_common_intake_season"] == once["cs_common_intake_season"]


def test_a_given_production_season_is_kept():
    sent = {"schema": SCHEMA, "share_id": "planning", "record": {
        "crop_farmer_lookup": [{"farmer_id": "FR-0000000001"}],
        "cs_intake_season": [{"crop_year": "2026", "production_season": "SEASON_BELG"}],
        "cs_planning_details": [{"land_id": "P1", "season": "Meher", "commodity": "Tef"}]}}
    assert render(sent)["cs_intake_season"][0]["production_season"] == "SEASON_BELG"


def test_the_template_holds_the_lists_ifarm_datashare_uses():
    source = (ROOT / "templates/ifarm_to_crop_intake.j2").read_text(encoding="utf-8")
    sent = {"schema": SCHEMA, "share_id": "cultivation", "record": {
        "crop_farmer_lookup": [{"farmer_id": "FR-0000000001"}],
        "cs_cultivation_details": [{field: value for field, value in (
            ("commodity", "Tef"), ("primary_commodity", "Maize"), ("secondary_commodity", "Wheat"),
            ("actual_fertilizer_type", "Urea"), ("water_source", "rainfed"), ("ownership_type", "rented"),
            ("land_id", "P1"), ("season", "Meher"))}],
        "cs_cultivation_cluster_details": [
            {"land_id": "P1", "cluster_name": "FPC", "cluster_season": "Belg", "cluster_status": "approved"}]}}
    made = render(sent)
    assert made["cs_cultivation_details"][0] == {
        "commodity": "teff", "primary_commodity": "maize", "secondary_commodity": "wheat",
        "actual_fertilizer_type": "FERT_UREA", "water_source": "rainfall", "ownership_type": "tenant",
        "land_id": "P1", "season": "SEASON_MEHER"}
    assert made["cs_cultivation_cluster_details"][0]["cluster_season"] == "SEASON_BELG"
    assert made["cs_cultivation_cluster_details"][0]["cluster_status"] == "CLUSTERED"
    assert source.count('"tef": "teff"') == 1


# The rows of one section, and the words of the refusal when each listed field is left empty.
REQUIRED = [
    ("planning", "cs_intake_season", FILLED, {"crop_year": "Crop year"}),
    ("sowing", "cs_common_intake_season", FILLED, {"crop_year": "Crop year"}),
    ("planning", "cs_planning_details", FILLED,
     {"land_id": "Land ID", "season": "Season", "commodity": "Crop"}),
    ("planning", "cs_cluster_details", FILLED, {"land_id": "Land ID"}),
    ("cultivation", "cs_cultivation_details", FILLED,
     {"land_id": "Land ID", "season": "Season", "commodity": "Crop"}),
    ("cultivation", "cs_cultivation_cluster_details", FILLED, {"land_id": "Land ID"}),
    ("sowing", "cs_infestation_details", FILLED, {"land_id": "Land ID"}),
    ("sowing", "cs_sowing_details", INDEPENDENT,
     {"land_id": "Land ID", "season": "Season", "commodity": "Crop", "area_sown": "Area sown",
      "sowing_date": "Sowing date"}),
    ("sowing", "cs_sowing_details", CLUSTERED,
     {"cluster_land_id": "Land ID \\(cluster\\)", "cluster_season": "Season \\(cluster\\)"}),
    ("harvesting", "cs_harvest_details", INDEPENDENT,
     {"land_id": "Land ID", "commodity": "Crop", "harvest_date": "Harvest date",
      "qty_harvested": "Quantity harvested"}),
    ("harvesting", "cs_harvest_details", CLUSTERED, {"cluster_land_id": "Land ID \\(cluster\\)"}),
]


@pytest.mark.parametrize("undefined", [Undefined, ChainableUndefined])
@pytest.mark.parametrize(("share_id", "section", "row", "fields"), REQUIRED,
                         ids=[f"{case[1]}-{next(iter(case[3]))}" for case in REQUIRED])
def test_an_empty_required_field_is_refused(share_id, section, row, fields, undefined):
    sent = activity(share_id)
    sent["record"][section] = [row]
    assert render(sent, undefined)[section]
    for field, words in fields.items():
        sent["record"][section] = [{key: value for key, value in row.items() if key != field}]
        with pytest.raises(UndefinedError, match=f"{words}.* is required"):
            render(sent, undefined)


@pytest.mark.parametrize(("share_id", "section", "words"), [
    ("planning", "cs_planning_details", "Planning"), ("cultivation", "cs_cultivation_details", "Cultivation"),
    ("sowing", "cs_sowing_details", "Sowing"), ("harvesting", "cs_harvest_details", "Harvest")])
def test_an_activity_without_its_main_rows_is_refused(share_id, section, words):
    for missing in (None, []):
        sent = activity(share_id)
        sent["record"][section] = missing
        with pytest.raises(UndefinedError, match=f"{words}: add at least one row"):
            render(sent)


def test_an_activity_that_names_no_season_is_refused():
    sent = activity("planning")
    sent["record"]["cs_intake_season"] = [{"crop_year": "2026"}]
    sent["record"]["cs_planning_details"] = [{"land_id": "P1", "commodity": "teff"}]
    sent["record"]["cs_cluster_details"] = []
    with pytest.raises(UndefinedError, match="Production season is required"):
        render(sent)


@pytest.mark.parametrize(("share_id", "section", "words"), [
    ("sowing", "cs_sowing_details", "Sowing"), ("harvesting", "cs_harvest_details", "Harvest")])
def test_a_row_without_a_cluster_status_still_names_its_land(share_id, section, words):
    sent = activity(share_id)
    sent["record"][section] = [{"area_sown": 1}]
    with pytest.raises(UndefinedError, match=f"Land ID is required in {words}"):
        render(sent)


def test_a_planned_cultivation_row_needs_no_season_or_crop():
    sent = activity("cultivation")
    sent["record"]["cs_cultivation_details"] = [{"land_id": "P1", "is_planning_record_created": True}]
    assert render(sent)["cs_cultivation_details"]
