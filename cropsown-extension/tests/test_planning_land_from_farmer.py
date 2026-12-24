"""G2R-926: at Submit, a registered plot's Planning Land ID is one of the farmer's lands in the Farmer Registry,
and the row takes that land's area and ownership type."""
import asyncio
import importlib
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest

pytest.importorskip("openg2p_registry_core")

PACKAGE = os.environ.get("REGISTRY_EXTENSION_MODULE", "openg2p_registry_cropsown_extension")
pytestmark = pytest.mark.skipif("cropsown" not in PACKAGE, reason="crop planning")
lands = importlib.import_module(PACKAGE + ".register_domain.services.farmer_lands")
intake = importlib.import_module(PACKAGE + ".register_domain.services.crop_intake_service")
from openg2p_registry_core.errors import G2PRegistryException  # noqa: E402

FARMER = "FR-0123456789"
FARMER_LANDS = [
    {"land_id": "Ajt/10/06/02/9/01091", "ownership_type": "owner", "area_in_hectare": 1.25, "soil_fertility": "good"},
    {"land_id": "L-002", "ownership_type": "rented_in", "area_in_hectare": None},
]


def planning(land_id="Ajt/10/06/02/9/01091", registered=True, **values):
    return SimpleNamespace(land_id=land_id, is_plot_not_registered=None if registered is None else not registered,
                           land_area=values.get("land_area"), ownership_type=values.get("ownership_type"),
                           soil_fertility_type=values.get("soil_fertility_type"), planned_area=values.get("planned_area"))


def test_a_registered_plot_takes_the_area_and_ownership_of_its_land():
    row = planning(" ajt/10/06/02/9/01091 ", land_area=9, ownership_type="tenant", soil_fertility_type="SF_LOW")
    assert lands.land_problem_and_fill([row], FARMER_LANDS, FARMER) is None
    assert (row.land_id, row.land_area, row.ownership_type) == ("Ajt/10/06/02/9/01091", 1.25, "owner")
    assert row.soil_fertility_type == "SF_LOW"  # free text in the Farmer Registry: never copied


def test_a_land_without_an_area_keeps_the_area_entered():
    row = planning("L-002", land_area=3)
    assert lands.land_problem_and_fill([row], FARMER_LANDS, FARMER) is None
    assert (row.land_area, row.ownership_type) == (3, "rented_in")


def test_the_planned_area_is_checked_again_against_the_farmer_registrys_area():
    # Typed land area 3, planned 2.5; the Farmer Registry says 1.25 hectares: refused, not submitted on 1.25.
    row = planning(land_area=3, planned_area=2.5)
    assert lands.land_problem_and_fill([row], FARMER_LANDS, FARMER) == (
        "Planned crop area (2.5 hectares) cannot be greater than Total land area (1.25 hectares).")
    assert row.land_area == 1.25


def test_the_planned_areas_of_one_land_together_stay_within_the_farmer_registrys_area():
    rows = [planning(land_area=3, planned_area=1), planning(land_area=3, planned_area=0.5)]
    assert lands.land_problem_and_fill(rows, FARMER_LANDS, FARMER) == (
        "Total planned crop area (1.5 hectares) across all records for Land ID 'Ajt/10/06/02/9/01091' "
        "exceeds Total land area (1.25 hectares).")
    fits = [planning(land_area=3, planned_area=1), planning(land_area=3, planned_area=0.25)]
    assert lands.land_problem_and_fill(fits, FARMER_LANDS, FARMER) is None


@pytest.mark.parametrize("registered", [True, None], ids=["answered yes", "not answered"])
def test_a_land_id_that_is_not_the_farmers_is_refused_and_names_the_farmers_lands(registered):
    message = lands.land_problem_and_fill([planning("L-999", registered)], FARMER_LANDS, FARMER)
    assert "Land ID 'L-999' is not one of farmer FR-0123456789's lands" in message
    assert "Ajt/10/06/02/9/01091, L-002" in message and '"Is plot registered?"' in message


def test_a_farmer_without_land_in_the_farmer_registry_is_refused():
    message = lands.land_problem_and_fill([planning()], [], FARMER)
    assert "has no land registered in the Farmer Registry" in message


def test_a_plot_that_is_not_registered_is_not_checked():
    row = planning("TEMP-1", registered=False, land_area=2)
    assert lands.land_problem_and_fill([row], [], FARMER) is None
    assert (row.land_id, row.land_area) == ("TEMP-1", 2)


def check(rows, search=None, enabled=True):
    search = search or Mock(return_value={"farmer_id": FARMER, "lands": FARMER_LANDS})
    with patch.object(lands, "planning_rows", AsyncMock(return_value=rows)), \
            patch.object(intake, "fetching_enabled", return_value=enabled), \
            patch.object(lands.G2PFarmerRegistryEnricherService, "search", search):
        return asyncio.run(lands.planning_land_problem(None, "s", FARMER)), search


def test_the_farmer_registry_is_asked_only_when_a_row_needs_the_check():
    problem, search = check([planning("TEMP-1", registered=False), planning(None)])
    assert problem is None
    search.assert_not_called()


def test_without_farmer_lookups_configured_the_check_is_skipped():
    problem, search = check([planning("L-999")], enabled=False)
    assert problem is None
    search.assert_not_called()


def test_the_lands_come_from_the_farmer_registrys_answer():
    row = planning("l-002")
    problem, search = check([row])
    assert problem is None and row.land_id == "L-002"
    search.assert_called_once_with(FARMER, None)


def test_an_unreachable_farmer_registry_stops_submit_in_plain_words():
    failing = Mock(side_effect=lands.FarmerReferenceError("FARMER_REFERENCE_LOOKUP_UNAVAILABLE"))
    problem, _ = check([planning()], search=failing)
    assert "could not be reached" in problem and "Try again" in problem


def test_submit_is_refused_when_the_land_id_is_not_the_farmers():
    svc = object.__new__(intake.CropIntakeService)
    svc._crop_root = AsyncMock(return_value=(SimpleNamespace(farmer_id=FARMER, fayda_fan_id=None, farmer_name="A",
                                                             crop_year="2026", production_season="SEASON_MEHER"), []))
    svc.ensure_form_complete = AsyncMock()
    session = SimpleNamespace(execute=AsyncMock(), flush=AsyncMock())
    with patch.object(lands, "planning_land_problem", AsyncMock(return_value="Land ID 'X' is not one of")), \
            patch.object(intake.G2PIntakeFormDataService, "finalize_submission_with_session", AsyncMock()) as platform, \
            pytest.raises(G2PRegistryException) as caught:
        asyncio.run(svc.finalize_submission_with_session("s", session, bearer_token="t"))
    assert caught.value.message.startswith("Land ID 'X'")
    platform.assert_not_called()


# ── At Next: the Crop planning details section save ────────────────────────────────────────────────


def section_check(rows, root=(FARMER, None), search=None, enabled=True):
    search = search or Mock(return_value={"farmer_id": FARMER, "lands": FARMER_LANDS})
    found = SimpleNamespace(first=lambda: root)
    session = SimpleNamespace(execute=AsyncMock(return_value=found))
    with patch.object(intake, "fetching_enabled", return_value=enabled), \
            patch.object(lands.G2PFarmerRegistryEnricherService, "search", search):
        asyncio.run(lands.section_land_check(session, rows, "s"))
    return search


def test_next_fills_the_saved_row_from_the_farmers_land():
    row = {"land_id": "dem-1", "is_plot_not_registered": False}
    section_check([row], search=Mock(return_value={"farmer_id": FARMER, "lands": [
        {"land_id": "DEM-1", "ownership_type": "owner", "area_in_hectare": 1.5}]}))
    assert row == {"land_id": "DEM-1", "is_plot_not_registered": False, "land_area": 1.5, "ownership_type": "owner"}


def test_next_is_refused_when_the_land_id_is_not_the_farmers():
    with pytest.raises(G2PRegistryException) as caught:
        section_check([{"land_id": "L-999"}])
    assert "Land ID 'L-999' is not one of farmer FR-0123456789's lands" in caught.value.message


def test_next_asks_with_the_fan_when_the_lookup_saved_only_the_fan():
    search = section_check([{"land_id": "L-002"}], root=(None, "1234567890123456"))
    search.assert_called_once_with(None, "1234567890123456")


@pytest.mark.parametrize("rows,root,enabled", [
    ([{"land_id": "TEMP", "is_plot_not_registered": True}], (FARMER, None), True),
    ([{"land_id": "L-999"}], (None, None), True),
    ([{"land_id": "L-999"}], (FARMER, None), False),
], ids=["plot not registered", "no farmer saved yet", "lookups not configured"])
def test_next_does_not_ask_the_farmer_registry_when_there_is_nothing_to_check(rows, root, enabled):
    section_check(rows, root=root, enabled=enabled).assert_not_called()


def test_next_saves_when_the_farmer_registry_cannot_answer_and_leaves_it_to_submit():
    failing = Mock(side_effect=lands.FarmerReferenceError("FARMER_REFERENCE_LOOKUP_UNAVAILABLE"))
    section_check([{"land_id": "L-999"}], search=failing)  # no error: Submit checks again


def test_the_planning_section_save_runs_the_land_check():
    planning = importlib.import_module(PACKAGE + ".register_domain.services.g2p_register_domain_service_planning")
    source = open(planning.__file__, encoding="utf-8").read()
    assert "run_previous_section_validation(section_land_check, active_records, session)" in source
