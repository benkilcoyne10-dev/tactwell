"""The Garmin job: 10 minutes by day and hourly overnight (Central), 2-minute re-checks for 20 minutes after a new
activity, one signed-in client kept between rounds, an exponential backoff on 429s and rejected sign-ins that
survives a restart, and one notice when a strength session lands. All against a fake Garmin client."""
from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from basil.clock import Clock
from basil.cos.doingnow import build
from basil.cos.lifts import LiftLog
from basil.db import Database
from basil.integrations.garmin_strength import GarminStrength
from basil.integrations.garmin_sync import BACKOFF_KEY, LAST_KEY, GarminSync, safe_error
from basil.integrations.health import HealthStore, garmin_error_kind, register_health_tools
from basil.skills.registry import ToolContext, ToolRegistry
from tests.test_garmin_strength import AID, START, activity, payload

CHICAGO = ZoneInfo("America/Chicago")


def at(hour: int, minute: int = 0, day: int = 28) -> float:
    return datetime(2026, 11, day, hour, minute, tzinfo=CHICAGO).timestamp()


class GarminConnectTooManyRequestsError(Exception):
    """Named like garminconnect's, which is how the job tells a 429 apart."""


class GarminConnectAuthenticationError(Exception):
    pass


class FakeGarmin:
    def __init__(self, acts: list[dict[str, Any]] | None = None, sets: Any = None) -> None:
        self.acts = [activity()] if acts is None else acts
        self.sets = payload() if sets is None else sets
        self.calls: list[tuple[str, Any]] = []
        self.fail: Exception | None = None

    def _call(self, name: str, arg: Any) -> None:
        self.calls.append((name, arg))
        if self.fail is not None:
            raise self.fail

    def get_stats(self, day: str) -> dict[str, Any]:
        self._call("stats", day)
        return {"totalSteps": 8000, "restingHeartRate": 52}

    def get_sleep_data(self, day: str) -> dict[str, Any]:
        self._call("sleep", day)
        return {"dailySleepDTO": {"sleepTimeSeconds": 7 * 3600}}

    def get_hrv_data(self, day: str) -> dict[str, Any]:
        self._call("hrv", day)
        return {"hrvSummary": {"lastNightAvg": 44}}

    def get_activities_by_date(self, start: str, end: str) -> list[dict[str, Any]]:
        self._call("activities", (start, end))
        return self.acts

    def get_activity_exercise_sets(self, activity_id: int) -> Any:
        self._call("sets", activity_id)
        return self.sets

    def names(self) -> list[str]:
        return [c[0] for c in self.calls]


class Notes:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def notify(self, kind: str, text: str, **kw: Any) -> dict[str, Any]:
        self.sent.append({"kind": kind, "text": text, **kw})
        return {}


class Bus:
    def __init__(self) -> None:
        self.events: list[tuple[str, Any]] = []

    async def publish(self, topic: str, data: Any) -> None:
        self.events.append((topic, data))


class Rig:
    def __init__(self, db: Database, now: float, client: Any = None, login_fails: Exception | None = None) -> None:
        self.now = now
        self.client = client or FakeGarmin()
        self.logins = 0
        self.notes, self.bus = Notes(), Bus()
        clock = Clock("America/Chicago")
        clock.freeze(datetime.fromtimestamp(now, CHICAGO))
        self.clock = clock
        self.lifts = LiftLog(db, clock)
        self.strength = GarminStrength(db, self.lifts)
        self.login_fails = login_fails
        self.signed_in = True
        db.set_setting("garmin.backfilled", json.dumps({"window": 42}))  # as on this PC: the six weeks are in

        def login() -> Any:
            self.logins += 1
            if self.login_fails is not None:
                raise self.login_fails
            return self.client

        self.job = GarminSync(db=db, health=HealthStore(db), strength=self.strength, clock=clock,
                              login=lambda: login if self.signed_in else None, notifier=self.notes, bus=self.bus,
                              time_fn=lambda: self.now)

    async def round(self, after: float = 0.0, **kw: Any) -> dict[str, Any]:
        self.now += after
        self.clock.freeze(datetime.fromtimestamp(self.now, CHICAGO))
        return await self.job.run_round(**kw)


# ---------------------------------------------------------------------- cadence
def test_ten_minutes_by_day_hourly_by_night_and_six_sharp(db: Database) -> None:
    job = Rig(db, at(10)).job
    assert job.next_delay(at(10)) == 600 and job.next_delay(at(6)) == 600 and job.next_delay(at(22, 59)) == 600
    assert job.next_delay(at(23)) == 3600 and job.next_delay(at(2)) == 3600
    assert job.next_delay(at(5, 30)) == 1800  # the night wait ends at 6, when the day cadence starts
    assert job.next_delay(at(5, 59, 30)) == 60  # never faster than a minute


async def test_a_new_activity_is_rechecked_every_two_minutes_for_twenty(db: Database) -> None:
    rig = Rig(db, START + 3600)
    first = await rig.round()
    assert first["ok"] and first["mode"] == "full" and first["strength"][0]["real"] == 15
    assert rig.job.next_delay() == 120
    assert rig.notes.sent == []  # one pull isn't enough: Garmin may still be posting sets
    second = await rig.round(120)
    assert second["mode"] == "fast" and rig.client.names()[-2:] == ["activities", "sets"]
    assert rig.notes.sent == [{"kind": "workout", "speak": False, "ref": {"activity_id": AID},
                               "text": "Strength session (1:44 PM, 21 min) synced: 15 sets, 8 unlabeled. Say the "
                                       "order and I'll label them."}]
    assert [t for t, _ in rig.bus.events].count("garmin.workout") == 1
    sets_pulls = rig.client.names().count("sets")
    await rig.round(120)
    assert rig.client.names().count("sets") == sets_pulls  # two pulls agreed: no more set pulls in the window
    assert len(rig.notes.sent) == 1 and rig.job.next_delay() == 120  # still inside the 20 minutes
    rig.now = START + 3600 + 1201
    assert rig.job.next_delay() == 600  # the window's over: back to every 10 minutes
    assert db.one("SELECT COUNT(*) AS n FROM lift_sets")["n"] == 15


async def test_rounds_reuse_one_client_and_stay_light(db: Database) -> None:
    rig = Rig(db, at(15))
    rig.client.acts = []
    await rig.round()
    full = rig.client.names()
    assert full.count("stats") == 3 and full.count("sleep") == 3 and full.count("hrv") == 3
    first_window = rig.client.calls[-1][1]
    assert first_window == ("2026-10-18", "2026-11-28")  # once: six weeks of the activity list for old sessions
    rig.client.calls.clear()
    await rig.round(600)
    assert rig.client.names() == ["stats", "activities"]  # the 10-minute round: today's card and the list
    assert rig.client.calls == [("stats", "2026-11-28"), ("activities", ("2026-11-27", "2026-11-28"))]
    rig.client.calls.clear()
    await rig.round(3000)
    assert rig.client.names().count("sleep") == 3  # an hour on: the full pull again
    assert rig.logins == 1  # signed in once; the saved tokens did the rest
    assert json.loads(db.get_setting(LAST_KEY))["ok"] is True


async def test_older_sessions_get_their_sets_a_few_per_round_quietly(db: Database) -> None:
    acts = [activity(activityId=AID + n, startTimeLocal=f"2026-11-{20 - n:02d} 07:00:00",
                     startTimeGMT=f"2026-11-{20 - n:02d} 13:00:00") for n in range(6)]
    rig = Rig(db, at(15), FakeGarmin(acts))
    await rig.round()
    assert rig.client.names().count("sets") == 4  # the newest four first
    await rig.round(600)
    assert rig.client.names().count("sets") == 6
    assert db.one("SELECT COUNT(DISTINCT garmin_activity_id) AS n FROM lift_sets")["n"] == 6
    assert rig.notes.sent == []  # a week-old workout isn't news
    await rig.round(600)
    assert rig.client.names().count("sets") == 6


async def test_details_that_post_late_are_picked_up(db: Database) -> None:
    rig = Rig(db, START + 600, FakeGarmin([activity(activeSets=0, totalReps=0, summarizedExerciseSets=[])],
                                          {"activityId": AID, "exerciseSets": []}))
    await rig.round()
    await rig.round(120)
    assert rig.notes.sent == [] and db.one("SELECT COUNT(*) AS n FROM lift_sets")["n"] == 0
    rig.client.acts, rig.client.sets = [activity()], payload()  # Garmin finished processing
    await rig.round(120)
    await rig.round(120)
    assert len(rig.notes.sent) == 1 and db.one("SELECT COUNT(*) AS n FROM lift_sets")["n"] == 15


# ---------------------------------------------------------------------- failures and backoff
async def test_a_429_backs_off_exponentially_and_survives_a_restart(db: Database) -> None:
    rig = Rig(db, at(15))
    rig.client.fail = GarminConnectTooManyRequestsError("Too Many Requests")
    out = await rig.round()
    assert out["ok"] is False and out["kind"] == "rate" and out["retry_at"] == rig.now + 1800
    last = json.loads(db.get_setting(LAST_KEY))
    assert last["ok"] is False and last["kind"] == "rate" and last["retry_at"] == rig.now + 1800
    calls = len(rig.client.calls)
    skipped = await rig.round(600)
    assert skipped["error"] == "backing off" and len(rig.client.calls) == calls  # nothing sent to Garmin
    assert "next try is at 3:30 PM" in skipped["say"]
    assert rig.job.next_delay() == 1200
    again = await rig.round(1200)
    assert again["retry_at"] == rig.now + 3600  # doubled
    restarted = GarminSync(db=db, health=HealthStore(db), strength=rig.strength, clock=rig.clock,
                           login=lambda: None, time_fn=lambda: rig.now)
    assert restarted.next_delay() == 3600  # a restart doesn't knock on Garmin's door early
    rig.client.fail = None
    ok = await rig.round(3600)
    assert ok["ok"] is True and db.get_setting(BACKOFF_KEY) == "" and rig.job.next_delay() == 120
    await rig.round(120)
    assert [n["kind"] for n in rig.notes.sent] == ["workout"]  # nothing about the rate limit itself: Systems shows it


async def test_a_rejected_sign_in_waits_long_and_says_so_once(db: Database) -> None:
    rig = Rig(db, at(15), login_fails=GarminConnectAuthenticationError("401 Unauthorized"))
    out = await rig.round()
    assert out["kind"] == "auth" and out["retry_at"] == rig.now + 3600
    assert [n["kind"] for n in rig.notes.sent] == ["health"] and "Settings, Garmin" in rig.notes.sent[0]["text"]
    assert rig.notes.sent[0]["speak"] is False
    again = await rig.round(3600)
    assert again["retry_at"] == rig.now + 7200 and len(rig.notes.sent) == 1  # one notice per outage
    rig.login_fails = None  # The user ran `python -m basil garmin-login`
    assert (await rig.round(7200))["ok"] is True and rig.logins == 3


async def test_plain_failures_keep_the_cadence_then_slow_down(db: Database) -> None:
    rig = Rig(db, at(15))
    rig.client.fail = ConnectionError("connection reset")
    for _ in range(2):
        out = await rig.round(600)
        assert out["kind"] == "other" and out["retry_at"] is None
    third = await rig.round(600)
    assert third["retry_at"] == rig.now + 600 and rig.job._client is None  # rebuilt from the tokens next time
    assert json.loads(db.get_setting(LAST_KEY))["error"] == "ConnectionError: connection reset"


async def test_not_signed_in_is_recorded_the_way_systems_reads_it(db: Database) -> None:
    rig = Rig(db, at(15))
    rig.signed_in = False
    assert (await rig.round())["error"] == "not signed in"
    assert json.loads(db.get_setting(LAST_KEY))["error"] == "not signed in" and rig.logins == 0


def test_errors_are_classified_and_scrubbed() -> None:
    class HTTPError(Exception):
        def __init__(self, status: int) -> None:
            super().__init__(f"HTTP {status}")
            self.response = type("R", (), {"status_code": status})()

    assert garmin_error_kind(HTTPError(429)) == "rate" and garmin_error_kind(HTTPError(401)) == "auth"
    assert garmin_error_kind(Exception("GarthHTTPError: 429")) == "rate"
    assert garmin_error_kind(RuntimeError("Garmin is down")) == "" and garmin_error_kind(HTTPError(500)) == ""
    leaky = Exception("401 for url https://connectapi.garmin.com/x Bearer eyJhbGciOi.payloadpart.sig "
                      "access_token=abcd1234secret refresh_token: 'zz99' password=hunter2 " + "Q" * 48)
    text = safe_error(leaky)
    for secret in ("eyJhbGciOi", "abcd1234secret", "zz99", "hunter2", "Q" * 48):
        assert secret not in text
    assert text.startswith("Exception: 401 for url https://connectapi.garmin.com/x")


def test_sync_garmin_raises_limits_and_can_stay_light(db: Database) -> None:
    store = HealthStore(db)
    client = FakeGarmin()
    acts: list[dict[str, Any]] = []
    out = store.sync_garmin(client, 1, date(2026, 11, 28), activity_days=2, collect=acts, stats_only=True)
    assert out == {"days": 1, "workouts": 1} and client.names() == ["stats", "activities"] and acts[0]["activityId"]
    client.fail = GarminConnectTooManyRequestsError("slow down")
    try:
        store.sync_garmin(client, 1, date(2026, 11, 28))
        raise AssertionError("a 429 must reach the job")
    except GarminConnectTooManyRequestsError:
        pass
    client.fail = RuntimeError("one odd day")
    assert store.sync_garmin(client, 1, date(2026, 11, 28)) == {"days": 0, "workouts": 0}


async def test_the_sync_garmin_tool_is_one_of_the_jobs_rounds(db: Database) -> None:
    rig = Rig(db, START + 3600)
    registry = ToolRegistry()
    register_health_tools(registry, HealthStore(db), garmin_sync=lambda: rig.job)
    out = (await registry.execute("sync_garmin", {"days": 2}, ToolContext())).data
    assert out["days"] == 2 and out["workouts"] == 1 and out["strength"][0]["unlabeled"] == 8
    rig.client.fail = GarminConnectTooManyRequestsError("Too Many Requests")
    limited = (await registry.execute("sync_garmin", {}, ToolContext())).data
    assert limited["synced"] is False and "rate-limiting" in limited["reason"]
    rig.signed_in, rig.job._client = False, None
    rig.client.fail, rig.job._backoff = None, {}
    assert "garmin-login" in (await registry.execute("sync_garmin", {}, ToolContext())).data["reason"]


async def test_the_app_runs_the_job_and_doing_now_shows_it(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        assert {"garmin_workout", "label_workout_sets", "sync_garmin"} <= set(basil.registry.names())
        assert basil.garmin_sync.strength is basil.garmin_strength and basil.garmin_strength.lifts is basil.lifts
        status = basil.garmin_sync.status()
        assert status["line"] == "Garmin sync every 10 min, hourly overnight" and status["live"] is False
    finally:
        await basil.stop()
    rows = build(now=0, garmin={"line": "Garmin: checking every 2 min while a new activity's details post",
                                "live": True})["rows"]
    assert rows[0]["kind"] == "garmin" and rows[0]["live"] is True and rows[0]["cost"] == "free (plain code)"
    assert build(now=0)["rows"] == []


# ---------------------------------------------------------------------- last night arriving between hourly pulls
async def test_light_rounds_fetch_sleep_and_hrv_until_both_are_stored(db: Database) -> None:
    class Late(FakeGarmin):
        ready = False

        def get_sleep_data(self, day: str) -> dict[str, Any]:
            return super().get_sleep_data(day) if self.ready else self._call("sleep", day) or {}

        def get_hrv_data(self, day: str) -> dict[str, Any]:
            return super().get_hrv_data(day) if self.ready else self._call("hrv", day) or {}

    client = Late(acts=[])
    rig = Rig(db, at(7), client)
    await rig.round()  # the hourly full pull: Garmin has no night yet
    for ready in (False, True):
        client.ready = ready
        client.calls.clear()
        assert (await rig.round(after=600))["mode"] == "light"
        assert [c for c in client.calls if c[0] in ("sleep", "hrv")] == [("sleep", "2026-11-28"), ("hrv", "2026-11-28")]
    row = rig.job.health.daily("2026-11-28")
    assert row["sleep_hours"] == 7.0 and row["hrv"] == 44
    client.calls.clear()
    assert (await rig.round(after=600))["mode"] == "light"
    assert client.names() == ["stats", "activities"]
