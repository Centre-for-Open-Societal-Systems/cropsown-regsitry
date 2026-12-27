"""A reactivation notice for a Farmer whose identity change is still waiting for approval.

Reuses the real-database test harness from test_farmer_copy_follows_registry.py.
"""
import asyncio

import httpx
import pytest
from test_farmer_copy_follows_registry import (
    FARMER_ID,
    IDENTITY,
    STATUS,
    STORED,
    make_env,
    registry_record,
    signed_answer,
)


@pytest.fixture()
def reactivate(monkeypatch, tmp_path):
    env = make_env(monkeypatch, tmp_path)

    async def _run(farmer_names, waiting_change, notice_names):
        await env.setup(farmer_names, record_status="INACTIVE")
        await env.add_person_cr("waiting", IDENTITY, waiting_change, created_by="officer")
        await env.add_notice("ingest-1", notice_names={"record_status": "ACTIVE", **notice_names})
        env.state["respond"] = lambda req: httpx.Response(200, json=signed_answer(
            req, [registry_record(record_status="ACTIVE", **notice_names)]))
        raised = await env.run_worker("ingest-1")
        snap = await env.snapshot()
        classified = snap.notices[0]
        new = [c for c in snap.crs if c.change_request_id != "waiting"]
        return env, raised, classified, new

    yield lambda *args: asyncio.run(_run(*args))
    env.cleanup()


def test_a_reactivation_that_changes_only_the_status_waits_for_the_open_request(reactivate):
    env, raised, classified, new = reactivate(STORED, {"mobile_number": "912345678"}, STORED)
    assert raised is None
    assert classified.ingestion_status == "NOT_APPLICABLE"
    assert classified.ingestion_number_of_attempts == 0
    assert FARMER_ID in classified.ingestion_latest_error_code
    assert new == []
    asyncio.run(env.approve("waiting"))
    assert asyncio.run(env.run_worker("ingest-1")) is None
    new = [c for c in asyncio.run(env.snapshot()).crs if c.change_request_id != "waiting"]
    assert [c.section_id for c in new] == [STATUS]


def _approve_all_and_drain(env):
    async def _go():
        while True:
            await env.drain()
            pending = [c.change_request_id for c in (await env.snapshot()).crs if c.approval_status == "PENDING"]
            if not pending:
                return
            for cr_id in pending:
                await env.approve(cr_id, actor="approver")
    asyncio.run(_go())


def test_a_reactivation_with_a_name_change_waits_then_applies_identity_and_status(reactivate):
    renamed = {**STORED, "last_name": "Tadesse", "farmer_name": "Abebe Kebede Tadesse"}
    env, raised, classified, new = reactivate(STORED, {"last_name": "Tadesse"}, renamed)
    assert raised is None
    assert classified.ingestion_status == "NOT_APPLICABLE"
    assert classified.ingestion_number_of_attempts == 0
    assert new == []
    asyncio.run(env.approve("waiting"))
    _approve_all_and_drain(env)
    snap = asyncio.run(env.snapshot())
    assert snap.farmer.last_name == "Tadesse"
    assert snap.farmer.record_status == "ACTIVE"
    assert snap.notices[0].ingestion_status == "PROCESSED"


def test_a_reactivation_with_an_outdated_full_name_waits_then_applies(reactivate):
    outdated = {**STORED, "farmer_name": "Abebe Kebede Tadesse"}
    env, raised, classified, new = reactivate(outdated, {"mobile_number": "912345678"}, STORED)
    assert raised is None
    assert classified.ingestion_status == "NOT_APPLICABLE"
    assert classified.ingestion_number_of_attempts == 0
    assert new == []
    asyncio.run(env.approve("waiting"))
    _approve_all_and_drain(env)
    snap = asyncio.run(env.snapshot())
    assert snap.farmer.farmer_name == STORED["farmer_name"]
    assert snap.farmer.record_status == "ACTIVE"
    assert snap.notices[0].ingestion_status == "PROCESSED"
