"""ODK and file rows keep every check of the land and crop, also when they answer "Is plot registered?"; rows a
person enters or corrects in the portal take the land as the Farmer Registry holds it.

The channel is the one the platform records: a portal intake is saved by a person, an ODK or file intake by the
ingest worker. The ODK and file rows are what their templates make of an answer. Real PostgreSQL, see
test_farmer_registry_land_saved.py."""
import asyncio
import json
import os
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

pytest.importorskip("openg2p_registry_core")
from jinja2 import Environment  # noqa: E402
from sqlalchemy import select, update  # noqa: E402

from test_farmer_registry_land_saved import (  # noqa: E402
    ANSWER, CODES, CROP_SOWN, FAN, FARMER, NAME_ONLY, SEASON, SOURCE, CropFormsCase, form_row,
)

LISTED = "ANNUAL_CROP"  # the only code the stand-in Master Data has on the land's lists
LAND = {**CODES, "soil_fertility_type": LISTED, "ownership_type": LISTED, "land_area": 5, "commodity": "CROP_TEFF"}
NO_AREA = {"land_area": None}
CLUSTERED = {"cluster_status": ["CLUSTERED"], "cluster_name": "FPC", "cluster_season": "SEASON_MEHER",
             "area_sown": None, "sowing_date": None, "commodity": None, "land_id": None, "cluster_area_sown": 2,
             "is_land_recorded": None, "is_cluster_land_recorded": False}
YES, NO = {"yes": True}, {"yes": False}

# Name: (records approved before, the stage, its rows, what ODK and file rows are told).
CASES = {
    "another total area": ([("planning", {})], "cultivation", [{**NO, "land_area": 3}],
                           "is not the Total land area"),
    "another region": ([("planning", {})], "cultivation", [{**NO, "region": "ET07"}], "already recorded with Region"),
    "a crop nobody recorded": ([("cultivation", NO)], "sowing", [{**NO, "commodity": "CROP_MAIZE"}],
                               "is not recorded for Land ID"),
    "soil outside the list": ([], "planning", [{"soil_fertility_type": "Medium"}], "from the list"),
    "ownership outside the list": ([], "sowing", [{**NO, "ownership_type": "Family land"}], "from the list"),
    "no total area": ([], "cultivation", [{**NO, **NO_AREA}], "Enter Total land area first"),
    "clustered without a total area": ([], "sowing", [{**NO, **NO_AREA, **CLUSTERED}],
                                       "Enter Total cultivated area first"),
    "a harvest only sowing holds": ([("sowing", NO)], "harvest", [YES], "No planning or cultivation record found"),
    "a sown crop only planning holds": (
        [("planning", {}), ("cultivation", {**NO, "commodity": "CROP_MAIZE"})], "sowing", [YES],
        "is not recorded for Land ID"),
    "a harvested crop only planning holds": (
        [("planning", {}), ("sowing", {**NO, "commodity": "CROP_MAIZE"})], "harvest", [YES],
        "is not recorded for Land ID"),
    "a land that grew since the plan": ([("planning", {"land_area": 2})], "sowing",
                                        [{**NO, "land_area": 3, "area_sown": 3}], "Total land area"),
    "rows with two total areas": ([], "planning", [
        {"land_area": 2, "planned_area": 1.5}, {"land_area": 3, "planned_area": 1.4, "commodity": "CROP_MAIZE"}],
        "exceeds"),
}


def rendered(template, stage, answers):
    text = (SOURCE / "templates" / template).read_text(encoding="utf-8")
    return json.loads(Environment().from_string(text).render(expanded=answers))[f"cs_{stage}_details"]


def odk(stage, rows):
    """The intake rows the ODK template makes of these answers, "Is plot registered?" among them."""
    def word(value):
        return None if value is None else "yes" if value else "no"

    def details(row):
        answers = {
            "is_plot_registered": word(not row["is_plot_not_registered"]), "land_info_id": row["land_id"],
            "land_area": row["land_area"], "land_category": row["plot_category"], "crop_name_id": row["commodity"],
            "ownership_type": row["ownership_type"], "soil_fertility": row["soil_fertility_type"],
            "region_name_id": row["region"], "zone_name_id": row["zone"], "woreda_name_id": row["woreda"],
            "kebele_id": row["kebele"], "start_month": 6, "start_day": 1, "end_month": 11, "end_day": 30}
        if stage in ANSWER:
            answers[ANSWER[stage]] = word(row[ANSWER[stage]])
        if stage == "planning":
            return {**answers, "crop_planned_inputs": {"crop_planned_area": row["planned_area"]}}
        if stage == "cultivation":
            return {**answers, "crop_actual_inputs": {"actual_crop_area": row["actual_crop_area"]},
                    "crop_details": {"crop_name_id": row["commodity"], "collected_gc": row["actual_cultivation_date"]}}
        if row["cluster_status"] == ["CLUSTERED"]:
            return {"cluster_status_ids": "clustered", "clustered_details": {
                "cluster_land_info_id": row["cluster_land_id"], "cluster_name": row["cluster_name"],
                "cluster_area_sown": row["cluster_area_sown"], "is_cluster_land_recorded": "no"},
                "independant_details": {"is_plot_registered": answers["is_plot_registered"]}}
        used = ({"area_sown": row["area_sown"], "sowing_date_gc": row["sowing_date"]} if stage == "sowing" else
                {"actual_crop_name": row["commodity"], "independent_area_harvested": row["area_harvested"],
                 "independent_harvest_date": row["harvest_date"], "independent_qty_harvested": row["qty_harvested"]})
        return {"cluster_status_ids": "independent", "independant_details": {**answers, **used}}

    table = {"planning": "planning", "cultivation": "cult_land_prep", "sowing": "sowing_details",
             "harvest": "harvesting"}[stage]
    return rendered("odk_to_crop_intake.j2", stage, {
        "farmer_identity": {"farmer_id": FARMER, "fayda_id": FAN}, "production_season_info": SEASON,
        "__system": {"submissionDate": "2026-11-20T08:00:00Z"}, table: [details(row) for row in rows]})


def file(stage, rows):
    """The intake row the file template makes of one line with these columns."""
    form = {"harvest": "harvesting"}.get(stage, stage)
    (row,) = rows
    cells = {key: {True: "yes", False: "no"}.get(value, value) if isinstance(value, bool) else
             ";".join(value) if isinstance(value, list) else str(value)
             for key, value in row.items() if value is not None and (stage, key) != ("harvest", "season")}
    return rendered(f"crop_file_import_{form}_intake.j2", stage,
                    {"farmer_id": FARMER, "fayda_id": FAN, **SEASON, **cells})


@pytest.mark.parametrize("source, accepted", [("STAFF_PORTAL", True), ("PARTNER", False)])
def test_approving_a_correction_adds_up_to_the_largest_area_only_for_a_person(source, accepted):
    from openg2p_registry_core.errors import G2PRegistryException

    from openg2p_registry_cropsown_extension.register_domain.services.g2p_register_domain_service_crop_sown import (
        G2PRegisterDomainServiceCropSown,
    )

    rows = [SimpleNamespace(land_id="L1", land_area=area, planned_area=used, actual_crop_area=None, area_sown=None)
            for area, used in ((2, 1.5), (3, 1.4))]
    found = SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))
    request = SimpleNamespace(internal_record_id="rec-1", change_request_source=source)
    with nullcontext() if accepted else pytest.raises(G2PRegistryException):
        asyncio.run(G2PRegisterDomainServiceCropSown()._check_crop_area_within_plot(
            request, SimpleNamespace(execute=AsyncMock(return_value=found))))


@unittest.skipUnless(os.environ.get("FARMER_TEST_DATABASE_URL"), "Requires disposable PostgreSQL")
class CropChecksByChannelTests(CropFormsCase):
    def row(self, stage, land_id, values):
        """A form row of the land; `yes` is the answer about the earlier record."""
        values = {**LAND, "land_id": land_id, **values}
        yes = values.pop("yes", None)
        if stage in ANSWER and yes is not None:
            values = {ANSWER[stage]: yes, **values}
        row = form_row(stage, **values)
        if row.get("cluster_status") == ["CLUSTERED"]:
            # The form hides the Independent columns, the plot question among them.
            row = {**row, "land_id": None, "cluster_land_id": land_id}
        return row

    async def cases(self):
        """(name, stage, form rows, refusal) of each case, with its earlier records approved."""
        for number, (name, (earlier, stage, rows, refusal)) in enumerate(CASES.items(), 1):
            land_id = f"L{number}"
            for before, values in earlier:
                await self.approved(before, self.row(before, land_id, values))
            yield name, stage, [self.row(stage, land_id, values) for values in rows], refusal

    async def assert_refused(self, refusal, call):
        try:
            await call
        except Exception as error:  # noqa: BLE001 - a refusal is the platform's exception or the schema's
            self.assertIn(refusal, getattr(error, "message", None) or str(error))
        else:
            self.fail(f"saved, not refused with: {refusal}")

    async def test_odk_and_file_rows_keep_every_check(self):
        async for name, stage, rows, refusal in self.cases():
            for channel in (odk, file):
                if channel is file and len(rows) > 1:
                    continue  # a line of a file is an intake of its own
                with self.subTest(case=name, channel=channel.__name__):
                    await self.assert_refused(refusal, self.save(stage, channel(stage, rows), "PARTNER"))

    async def test_a_form_row_takes_the_land_as_it_is(self):
        async for name, stage, rows, _ in self.cases():
            with self.subTest(case=name):
                if rows[0].get("cluster_status") == ["CLUSTERED"]:
                    rows = [{key: value for key, value in row.items()
                             if key != "is_plot_not_registered" and value is not None} for row in rows]
                self.assertEqual(await self.problems(await self.save(stage, rows)), [])

    async def test_a_land_with_an_area_of_zero_goes_through_approval_from_the_form(self):
        await self.approved("planning", self.row("planning", "L1", {"land_area": 0}))

    async def test_an_odk_intake_stays_one_when_a_person_opens_or_validates_it(self):
        rows = [self.row("cultivation", "L1", NO)]
        opened = await self.save("cultivation", odk("cultivation", rows), "PARTNER")
        changed = [self.row("cultivation", "L1", {**NO, "land_area": 3})]
        waiting = await self.save("cultivation", odk("cultivation", changed), "PARTNER")
        self.assertEqual(await self.problems(waiting), [])
        await self.approved("planning", self.row("planning", "L1", {}))
        with self.subTest("saved again in the portal"):
            await self.assert_refused("is not the Total land area",
                                      self.save("cultivation", changed, submission_id=opened))
        with self.subTest("Validate"):
            self.assertIn("is not the Total land area", " ".join(await self.problems(waiting)))

    async def test_a_kebele_name_from_a_form_does_not_refuse_codes_later(self):
        await self.approved("planning", self.row("planning", "L1", NAME_ONLY))
        for channel in (odk, file):
            with self.subTest(channel=channel.__name__):
                rows = channel("cultivation", [self.row("cultivation", "L1", NO)])
                self.assertEqual(rows[0]["kebele"], CODES["kebele"])
                await self.save("cultivation", rows, "PARTNER")

    async def correct(self, live, values, source):
        """A change request on a live Cultivation row: made by a person in the portal, or by the ingest worker."""
        from openg2p_registry_core.models import G2PRegisterChangeRequest, G2PRegisterUITabSection
        from openg2p_registry_core.schemas import ChangePayload, ChangeRequestRequestPayload
        from openg2p_registry_core.services import G2PAweIntegrationService, G2PChangeRequestWorkerService
        from openg2p_registry_core.services.g2p_register_change_request_service import G2PRegisterChangeRequestService

        section = self.sections["cultivation"][1]["cs_cultivation_details"]
        async with self.sessions.begin() as session:
            # One request at a time waits on a record: the one before is decided.
            await session.execute(update(G2PRegisterChangeRequest).values(approval_status="REJECTED"))
            tab_id = (await session.execute(select(G2PRegisterUITabSection.tab_id).where(
                G2PRegisterUITabSection.section_id == section.section_id))).scalars().first()
        request = ChangeRequestRequestPayload(
            register_id=CROP_SOWN, tab_id=tab_id, section_id=section.section_id,
            section_register_id=section.section_register_id, internal_record_id=live.link_internal_record_id,
            change_payload=[ChangePayload(**{
                **values, "edit_action": "UPDATE", "internal_record_id": live.internal_record_id,
                "link_internal_record_id": live.link_internal_record_id})])
        with patch.object(G2PAweIntegrationService.get_component(), "start_change_request_workflow", AsyncMock()):
            if source is None:
                return await G2PRegisterChangeRequestService.get_component().create_change_request(
                    request, source_partner_id="staff", created_by="staff")
            async with self.sessions.begin() as session:
                worker = G2PChangeRequestWorkerService.get_component() or G2PChangeRequestWorkerService()
                return await worker.create_change_request(
                    request, session, source_partner_id="partner", created_by="system", change_request_source=source)

    async def corrections(self, source):
        """Each land's Cultivation row, sent by a file, with the land the correction gives it."""
        for land_id, land, refusal in (("L1", {"soil_fertility_type": "Medium"}, "from the list"),
                                       ("L2", NO_AREA, "Enter Total land area first")):
            await self.approved("cultivation", self.row("cultivation", land_id, NO))
            async with self.sessions() as session:
                (live,) = await self.rows(session, "G2PRegister", "cultivation", land_id=land_id)
            values = {**self.row("cultivation", land_id, {**NO, **land}), "actual_crop_area": 1.5}
            yield land, refusal, self.correct(live, values, source)

    async def test_a_correction_by_a_person_in_the_portal_follows_the_rules_of_the_form(self):
        async for land, _, request in self.corrections(None):
            with self.subTest(land=land):
                self.assertEqual((await request).change_request_source, "STAFF_PORTAL")

    async def test_a_correction_sent_by_a_partner_keeps_every_check(self):
        async for land, refusal, request in self.corrections("PARTNER"):
            with self.subTest(land=land):
                await self.assert_refused(refusal, request)
