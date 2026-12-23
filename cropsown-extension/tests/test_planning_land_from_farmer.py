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
                           soil_fertility_type=values.get("soil_fertility_type"))


def test_a_registered_plot_takes_the_area_and_ownership_of_its_land():
    row = planning(" ajt/10/06/02/9/01091 ", land_area=9, ownership_type="tenant", soil_fertility_type="SF_LOW")
    assert lands.land_problem_and_fill([row], FARMER_LANDS, FARMER) is None
    assert (row.land_id, row.land_area, row.ownership_type) == ("Ajt/10/06/02/9/01091", 1.25, "owner")
    assert row.soil_fertility_type == "SF_LOW"  # free text in the Farmer Registry: never copied


def test_a_land_without_an_area_keeps_the_area_entered():
    row = planning("L-002", land_area=3)
    assert lands.land_problem_and_fill([row], FARMER_LANDS, FARMER) is None
    assert (row.land_area, row.ownership_type) == (3, "rented_in")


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
