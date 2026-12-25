"""Land data comes from the Farmer Registry or from the earlier record, never typed on the form. So
the server accepts a row without a Land ID, an empty area or location, plain words where Crop has a
list, a land that changed since the plan, and a Harvest of a land only Sowing holds. The limits on
the planned, sown and harvested areas stay."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

pytest.importorskip("openg2p_registry_core")

from openg2p_registry_core.errors import G2PRegistryException  # noqa: E402

from openg2p_registry_cropsown_extension.register_domain.services import (  # noqa: E402
    cropsown_intake_validation_service as checks,
)
from openg2p_registry_cropsown_extension.register_domain.services.g2p_register_domain_service_cluster import (  # noqa: E402
    G2PRegisterDomainServiceCluster,
)
from openg2p_registry_cropsown_extension.register_domain.services.g2p_register_domain_service_crop_sown import (  # noqa: E402
    G2PRegisterDomainServiceCropSown,
)
from openg2p_registry_cropsown_extension.register_domain.services.g2p_register_domain_service_planning import (  # noqa: E402
    G2PRegisterDomainServicePlanning,
)
from test_cross_stage_land_and_crop import CULTIVATION, HARVEST, SOWING, Session, refused, save, stage  # noqa: E402

SEASON = {"season": "SEASON_MEHER", "production_season": "SEASON_MEHER"}
INDEPENDENT = {"cluster_status": ["INDEPENDENT"]}
CLUSTERED = {"cluster_status": ["CLUSTERED"], "cluster_name": "FPC", "cluster_season": "SEASON_MEHER"}
# A stage and its row; the earlier rows below are of another land and dated later.
STAGES = {
    "planning": (G2PRegisterDomainServicePlanning, {"planned_area": 2}),
    "cultivation": (CULTIVATION, {"is_planning_record_created": False, "actual_crop_area": 2,
                                  "actual_cultivation_date": "2026-06-10"}),
    "sowing": (SOWING, {**INDEPENDENT, "is_land_recorded": False, "area_sown": 2, "sowing_date": "2026-06-20"}),
    "harvest": (HARVEST, {**INDEPENDENT, "is_land_recorded": False, "area_harvested": 2,
                          "harvest_date": "2026-06-30"}),
}
OTHER_LAND = {"land_id": "9657", "season": "SEASON_MEHER", "commodity": "faba_bean", "land_area": 1,
              "start_gc": "2026-09-01", "end_gc": "2026-12-01", "actual_cultivation_date": "2026-09-01",
              "planned_date": "2026-09-01", "sowing_date": "2026-09-15", "actual_crop_area": 1}
OTHER_LANDS = {name: [OTHER_LAND] for name in ("plannings", "cultivations", "sowings", "clusters",
                                               "cultivation_clusters")}


def row(extra, **values):
    return {"land_id": "", "commodity": "faba_bean", **SEASON, **extra, **values}


@pytest.mark.parametrize("name", STAGES)
@pytest.mark.parametrize("land_id", ["", None])
@pytest.mark.parametrize("answer", [True, False, None])
def test_a_row_without_a_land_id_passes_every_check(name, land_id, answer):
    service, extra = STAGES[name]
    extra = {key: answer if key.startswith("is_") else value for key, value in extra.items()}
    save(service, [row(extra, land_id=land_id)], Session(**OTHER_LANDS))


@pytest.mark.parametrize("name", STAGES)
def test_two_lands_without_a_land_id_are_not_duplicates_and_not_added_up(name):
    service, extra = STAGES[name]
    save(service, [row(extra, land_area=2), row(extra, land_area=3)], Session())
    assert "Duplicate" in refused(service, [row(extra, land_id="L1", land_area=9) for _ in range(2)], Session())


@pytest.mark.parametrize("service, extra", [
    (SOWING, {"cluster_area_sown": 2, "sowing_date": "2026-06-20"}),
    (HARVEST, {"cluster_area_harvested": 2, "cluster_harvest_date": "2026-06-30"})])
def test_clustered_rows_without_a_land_id_or_total_area_pass(service, extra):
    save(service, [{**CLUSTERED, **SEASON, **extra, "cluster_land_id": None} for _ in range(2)], Session(**OTHER_LANDS))


def test_two_clusters_without_a_land_id_are_not_duplicates():
    cluster = {"cluster_name": "FPC", **SEASON}
    save(G2PRegisterDomainServiceCluster, [dict(cluster), dict(cluster)], Session())
    assert "Duplicate" in refused(G2PRegisterDomainServiceCluster,
                                  [{**cluster, "land_id": "C1"} for _ in range(2)], Session())


# What the Farmer Registry often holds: no region, zone or woreda, a kebele name, words for soil and ownership.
WORDS = {"region": None, "zone": "", "woreda": None, "kebele": "Example kebele", "soil_fertility_type": "Fairly good",
         "ownership_type": "Family land", "latitude": None, "longitude": None}


@pytest.mark.parametrize("name", STAGES)
@pytest.mark.parametrize("land_area", [None, "", 5])
def test_land_values_as_the_farmer_registry_has_them_are_accepted_and_kept(name, land_area):
    service, extra = STAGES[name]
    earlier = [{"land_id": "L1", **SEASON, "commodity": "faba_bean", "land_area": 9, "region": "ET04",
                "kebele": "ET04040101", "soil_fertility_type": "SF_HIGH"}]
    record = row(extra, land_id="L1", land_area=land_area, **WORDS)
    save(service, [record], Session(plannings=earlier, cultivations=earlier, sowings=earlier))
    assert {key: record[key] for key in WORDS} == WORDS


@pytest.mark.parametrize("name", STAGES)
@pytest.mark.parametrize("own", [None, ""])
@pytest.mark.parametrize("before", [None, 0])
@pytest.mark.parametrize("answer", [True, False, None])
def test_a_land_without_a_total_area_soil_or_ownership_sets_no_limit(name, own, before, answer):
    service, extra = STAGES[name]
    extra = {key: answer if key.startswith("is_") else value for key, value in extra.items()}
    earlier = [{"land_id": "L1", **SEASON, "commodity": crop, "land_area": before} for crop in ("faba_bean", "teff")]
    rows = [row(extra, land_id="L1", commodity=crop, land_area=own, soil_fertility_type=None, ownership_type="",
                is_plot_not_registered=False) for crop in ("faba_bean", "teff")]
    save(service, rows, Session(plannings=earlier, cultivations=earlier, sowings=earlier))
    assert [r["land_area"] or None for r in rows] == [None, None]


@pytest.mark.parametrize("name", STAGES)
def test_one_land_id_may_come_with_two_locations(name):
    service, extra = STAGES[name]
    save(service, [row(extra, land_id="L1", land_area=9, region="ET04", kebele="ET04040101"),
                   row(extra, land_id="L1", land_area=9, commodity="teff", region="ET07", kebele="Example kebele")],
         Session())


@pytest.mark.parametrize("field, listed", [("soil_fertility_type", "SOIL_FERTILITY"), ("ownership_type", "LAND_OWNERSHIP_TYPE")])
def test_the_master_data_check_lets_land_words_pass_and_still_refuses_other_codes(field, listed, monkeypatch):
    from openg2p_fastapi_common.context import component_registry
    from openg2p_registry_core.services import g2p_attribute_value_validator as validation

    from openg2p_registry_cropsown_extension.register_domain.services import field_rules
    from openg2p_registry_cropsown_extension.register_domain.services.attribute_messages import (
        install_attribute_messages,
    )

    monkeypatch.setattr(validation, "_config", SimpleNamespace(validate_attribute_values=True))
    monkeypatch.setattr(validation.G2PAttributeValueValidator, "_load",
                        AsyncMock(return_value={listed: {"LISTED"}, "CROP_COMMODITY": {"CROP_TEFF"}}))
    monkeypatch.setattr(field_rules, "_translations", AsyncMock(return_value={}))
    registered = component_registry[:]
    try:
        validator = install_attribute_messages()
        fields = {field: listed, "commodity": "CROP_COMMODITY"}
        asyncio.run(validator.validate_records([{field: "Any word", "commodity": "CROP_TEFF"}], field_map=fields))
        with pytest.raises(G2PRegistryException) as error:
            asyncio.run(validator.validate_records([{field: "Any word", "commodity": "NOPE"}], field_map=fields))
        assert error.value.message == "Crop: choose a crop from the list."
        with pytest.raises(G2PRegistryException) as error:  # it describes the crop, not the land
            asyncio.run(validator.validate_records([{"plot_category": "Any word"}],
                                                   field_map={"plot_category": listed}))
        assert error.value.message == "Plot category: choose a category from the list."
    finally:
        component_registry[:] = registered


SOWN_ONLY = {"sowings": [stage(5, sowing_date="2026-06-01")]}
HARVEST_YES = {**INDEPENDENT, "is_land_recorded": True, "harvest_date": "2026-10-18"}


def test_harvest_accepts_a_land_and_crop_that_only_sowing_holds():
    for land_area in (5, None):
        save(HARVEST, [stage(land_area, **HARVEST_YES, area_harvested=5)], Session(**SOWN_ONLY))
    assert "Area harvested (6 hectares) cannot be more than Total land area (5 hectares) in Sowing" in refused(
        HARVEST, [stage(None, **HARVEST_YES, area_harvested=6)], Session(**SOWN_ONLY))


def test_sowing_is_not_an_earlier_record_of_itself():
    sowing = {**INDEPENDENT, "is_land_recorded": True, "area_sown": 1, "sowing_date": "2026-06-01"}
    assert "No planning or cultivation record found for Land ID '9657'" in refused(
        SOWING, [stage(5, **sowing)], Session(**SOWN_ONLY))


MASTER = (["rec-1"], "fan", "2026", "SEASON_MEHER")


def recorded(record, session, **kwargs):
    with patch.object(checks, "get_master_records_for_submission", new=AsyncMock(return_value=MASTER)):
        asyncio.run(checks.validate_land_recorded({"submission_id": "sub-1", **record}, session, **kwargs))


def test_a_clustered_harvest_finds_the_sowing_by_its_cluster_land_id():
    queries = []

    class Asked:
        async def execute(self, statement, params=None):
            queries.append(str(statement))
            found = (4,) if "g2p_register_sowings" in queries[-1] else None
            return SimpleNamespace(first=lambda: found)

    record = {"is_cluster_land_recorded": True, "cluster_land_id": "C1", "cluster_area_harvested": 4}
    recorded(record, Asked(), harvest=True)
    assert ":land IN (TRIM(land_id), TRIM(cluster_land_id))" in next(q for q in queries if "_sowings" in q)
    with pytest.raises(G2PRegistryException) as error:
        recorded(record, Asked())
    assert "No cluster planning or cultivation cluster record found" in error.value.message


@pytest.mark.parametrize("answer", [True, None])
def test_sowing_accepts_a_crop_only_planning_holds_on_a_land_cultivated_with_another(answer):
    sowing = {**STAGES["sowing"][1], "is_land_recorded": answer}
    save(SOWING, [stage(30, "teff", **sowing)], Session(cultivations=[stage(30)], plannings=[stage(30, "teff")]))


def test_a_land_that_grew_since_the_plan_is_limited_by_its_own_total_area():
    planned, sowing = {"plannings": [stage(2)]}, STAGES["sowing"][1]
    for answer in (True, False):
        row_ = {**sowing, "is_land_recorded": answer}
        save(SOWING, [stage(3, **{**row_, "area_sown": 3})], Session(**planned))
        assert "cannot be more than Total land area (3 hectares)" in refused(
            SOWING, [stage(3, **{**row_, "area_sown": 3.5})], Session(**planned))
    # Two crops of the land together: the largest total area counts.
    both = {**sowing, "is_land_recorded": True, "area_sown": 1.5}
    save(SOWING, [stage(2, **both), stage(3, "teff", **both)], Session(**planned))


def test_a_cluster_total_any_earlier_record_holds_is_accepted():
    class Clusters:
        """The Cultivation cluster of the land has 2 hectares, its Planning cluster 5."""

        async def execute(self, statement, params=None):
            sql, least = str(statement), (params or {}).get("at_least", 0)
            total = 2 if "g2p_register_cultivation_clusters" in sql else 5 if "g2p_register_clusters" in sql else None
            found = (total,) if total and total >= least else None
            return SimpleNamespace(first=lambda: found)

    def check(total, sown):
        recorded({"is_cluster_land_recorded": True, "cluster_land_id": "C1", "cluster_area_hectare": total,
                  "cluster_area_sown": sown}, Clusters())

    check(5, 4)
    for total, sown in ((6, 1), (5, 5.5), (2, 3)):
        with pytest.raises(G2PRegistryException):
            check(total, sown)


@pytest.mark.parametrize("name, method, field", [
    ("planning", "_validate_cumulative_planned_area", "planned_area"),
    ("cultivation", "_validate_cumulative_actual_crop_area", "actual_crop_area")])
@pytest.mark.parametrize("order", [1, -1])
def test_rows_of_one_land_are_added_up_against_its_largest_total_area(name, method, field, order):
    check = getattr(STAGES[name][0](), method)
    rows = [{"land_id": "L1", "land_area": 2, field: 1.5}, {"land_id": "L1", "land_area": 3, field: 1.4}][::order]
    check(rows)
    with pytest.raises(G2PRegistryException):
        check([*rows, {"land_id": "L1", "land_area": None, field: 1}])


def test_approval_adds_the_areas_of_one_land_up_against_its_largest_total_area():
    def approve(planned, areas=(2, 3)):
        rows = [SimpleNamespace(land_id="L1", land_area=area, planned_area=used, actual_crop_area=None, area_sown=None)
                for area, used in zip(areas, (1.5, planned))]
        found = SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))
        asyncio.run(G2PRegisterDomainServiceCropSown()._check_crop_area_within_plot(
            SimpleNamespace(internal_record_id="rec-1"), SimpleNamespace(execute=AsyncMock(return_value=found))))

    approve(1.4)
    approve(9, (None, None))  # no area, no limit
    with pytest.raises(G2PRegistryException):
        approve(1.6)
