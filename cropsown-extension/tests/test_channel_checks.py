"""Required fields and formats are settings: the web form's in the section metadata, the other
channels' in their templates. Each channel refuses an empty or wrong value and takes a right one."""
import json
import re
from pathlib import Path

import pytest
from jinja2 import ChainableUndefined, Environment, Undefined
from jinja2.exceptions import UndefinedError

from seed_rows import sections, translations, widgets

TEMPLATES = Path(__file__).resolve().parents[1] / "src/openg2p_registry_cropsown_extension/templates"
USERS = ["crop_file_import_planning_intake.j2", "crop_file_import_cultivation_intake.j2",
         "crop_file_import_sowing_intake.j2", "ifarm_to_crop_intake.j2", "crop_file_import_harvesting_intake.j2",
         "odk_to_crop_intake.j2", "dci_to_openg2p_cropsown.json.j2"]


def block(name):
    text = (TEMPLATES / name).read_text(encoding="utf-8")
    return text[text.index("{#- checks:begin"):text.index("{#- checks:end -#}")]


@pytest.mark.parametrize("name", USERS)
def test_every_template_carries_the_shared_checks_unchanged(name):
    assert block(name) == block("checks_macros.j2")


def render(source, expanded, undefined=Undefined):
    return Environment(undefined=undefined).from_string(source).render(expanded=expanded)


def check(row, required=()):
    source = (TEMPLATES / "checks_macros.j2").read_text(encoding="utf-8")
    return render(source + "{{ check_row(expanded, '', " + json.dumps(list(required)) + ") }}", row)


def refused(call, words):
    with pytest.raises(UndefinedError) as error:
        call()
    assert words in str(error.value)


# field, right values, wrong values, words of the refusal
RULES = [
    ("land_id", ["A" * 50, "RN/10/06 12", "ደህ/10"], ["   ", "A" * 51], "Land ID"),
    ("cluster_land_id", ["ADJ-0098"], [" \t", "A" * 51], "Land ID (cluster)"),
    ("da_name", ["Abebe Kebede", "አበበ ከበደ", "O'Neil-Ann"], ["Abebe2", "---", "a" * 101], "Development agent name"),
    # Combining marks, as the web form takes them: an Ethiopic mark (U+135F) and an accent typed apart (U+0301).
    ("supervisor_name", ["Sara", "\u12a0\u1260\u135f", "Jose\u0301"], ["S@ra", "\u0301", "Sara\u00b2"], "Supervisor name"),
    ("da_mobile_number", ["0911234567", "+251711234567"], ["911234567", "0811234567", "09112345678"],
     "Development agent mobile number"),
    ("supervisor_mobile_number", ["0911234567"], ["phone"], "Supervisor mobile number"),
    ("local_name", ["Red teff 2.0_a-b"], ["ጤፍ", "teff!"], "Local name"),
    ("scientific_name", ["Eragrostis tef"], ["E. tef (Zucc.)"], "Scientific name"),
    ("sowing_date", ["2026-06-01", "2099-01-01", "2024-02-29"], ["2025-02-29", "01/06/2026", "soon"], "Sowing date"),
    ("harvest_date", ["1900-01-01"], ["1899-12-31"], "Harvest date"),
    ("land_area", [0, "2.5"], [-1, "two"], "Total land area"),
    ("planned_area", ["0.01"], [0, -1], "Planned crop area"),
    ("number_of_smallholders", [0, 12], ["-3"], "Number of smallholders"),
    ("post_harvest_loss_pct", [0, 100], [101, -1], "Post-harvest loss (%)"),
    ("cluster_post_harvest_loss_pct", [50], [100.5], "Post-harvest loss, cluster (%)"),
    ("estimated_damage_pct", ["50%", "100 %", "10.5"], ["101%", "101", "150.5", "-1", "much"], "Estimated crop damage"),
    ("latitude", [-90, "9.1"], [90.1, "north"], "Latitude"),
    ("cluster_longitude", [180], [-181], "Cluster longitude"),
    ("start_month", [1, 12], [0, 13, "1.5"], "Start month"),
    ("end_day", [31], [32], "End day"),
]


@pytest.mark.parametrize("field, right, wrong, words", RULES, ids=[r[0] for r in RULES])
def test_each_format_rule(field, right, wrong, words):
    for value in right:
        check({field: value})
    for value in wrong:
        refused(lambda: check({field: value}), words)


def test_an_empty_required_field_is_refused_by_name():
    for value in (None, "", "  "):
        refused(lambda: check({"crop_year": value}, ["crop_year"]), "Crop year is required")
    check({"crop_year": "2026"}, ["crop_year"])


ROW_RULES = [
    ({"start_gc": "2026-01-01", "end_gc": "2026-02-01"}, {"end_gc": "2025-12-31"}, "End date"),
    ({"start_gc": "2026-01-01", "end_gc": "2026-02-01", "establishing_date": "2026-01-15"},
     {"establishing_date": "2026-03-01"}, "Establishing date"),
    ({"season": "SEASON_IRRIGATION", "water_source": "RIVER"}, {"water_source": "rainfall"}, "Rainfed"),
    ({"planned_area": 1, "land_area": 2}, {"planned_area": 3}, "Planned crop area"),
    ({"actual_crop_area": 2, "land_area": 2}, {"actual_crop_area": 2.1}, "Actual crop area"),
    ({"area_sown": 1, "land_area": 2}, {"area_sown": 3}, "Area sown (hectares)"),
    ({"area_harvested": 1, "land_area": 2}, {"area_harvested": 3}, "Area harvested"),
    ({"cluster_area_sown": 1, "cluster_area_hectare": 2}, {"cluster_area_sown": 3}, "Area sown, cluster"),
    ({"collected_land": 1, "cluster_area_timad": 8}, {"collected_land": 3}, "Collected land"),
    ({"cluster_plan": 1, "cluster_area_hectare": 2}, {"cluster_plan": 3}, "Planned area (cluster)"),
    ({"collected_by_combiner": 1, "cluster_plan": 2}, {"collected_by_combiner": 3}, "combine harvester"),
    ({"qty_stored": 1, "qty_sold": 1, "qty_harvested": 2}, {"qty_sold": 2}, "Quantity stored plus"),
    ({"cluster_qty_stored": 1, "cluster_qty_sold": 1, "cluster_qty_harvested": 2}, {"cluster_qty_stored": 2},
     "(cluster)"),
]


@pytest.mark.parametrize("right, change, words", ROW_RULES, ids=[r[2] for r in ROW_RULES])
def test_each_row_rule(right, change, words):
    check(right)
    refused(lambda: check({**right, **change}), words)


def test_rows_of_one_land_add_up_to_no_more_than_the_land():
    source = (TEMPLATES / "checks_macros.j2").read_text(encoding="utf-8") \
        + "{{ check_land_totals(expanded, 'planned_area') }}"
    rows = [{"land_id": "L1", "land_area": 2, "planned_area": 1}, {"land_id": "L1", "planned_area": 1},
            {"land_id": "L2", "land_area": 5, "planned_area": 5}]
    render(source, rows)
    refused(lambda: render(source, rows + [{"land_id": "L1", "planned_area": 0.5}]), "Land ID L1")


# file import ----------------------------------------------------------------------
BASE = {"farmer_id": "FR-0000000001", "crop_year": "2026", "production_season": "SEASON_MEHER", "land_id": "L1",
        "commodity": "CROP_TEFF"}
FILES = {"planning": {}, "cultivation": {}, "sowing": {"area_sown": "1", "sowing_date": "2026-06-01"},
         "harvesting": {"harvest_date": "2026-10-01", "qty_harvested": "1"}}


def file_row(form, undefined, **changes):
    source = (TEMPLATES / f"crop_file_import_{form}_intake.j2").read_text(encoding="utf-8")
    return json.loads(render(source, {**BASE, **FILES[form], **changes}, undefined))


@pytest.mark.parametrize("undefined", [Undefined, ChainableUndefined])
@pytest.mark.parametrize("form", FILES)
def test_file_import(form, undefined):
    assert file_row(form, undefined, da_mobile_number="0911234567", da_name="Abebe")
    for column, value, words in [("crop_year", "", "Crop year"), ("production_season", "", "Production season"),
                                 ("land_id", "", "Land ID"), ("da_mobile_number", "12", "mobile number"),
                                 ("da_name", "Abebe 2", "Development agent name"), ("land_id", "A" * 51, "Land ID")]:
        refused(lambda: file_row(form, undefined, **{column: value}), words)


# ODK ------------------------------------------------------------------------------
ODK = {"farmer_identity": {"farmer_id": "FR-0000000001"},
       "production_season_info": {"crop_year": "2026", "production_season": "SEASON_MEHER"}}
LAND = {"is_land_recorded": "no", "land_info_id": "L1", "land_area": 3}
STAGES = {
    "planning": ("planning", [{"land_info_id": "L1", "land_area": 3, "crop_details": {"crop_name_id": "CROP_TEFF"},
                               "crop_planned_inputs": {"crop_planned_area": 1}}]),
    "cultivation": ("cult_land_prep", [{"land_info_id": "L1", "crop_details": {"crop_name_id": "CROP_TEFF"}}]),
    "sowing": ("sowing_details", [{"cluster_status_ids": "independent", "independant_details": {
        **LAND, "crop_name_id": "CROP_TEFF", "area_sown": 1, "sowing_date_gc": "2026-06-01"}}]),
    "harvest": ("harvesting", [{"cluster_status_ids": "independent", "independant_details": {
        **LAND, "crop_name_id": "CROP_TEFF", "harvest_date": "2026-10-01", "qty_harvested": 2}}]),
}


def odk(stage, undefined=Undefined, **changes):
    group, rows = STAGES[stage]
    rows = json.loads(json.dumps(rows))
    target = rows[0].get("independant_details", rows[0])
    target.update(changes)
    source = (TEMPLATES / "odk_to_crop_intake.j2").read_text(encoding="utf-8")
    return json.loads(render(source, {**ODK, group: rows}, undefined))


@pytest.mark.parametrize("undefined", [Undefined, ChainableUndefined])
@pytest.mark.parametrize("stage", STAGES)
def test_odk(stage, undefined):
    assert odk(stage, undefined)
    refused(lambda: odk(stage, undefined, land_info_id=""), "Land ID is required")
    refused(lambda: odk(stage, undefined, land_info_id="A" * 51), "Land ID")


def test_odk_stage_fields():
    refused(lambda: odk("planning", crop_details={}), "Crop is required")
    refused(lambda: odk("planning", crop_planned_inputs={"crop_planned_area": 4}), "Planned crop area")
    refused(lambda: odk("cultivation", crop_details={}), "Crop is required")
    refused(lambda: odk("sowing", area_sown=None), "Area sown")
    refused(lambda: odk("sowing", crop_name_id=""), "Crop is required")
    refused(lambda: odk("harvest", crop_name_id=""), "Crop is required")
    refused(lambda: odk("harvest", area_harvested="-1"), "Area harvested")


# partner data ---------------------------------------------------------------------
def partner(undefined=Undefined, stage="SOWING", farmer=None, crop=None, **extra):
    data = {"crop_sown_details": {"farmer_info": {"farmer_id": "FR-0000000001"} if farmer is None else farmer,
                                  "production_year": "2026", "lifecycle_stage": stage},
            "farm_details": {"farm_identifier": "L1", "area": 3},
            "crop_production_details": [{"season": "meher", "crop_type": "CROP_TEFF", "area_sown": 1,
                                         "sowing_date": "2026-06-01", **(crop or {})}], **extra}
    source = (TEMPLATES / "dci_to_openg2p_cropsown.json.j2").read_text(encoding="utf-8")
    return json.loads(render(source, data, undefined))


@pytest.mark.parametrize("undefined", [Undefined, ChainableUndefined])
def test_partner(undefined):
    assert partner(undefined)
    refused(lambda: partner(undefined, farmer={}), "Farmer ID or the Fayda Alias Number")
    for none in ([], None):
        refused(lambda: partner(undefined, crop_production_details=none), "Enter at least one crop")
    refused(lambda: partner(undefined, crop={"season": ""}), "Production season is required")
    refused(lambda: partner(undefined, crop={"crop_type": ""}), "Crop is required")
    refused(lambda: partner(undefined, crop={"sowing_date": ""}), "Sowing date is required")
    refused(lambda: partner(undefined, crop={"area_sown": -1}), "Actual crop area")
    assert partner(undefined, crop={"season": "irrigation", "irrigation_water": ["river"]})
    for water in ("rainfed", "RAINFALL"):
        refused(lambda: partner(undefined, crop={"season": "irrigation", "irrigation_water": [water]}), "Rainfed")
    refused(lambda: partner(undefined, infestation_details=[{"estimated_damage_pct": "101%"}]), "crop damage")


# web form -------------------------------------------------------------------------
def web_values(field):
    for schema in sections().values():
        for widget in widgets(schema):
            path = widget.get("column-key") or str(widget.get("widget-data-path") or "").split(".")[-1]
            if path == field and not widget.get("widget-readonly") and widget.get("widget") in ("text", "number"):
                yield widget.get("widget-data-validation") or {}


def web_takes(rule, value):
    """As the staff portal's validateWidget: patterns test text, min and max test numbers."""
    if isinstance(value, str):
        return not rule.get("pattern") or bool(re.search(rule["pattern"], value))
    return rule.get("min", value) <= value <= rule.get("max", value)


@pytest.mark.parametrize("field, right, wrong", [
    ("da_mobile_number", "0911234567", "12345"), ("supervisor_mobile_number", "+251911234567", "0111234567"),
    ("local_name", "Red teff", "teff!"), ("scientific_name", "Eragrostis tef", "ጤፍ"),
    ("land_area", 0, -1), ("planned_area", 0.01, 0), ("qty_harvested", 1, -1), ("post_harvest_loss_pct", 100, 101),
    ("cluster_post_harvest_loss_pct", 0, -1), ("estimated_damage_pct", "50%", "101%"),
    ("number_of_smallholders", 3, -3),
])
def test_web_form(field, right, wrong):
    rules = list(web_values(field))
    assert rules, field
    for rule in rules:
        assert web_takes(rule, right) and not web_takes(rule, wrong), (field, rule)
        if rule.get("pattern"):
            assert translations()[rule["patternMessage"]]


@pytest.mark.parametrize("field, limit", [("latitude", 90), ("longitude", 180)])
def test_web_map_points(field, limit):
    for rule in web_values(field):
        right, wrong = (str(limit), str(limit + 1)) if rule.get("pattern") else (limit, limit + 1)
        assert web_takes(rule, right) and not web_takes(rule, wrong)


def test_the_web_form_marks_the_required_fields():
    required = {w.get("column-key") or str(w.get("widget-data-path")).split(".")[-1]
                for schema in sections().values() for w in widgets(schema)
                if w.get("widget-required") or "require" in str(w.get("widget-data-options"))}
    assert {"farmer_id", "fayda_fan_id", "crop_year", "production_season", "land_id", "cluster_land_id", "season",
            "cluster_season", "commodity", "area_sown", "sowing_date", "harvest_date", "qty_harvested"} <= required


def test_sowing_seasons_are_required_while_shown():
    found = {w["column-key"]: w for w in widgets(sections()["cropsown_sowing_details_section_01"])
             if w.get("column-key") in ("season", "cluster_season")}
    for node in found.values():
        rules = {a["action"]: a["condition"] for a in node["widget-data-options"]["actions"]}
        assert rules["require"] == rules["show"]


def test_a_typed_fan_is_stored_without_spaces_and_a_blank_as_nothing():
    pytest.importorskip("openg2p_registry_core")
    from openg2p_registry_cropsown_extension.register_domain.services.field_rules import normalize_identity

    records = [{"farmer_id": " FR-0000000001 ", "fayda_fan_id": "0012 3456 7890 1234"},
               {"farmer_id": "  ", "fayda_fan_id": "12345"}, {"land_id": "L1"}]
    normalize_identity(records)
    assert records == [{"farmer_id": "FR-0000000001", "fayda_fan_id": "0012345678901234"},
                       {"farmer_id": None, "fayda_fan_id": "12345"}, {"land_id": "L1"}]
