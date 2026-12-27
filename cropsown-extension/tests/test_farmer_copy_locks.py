"""Two profile notices and a person's request at the same time, on PostgreSQL.

The lock per farmer and the row locks do nothing on SQLite, so these cases run on the server in
FARMER_TEST_DATABASE_URL only (the native metadata rehearsal). Every session has a connection of its own, as the
worker processes and the staff service have. The Farmer Registry's answer is held back until the other side has got
where the case needs it, so each order is forced and does not depend on timing.
"""
import asyncio
import os
import threading

import httpx
import pytest
from sqlalchemy import text
from test_farmer_copy_follows_registry import (
    IDENTITY,
    LOCATION,
    make_env,
    registry_record,
    signed_answer,
)

URL = os.environ.get("FARMER_TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="Requires disposable PostgreSQL")
OLDER = {"first_name": "Older", "approved_at": "2026-10-01T10:00:00Z"}
NEWER = {"first_name": "Newer", "approved_at": "2026-10-02T10:00:00Z"}


@pytest.fixture()
def env(monkeypatch, tmp_path):
    instance = make_env(monkeypatch, tmp_path, URL)
    yield instance
    instance.cleanup()


class Registry:
    """The Farmer Registry: gives the answers in turn, then the last one again; the first is held back on request."""

    def __init__(self, env, *answers, hold=False):
        self.answers, self.count = answers, 0
        self.asked, self.go = threading.Event(), threading.Event()
        if not hold:
            self.go.set()
        env.state["respond"] = self.respond

    def respond(self, request):
        fields = {"middle_name": "Kebede", "last_name": "Alemu",
                  **self.answers[min(self.count, len(self.answers) - 1)]}
        self.count += 1
        self.asked.set()
        assert self.go.wait(20), "the answer was never released"
        return httpx.Response(200, json=signed_answer(request, [registry_record(**fields)]))


async def until(condition, what):
    for _ in range(400):
        if await condition():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("never happened: " + what)


async def asked(registry):
    async def reached():
        return registry.asked.is_set()
    await until(reached, "the Farmer Registry is asked")


async def blocked(env, locktype):
    """Wait until some session of this database waits for a lock of this type."""
    async def waiting():
        async with env.sessions() as session:
            return bool(await session.scalar(text(
                "SELECT count(*) FROM pg_locks l JOIN pg_stat_activity a USING (pid) "
                "WHERE NOT l.granted AND l.locktype = :kind AND a.datname = current_database()"), {"kind": locktype}))
    await until(waiting, f"a session waits for a {locktype} lock")


def open_requests(snap):
    return [cr for cr in snap.crs if cr.approval_status == "PENDING"]


async def settle(env):
    """Approve what is open and run what is woken, as AWE and the scheduler do, until nothing is left."""
    for _ in range(10):
        await env.drain()
        waiting = open_requests(await env.snapshot())
        assert len(waiting) <= 1, "two open requests of one farmer"
        if not waiting:
            return await env.snapshot()
        await env.approve(waiting[0].change_request_id, "Farmer Registry")
    raise AssertionError("the notices never came to an end")


@pytest.mark.parametrize("answers, first_names", [((OLDER, NEWER), ["Older", "Newer"]), ((NEWER, OLDER), ["Newer"])])
@pytest.mark.parametrize("order", [("ing-1", "ing-2"), ("ing-2", "ing-1")])
def test_two_notices_at_once_make_one_request_at_a_time(env, order, answers, first_names):
    async def run():
        await env.setup()
        for ingest_id in order:
            await env.add_notice(ingest_id)
        registry = Registry(env, *answers, hold=True)
        first = asyncio.create_task(env.run_worker(order[0]))
        await asked(registry)
        second = asyncio.create_task(env.run_worker(order[1]))
        await blocked(env, "advisory")
        assert registry.count == 1  # the second has not asked yet
        registry.go.set()
        assert await asyncio.gather(first, second) == [None, None]
        assert registry.count == 1  # it found the request of the first and waits for it
        snap = await env.snapshot()
        assert len(snap.crs) == 1
        assert {n.ingestion_status for n in snap.notices} == {"NOT_APPLICABLE"}

        snap = await settle(env)
        assert snap.farmer.first_name == "Newer"
        assert len(snap.crs) == len(first_names)
        assert [n.ingestion_status for n in snap.notices] == ["PROCESSED", "PROCESSED"]
    asyncio.run(run())


@pytest.mark.parametrize("section_id, payload", [(IDENTITY, {"first_name": "Manual"}), (LOCATION, {"latitude": 9.0})])
@pytest.mark.parametrize("decision", ["approve", "reject", "cancel"])
@pytest.mark.parametrize("order", [("ing-1", "ing-2"), ("ing-2", "ing-1")])
def test_a_persons_request_between_two_notices_goes_first(env, order, decision, section_id, payload):
    async def run():
        await env.setup()
        for ingest_id in order:
            await env.add_notice(ingest_id)
        registry = Registry(env, NEWER, hold=True)
        first = asyncio.create_task(env.run_worker(order[0]))
        await asked(registry)
        second = asyncio.create_task(env.run_worker(order[1]))
        await blocked(env, "advisory")
        await env.add_person_cr("person", section_id, payload)
        registry.go.set()
        assert await asyncio.gather(first, second) == [None, None]
        snap = await env.snapshot()
        assert [cr.change_request_id for cr in snap.crs] == ["person"]  # nothing beside the person's request
        assert snap.crs[0].approval_status == "PENDING"
        assert {n.ingestion_status for n in snap.notices} == {"NOT_APPLICABLE"}

        await getattr(env, decision)("person")
        snap = await settle(env)
        assert snap.farmer.first_name == "Newer"
        assert len(snap.crs) == 2
        assert [n.ingestion_status for n in snap.notices] == ["PROCESSED", "PROCESSED"]
        assert next(cr for cr in snap.crs if cr.change_request_id == "person").created_by == "alex.carter"
    asyncio.run(run())


def test_a_notice_that_meets_an_approval_being_saved_waits_for_it_and_goes_on(env):
    """The approval is written but not committed when the notice looks for open requests."""
    async def run():
        await env.setup()
        await env.add_notice("ing-1")
        await env.add_person_cr("person", LOCATION, {"latitude": 9.0})
        Registry(env, NEWER)
        async with env.sessions() as session:
            request = await session.get(env.core.G2PRegisterChangeRequest, "person")
            request.approval_status = "APPROVED"
            await session.flush()
            notice = asyncio.create_task(env.run_worker("ing-1"))
            await blocked(env, "transactionid")
            await session.commit()
        assert await notice is None
        snap = await settle(env)
        assert snap.farmer.first_name == "Newer"
        assert [n.ingestion_status for n in snap.notices] == ["PROCESSED"]
    asyncio.run(run())


def test_an_approval_that_meets_a_notice_being_set_aside_takes_it_up_again(env, monkeypatch):
    """The notice is being set aside, not committed yet, when the person's request is approved."""
    async def run():
        await env.setup()
        await env.add_notice("ing-1")
        await env.add_person_cr("person", LOCATION, {"latitude": 9.0})
        Registry(env, NEWER)
        async with env.sessions() as session:  # what set_aside() does, stopped before its commit
            await session.execute(text(
                "SELECT 1 FROM g2p_register_change_requests WHERE change_request_id = 'person' FOR UPDATE"))
            classified = await session.get(env.core.IncomingClassifiedData, "ing-1")
            classified.ingestion_status = "NOT_APPLICABLE"
            classified.ingestion_latest_error_code = "Waiting for another request of farmer FR-0123456789"
            await session.flush()
            approval = asyncio.create_task(env.approve("person"))
            await blocked(env, "transactionid")
            await session.commit()
        await approval
        snap = await env.snapshot()
        assert [n.ingestion_status for n in snap.notices] == ["PENDING"]
        snap = await settle(env)
        assert snap.farmer.first_name == "Newer"
        assert [n.ingestion_status for n in snap.notices] == ["PROCESSED"]
    asyncio.run(run())
