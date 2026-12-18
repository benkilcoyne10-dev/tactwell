"""Garmin and food-log ingest feeding a daily health summary for the briefing.

Sources:
* Garmin Connect via the ``garminconnect`` library (sleep, resting HR, HRV, steps, body battery,
  activities), if GARMIN_EMAIL / GARMIN_PASSWORD are set.
* Garmin exports: daily-summary or activities CSV files, and ``.fit`` activity files (``fitparse``).
* A food log CSV: ``date,time,item,calories,protein_g,carbs_g,fat_g`` (MyFitnessPal-style headers work too).

The readiness score is a simple heuristic from sleep, resting HR and HRV against your own
7-day baseline. It is not medical advice.
"""
from __future__ import annotations

import asyncio
import contextlib
import csv
import io
import json
import logging
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterable

from ..db import Database
from ..skills.registry import Tool, ToolContext, ToolRegistry, obj_schema
from . import health_import

log = logging.getLogger(__name__)

WATCH_OFF_STEPS = 1500  # a finished day under this means the watch was off or charging, not a still day


def watch_off(steps: Any, day: str = "", today: str = "") -> bool:
    """A finished day with a tiny step count: the watch was off. Today never counts (it's still going)."""
    if steps is None or (day and today and day >= today):
        return False
    try:
        return float(steps) < WATCH_OFF_STEPS
    except (TypeError, ValueError):
        return False


DAILY_FIELDS = ("sleep_hours", "sleep_score", "resting_hr", "hrv", "steps", "body_battery", "stress")
HISTORY_DAYS = 42  # the one-time Garmin backfill: the same six weeks "What Basil has noticed" looks back over
DEMO_MEALS = ("Oats, whey and banana", "Chicken rice bowl", "Salmon, potatoes, greens")  # the simulator's sample food
BODY_WEEKS = 8  # the body trend: eight 7-day blocks, newest ending today
BODY_FIELDS = ("weight_lb", "fat_pct", "muscle_lb")
GRAMS_PER_LB = 453.59237
HEADER_MAP = {
    "date": "date", "calendar date": "date", "day": "date",
    "sleep": "sleep_hours", "sleep hours": "sleep_hours", "sleep time": "sleep_hours", "total sleep": "sleep_hours",
    "sleep duration": "sleep_hours",
    "sleep score": "sleep_score", "overall sleep score": "sleep_score",
    "resting heart rate": "resting_hr", "resting hr": "resting_hr", "rhr": "resting_hr",
    "hrv": "hrv", "hrv (ms)": "hrv", "overnight hrv": "hrv", "last night avg hrv": "hrv",
    "steps": "steps", "total steps": "steps",
    "body battery": "body_battery", "body battery high": "body_battery", "max body battery": "body_battery",
    "stress": "stress", "avg stress": "stress", "average stress": "stress", "stress level": "stress",
}
ACTIVITY_MAP = {
    "activity type": "kind", "type": "kind", "sport": "kind",
    "date": "date", "start time": "date", "time": "duration", "duration": "duration", "elapsed time": "duration",
    "avg hr": "avg_hr", "average heart rate": "avg_hr", "calories": "calories",
}
FOOD_MAP = {
    "date": "date", "time": "time", "meal": "time", "item": "item", "food": "item", "name": "item",
    "calories": "calories", "energy (kcal)": "calories", "kcal": "calories",
    "protein": "protein_g", "protein (g)": "protein_g", "protein_g": "protein_g",
    "carbs": "carbs_g", "carbohydrates (g)": "carbs_g", "carbs (g)": "carbs_g", "carbs_g": "carbs_g",
    "fat": "fat_g", "fat (g)": "fat_g", "fat_g": "fat_g",
}


def _num(value: Any) -> float | None:
    if value is None:
        return None
    text = str(value).strip().replace(",", "")
    if text in ("", "--", "-", "n/a", "None"):
        return None
    if re.fullmatch(r"\d{1,2}:\d{2}(:\d{2})?", text):  # h:mm or h:mm:ss
        parts = [int(p) for p in text.split(":")]
        hours = parts[0] + parts[1] / 60 + (parts[2] / 3600 if len(parts) == 3 else 0)
        return round(hours, 2)
    match = re.match(r"^-?\d+(\.\d+)?", text)
    return float(match.group(0)) if match else None


def _minutes(value: Any) -> float | None:
    text = str(value or "").strip()
    if re.fullmatch(r"\d{1,2}:\d{2}:\d{2}(\.\d+)?", text):
        h, m, s = text.split(":")
        return round(int(h) * 60 + int(m) + float(s) / 60, 1)
    if re.fullmatch(r"\d{1,3}:\d{2}", text):
        m, s = text.split(":")
        return round(int(m) + int(s) / 60, 1)
    return _num(text)


def _date(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%m/%d/%Y", "%m/%d/%y", "%d/%m/%Y",
                "%b %d, %Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return None


def _normalize(headers: Iterable[str], mapping: dict[str, str]) -> dict[str, str]:
    out = {}
    for header in headers:
        key = mapping.get(header.strip().lower())
        if key and key not in out.values():
            out[header] = key
    return out


class HealthStore:
    def __init__(self, db: Database) -> None:
        self.db = db

    # ------------------------------------------------------------------ writes
    def upsert_daily(self, day: str, source: str = "manual", **values: Any) -> None:
        values = {k: v for k, v in values.items() if k in DAILY_FIELDS and v is not None}
        if not values:
            return
        # one statement: two syncs at once can't both try to add the same new day
        columns = ["date", *values, "source", "updated_at"]
        sets = ",".join(f"{k}=excluded.{k}" for k in columns[1:])
        self.db.execute(f"INSERT INTO health_daily({','.join(columns)}) VALUES({','.join('?' * len(columns))}) "
                        f"ON CONFLICT(date) DO UPDATE SET {sets}", (day, *values.values(), source, time.time()))

    def clear_demo(self) -> int:
        """Remove the simulator's sample rows. Called as soon as real data arrives, so fake days never
        sit in the user's 7-day averages or a fake score survives on a day Garmin only partly filled."""
        removed = 0
        # sample meals sit only on sample days: a real meal with the same name, logged any other day, stays
        days = [r["date"] for r in self.db.query("SELECT date FROM health_daily WHERE source='demo'")]
        meals = [(f"DELETE FROM food_log WHERE date IN ({','.join('?' * len(days))}) AND item IN "
                  f"({','.join('?' * len(DEMO_MEALS))})", (*days, *DEMO_MEALS))] if days else []
        for sql, args in (*meals, ("DELETE FROM health_daily WHERE source='demo'", ()),
                          ("DELETE FROM workouts WHERE source='demo'", ())):
            removed += self.db.execute(sql, args).rowcount or 0
        return removed

    def add_workout(self, day: str, kind: str, start: str = "", duration_min: float | None = None,
                    avg_hr: float | None = None, calories: float | None = None, source: str = "manual") -> None:
        self.db.execute(
            "INSERT INTO workouts(date, start, kind, duration_min, avg_hr, calories, source) VALUES(?,?,?,?,?,?,?) "
            "ON CONFLICT(date, start, kind) DO UPDATE SET duration_min=excluded.duration_min, avg_hr=excluded.avg_hr, "
            "calories=excluded.calories, source=excluded.source",
            (day, start, kind, duration_min, avg_hr, calories, source))

    def add_food(self, day: str, item: str, time_of_day: str = "", calories: float | None = None,
                 protein_g: float | None = None, carbs_g: float | None = None, fat_g: float | None = None) -> None:
        self.db.execute(
            "INSERT INTO food_log(date, time, item, calories, protein_g, carbs_g, fat_g) VALUES(?,?,?,?,?,?,?) "
            "ON CONFLICT(date, time, item) DO UPDATE SET calories=excluded.calories, protein_g=excluded.protein_g, "
            "carbs_g=excluded.carbs_g, fat_g=excluded.fat_g",
            (day, time_of_day, item, calories, protein_g, carbs_g, fat_g))

    def add_weigh_in(self, day: str, weight_lb: float, fat_pct: float | None = None,
                     muscle_lb: float | None = None, source: str = "manual") -> None:
        """One weigh-in a day, the latest write winning; body fat or muscle already on file for the day stay."""
        day = date.fromisoformat(day).isoformat()
        weight_lb = float(weight_lb)
        if not 50 <= weight_lb <= 600:  # a misheard number or kilograms would bend the whole average
            raise ValueError(f"{weight_lb:g} lb is outside 50 to 600 lb")
        if fat_pct is not None and not 2 <= float(fat_pct) <= 75:
            raise ValueError(f"body fat of {float(fat_pct):g}% is outside 2 to 75%")
        self.db.execute(
            "INSERT INTO body_log(date, weight_lb, fat_pct, muscle_lb, source, updated_at) VALUES(?,?,?,?,?,?) "
            "ON CONFLICT(date) DO UPDATE SET weight_lb=excluded.weight_lb, "
            "fat_pct=COALESCE(excluded.fat_pct, fat_pct), muscle_lb=COALESCE(excluded.muscle_lb, muscle_lb), "
            "source=excluded.source, updated_at=excluded.updated_at "
            "WHERE NOT (body_log.source='manual' AND excluded.source='garmin')",  # The user's own correction stays
            (day, round(weight_lb, 2), fat_pct, muscle_lb, source, time.time()))

    def import_body(self, payload: Any) -> int:
        """Garmin's ``get_body_composition`` (weights in grams): one row a day, several weigh-ins averaged."""
        entries = payload.get("dateWeightList") if isinstance(payload, dict) else None
        days: dict[str, list[dict[str, Any]]] = {}
        for entry in entries or []:
            if isinstance(entry, dict) and entry.get("calendarDate") and entry.get("weight"):
                days.setdefault(str(entry["calendarDate"]), []).append(entry)
        count = 0
        for day, rows in days.items():
            def mean(key: str, scale: float = 1.0) -> float | None:
                values = [float(r[key]) / scale for r in rows if r.get(key)]  # Garmin sends 0 or null for "not measured"
                return round(sum(values) / len(values), 2) if values else None
            try:
                self.add_weigh_in(day, mean("weight", GRAMS_PER_LB), mean("bodyFat"),  # type: ignore[arg-type]
                                  mean("muscleMass", GRAMS_PER_LB), source="garmin")
                count += 1
            except (TypeError, ValueError) as exc:
                log.warning("Garmin weigh-in for %s skipped: %s", day, exc)
        return count

    def body_trend(self, today: date | None = None, weeks: int = BODY_WEEKS) -> dict[str, Any] | None:
        """Weight and body composition as 7-day averages (newest block ends today), never a single day's reading
        dressed up as a trend. A week without a weigh-in stays empty. None until there's one on file."""
        today = today or date.today()
        rows = self.db.query("SELECT * FROM body_log WHERE date>? AND date<=? ORDER BY date",
                             ((today - timedelta(days=7 * weeks)).isoformat(), today.isoformat()))
        if not rows:
            return None
        blocks = []
        for back in range(weeks - 1, -1, -1):
            end = today - timedelta(days=7 * back)
            start = end - timedelta(days=6)
            inside = [r for r in rows if start.isoformat() <= r["date"] <= end.isoformat()]
            block: dict[str, Any] = {"start": start.isoformat(), "end": end.isoformat(), "weigh_ins": len(inside)}
            for field in BODY_FIELDS:
                values = [r[field] for r in inside if r[field] is not None]
                block[field] = round(sum(values) / len(values), 1) if values else None
            blocks.append(block)
        filled = [b for b in blocks if b["weigh_ins"]]
        latest, previous = filled[-1], filled[-2] if len(filled) > 1 else None
        change = {f: round(latest[f] - previous[f], 1)
                  if previous and latest[f] is not None and previous[f] is not None else None for f in BODY_FIELDS}

        def span(block: dict[str, Any]) -> str:
            a, b = date.fromisoformat(block["start"]), date.fromisoformat(block["end"])
            return f"{a:%b} {a.day} to {b:%b} {b.day}"

        count = latest["weigh_ins"]
        say = (f"Weight averaged {latest['weight_lb']:.1f} lb from {span(latest)} "
               f"({count} weigh-in{'s' if count != 1 else ''})")
        versus = ""
        if previous:
            adjacent = blocks.index(latest) - blocks.index(previous) == 1
            versus = "the week before" if adjacent else span(previous)
            diff = change["weight_lb"]
            say += (f", level with {versus}" if not diff else
                    f", {'up' if diff > 0 else 'down'} {abs(diff):.1f} lb from {versus}")
        def delta(field: str, unit: str) -> str:
            d = change[field]
            return "" if d is None else "level" if not d else f"{'▲' if d > 0 else '▼'} {abs(d):.1f}{unit}"

        # the Health card's words, so the HUD only draws them
        chip = delta("weight_lb", " lb")
        tiles = [[label, f"{latest[f]}{unit}", delta(f, step)] for label, f, unit, step in
                 (("Body fat", "fat_pct", "%", " pt"), ("Muscle", "muscle_lb", " lb", " lb")) if latest[f] is not None]
        return {"weeks": blocks, "latest": latest, "previous": previous, "change": change,
                "when": f"{span(latest)} · weigh-ins: {count}", "chip": f"{chip} vs {versus}" if chip else "",
                "tiles": tiles, "say": say + "."}

    def is_empty(self) -> bool:
        return self.db.one("SELECT COUNT(*) AS n FROM health_daily")["n"] == 0  # type: ignore[index]

    # ------------------------------------------------------------------ importers
    def import_csv_text(self, text: str, source: str = "csv") -> dict[str, Any]:
        reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
        headers = [h.strip() for h in (reader.fieldnames or [])]
        lower = {h.lower() for h in headers}
        with self.db.transaction():  # one commit, and a file that fails partway leaves nothing behind
            self.clear_demo()  # real numbers are arriving: the samples go
            if "item" in lower or "food" in lower or ("meal" in lower and "calories" in lower):
                return self._import_food(reader)
            if lower & {"activity type", "sport"}:
                return self._import_activities(reader, source)
            return self._import_daily(reader, source)

    def import_export(self, result: dict[str, Any]) -> dict[str, Any]:
        """A previewed file (Apple Health, WHOOP, Garmin CSV or .fit): all of it lands, or none of it."""
        with self.db.transaction():
            self.clear_demo()
            if "writes" not in result:
                return health_import.apply(self, result)
            for method, args, kwargs in result["writes"]:
                getattr(self, method)(*args, **kwargs)
        return {"days": len(result["days"]), "workouts": len(result["workouts"]), "meals": result["meals"],
                "not_stored": []}

    def read_file_for_preview(self, path: str, name: str) -> dict[str, Any]:
        """What a chosen file holds, without writing. ``path`` is a copy with ``name``'s extension."""
        suffix = Path(path).suffix.lower()
        if suffix == ".fit":
            peek = _Peek()
            peek.import_fit(Path(path), label=name)
            return peek.result("fit")
        if suffix != ".csv":
            return health_import.read_export(path, name)
        refused = None
        try:
            found = health_import.read_export(path, name)  # WHOOP first
            if found["days"] or found["workouts"]:
                return found
        except health_import.ImportRefused as exc:
            refused = exc
        with open(path, "rb") as f:
            text = f.read().decode("utf-8-sig", errors="replace")
        peek = _Peek()
        try:
            peek.import_csv_text(text, source=f"file:{name}")
        except (ValueError, csv.Error) as exc:
            raise refused or health_import.ImportRefused(
                "that CSV isn't a Garmin, activities, food-log or WHOOP file") from exc
        return peek.result("csv")

    def import_file(self, path: str | Path) -> dict[str, Any]:
        path = Path(path)
        if path.suffix.lower() == ".fit":
            return self.import_fit(path)
        return self.import_csv_text(path.read_text(encoding="utf-8-sig", errors="replace"), source=f"file:{path.name}")

    def _import_daily(self, reader: csv.DictReader, source: str) -> dict[str, Any]:
        mapping = _normalize(reader.fieldnames or [], HEADER_MAP)
        if "date" not in mapping.values():
            raise ValueError("CSV has no date column")
        count = 0
        for row in reader:
            values = {mapping[h]: row[h] for h in mapping if h in row}
            day = _date(values.pop("date", None))
            if not day:
                continue
            parsed = {k: _num(v) for k, v in values.items()}
            if parsed.get("sleep_hours") and parsed["sleep_hours"] > 24:  # minutes
                parsed["sleep_hours"] = round(parsed["sleep_hours"] / 60, 2)
            if parsed.get("steps") is not None:
                parsed["steps"] = int(parsed["steps"])
            self.upsert_daily(day, source=source, **parsed)
            count += 1
        return {"type": "daily", "rows": count}

    def _import_activities(self, reader: csv.DictReader, source: str) -> dict[str, Any]:
        mapping = _normalize(reader.fieldnames or [], ACTIVITY_MAP)
        count = 0
        for row in reader:
            values = {mapping[h]: row[h] for h in mapping if h in row}
            raw_date = values.get("date", "")
            day = _date(raw_date)
            if not day:
                continue
            start = str(raw_date)[11:16] if len(str(raw_date)) >= 16 else ""
            self.add_workout(day, values.get("kind") or "Workout", start, _minutes(values.get("duration")),
                             _num(values.get("avg_hr")), _num(values.get("calories")), source)
            count += 1
        return {"type": "activities", "rows": count}

    def _import_food(self, reader: csv.DictReader) -> dict[str, Any]:
        mapping = _normalize(reader.fieldnames or [], FOOD_MAP)
        count = 0
        for row in reader:
            values = {mapping[h]: row[h] for h in mapping if h in row}
            day = _date(values.get("date"))
            item = (values.get("item") or "").strip() or (values.get("time") or "Meal")
            if not day:
                continue
            self.add_food(day, item, (values.get("time") or "").strip(), _num(values.get("calories")),
                          _num(values.get("protein_g")), _num(values.get("carbs_g")), _num(values.get("fat_g")))
            count += 1
        return {"type": "food", "rows": count}

    def import_fit(self, path: Path, fitfile: Any = None, label: str = "") -> dict[str, Any]:
        self.clear_demo()
        handle = None
        if fitfile is None:
            try:
                from fitparse import FitFile  # type: ignore[import-not-found]
            except ImportError as exc:
                raise RuntimeError("fitparse is needed for .fit files (pip install basil[health])") from exc
            handle = open(path, "rb")  # closed below: Windows can't delete a file that is still open
            fitfile = FitFile(handle)
        try:
            return self._import_sessions(fitfile, label or path.name)
        finally:
            if handle is not None:
                handle.close()

    def _import_sessions(self, fitfile: Any, name: str) -> dict[str, Any]:
        count = 0
        for message in fitfile.get_messages("session"):
            values = {d.name: d.value for d in message}
            start = values.get("start_time")
            if not isinstance(start, datetime):
                continue
            if start.tzinfo is None:  # fitparse gives naive UTC
                start = start.replace(tzinfo=timezone.utc)
            start = start.astimezone()  # the PC's zone is home time
            elapsed = values.get("total_elapsed_time") or values.get("total_timer_time")
            self.add_workout(start.date().isoformat(), str(values.get("sport") or "workout").title(),
                             start.strftime("%H:%M"), round(float(elapsed) / 60, 1) if elapsed else None,
                             values.get("avg_heart_rate"), values.get("total_calories"), f"fit:{name}")
            count += 1
        return {"type": "fit", "rows": count}

    # ------------------------------------------------------------------ Garmin Connect
    SLEEP_START_KEY = "watch.sleep_start"

    def note_sleep_start(self, day: str, stamp_ms: Any) -> None:
        """The watch's reported sleep start for the night ending on ``day`` (UTC), the last 14 nights kept."""
        try:
            moment = datetime.fromtimestamp(int(stamp_ms) / 1000, timezone.utc)
        except (TypeError, ValueError, OverflowError, OSError):
            return
        try:
            kept = json.loads(self.db.get_setting(self.SLEEP_START_KEY, "") or "{}")
        except ValueError:
            kept = {}
        kept = kept if isinstance(kept, dict) else {}
        kept[day] = moment.isoformat()
        self.db.set_setting(self.SLEEP_START_KEY, json.dumps(dict(sorted(kept.items())[-14:]), sort_keys=True))

    def real_days(self, since: str) -> int:
        """Days of the user's own numbers on file since a date (the simulator's samples don't count)."""
        row = self.db.one("SELECT COUNT(*) AS n FROM health_daily WHERE date>=? AND COALESCE(source, '') "
                          "NOT IN ('demo', 'simulator', 'sim')", (since,))
        return int(row["n"]) if row else 0

    def sync_window(self, today: date, backfilled: bool) -> int:
        """How many days the next Garmin round pulls: the last 3, or, once, the whole history window when
        fewer than half of its days are on file, so patterns don't wait weeks for nights the watch already has."""
        if backfilled:
            return 3
        since = (today - timedelta(days=HISTORY_DAYS)).isoformat()
        return HISTORY_DAYS if self.real_days(since) < HISTORY_DAYS // 2 else 3

    def sync_garmin(self, client: Any, days: int = 3, today: date | None = None, *, activity_days: int = 0,
                    collect: list[dict[str, Any]] | None = None, stats_only: bool = False,
                    errors: list[BaseException] | None = None, night: bool = False) -> dict[str, Any]:
        """Pull recent days from a logged-in ``garminconnect.Garmin`` client: the daily numbers for ``days`` days
        (only the steps/HR/stress card with ``stats_only``, for the quick rounds, plus sleep and HRV with ``night``)
        and the activities over ``max(days, activity_days)`` days, also handed back in ``collect`` for the strength-set import. A rate limit
        or a rejected sign-in is raised, so the sync job backs off instead of pressing on; anything else is logged
        and skipped, and a failed activity list also lands in ``errors`` (the job counts that round as failed)."""
        today = today or date.today()
        synced = 0
        self.clear_demo()
        for offset in range(days):
            day = (today - timedelta(days=offset)).isoformat()
            values: dict[str, Any] = {}
            try:
                stats = client.get_stats(day) or {}
                values.update(steps=stats.get("totalSteps"), resting_hr=stats.get("restingHeartRate"),
                              body_battery=stats.get("bodyBatteryHighestValue"),
                              stress=stats.get("averageStressLevel"))
            except Exception as exc:  # noqa: BLE001
                _raise_if_limited(exc)
                log.warning("Garmin stats for %s failed: %s", day, exc)
            if night or not stats_only:
                try:
                    sleep = (client.get_sleep_data(day) or {}).get("dailySleepDTO") or {}
                    if sleep.get("sleepTimeSeconds"):
                        values["sleep_hours"] = round(sleep["sleepTimeSeconds"] / 3600, 2)
                    score = ((sleep.get("sleepScores") or {}).get("overall") or {}).get("value")
                    if score is not None:
                        values["sleep_score"] = score
                    if sleep.get("sleepStartTimestampGMT"):  # the wake light counts from it
                        self.note_sleep_start(day, sleep["sleepStartTimestampGMT"])
                except Exception as exc:  # noqa: BLE001
                    _raise_if_limited(exc)
                    log.warning("Garmin sleep for %s failed: %s", day, exc)
                try:
                    hrv = ((client.get_hrv_data(day) or {}).get("hrvSummary") or {}).get("lastNightAvg")
                    if hrv is not None:
                        values["hrv"] = hrv
                except Exception as exc:  # noqa: BLE001
                    _raise_if_limited(exc)
                    log.warning("Garmin HRV for %s failed: %s", day, exc)
            if any(v is not None for v in values.values()):
                self.upsert_daily(day, source="garmin", **values)
                synced += 1
        weigh = getattr(client, "get_body_composition", None)
        if not stats_only and callable(weigh):  # one call for the whole trend window, on the hourly full pull only
            try:
                start = (today - timedelta(days=7 * BODY_WEEKS - 1)).isoformat()
                self.import_body(weigh(start, today.isoformat()))
            except Exception as exc:  # noqa: BLE001
                _raise_if_limited(exc)
                log.warning("Garmin body composition failed: %s", exc)
        workouts = 0
        window = max(days, activity_days)
        if window > 0:
            try:
                start = (today - timedelta(days=window - 1)).isoformat()
                acts = [a for a in client.get_activities_by_date(start, today.isoformat()) or [] if isinstance(a, dict)]
                for act in acts:
                    stamp = str(act.get("startTimeLocal", ""))
                    self.add_workout(stamp[:10], (act.get("activityType") or {}).get("typeKey", "workout").replace("_", " ").title(),
                                     stamp[11:16], round((act.get("duration") or 0) / 60, 1) or None,
                                     act.get("averageHR"), act.get("calories"), "garmin")
                    workouts += 1
                if collect is not None:
                    collect.extend(acts)
            except Exception as exc:  # noqa: BLE001
                _raise_if_limited(exc)
                log.warning("Garmin activities failed: %s", exc)
                if errors is not None:
                    errors.append(exc)
        return {"days": synced, "workouts": workouts}

    # ------------------------------------------------------------------ summary
    def daily(self, day: str) -> dict[str, Any] | None:
        return self.db.one("SELECT * FROM health_daily WHERE date=?", (day,))

    def summary(self, today: date | None = None) -> dict[str, Any]:
        today = today or date.today()
        day = today.isoformat()
        yesterday = (today - timedelta(days=1)).isoformat()
        week_ago = (today - timedelta(days=7)).isoformat()
        latest = self.daily(day) or self.daily(yesterday)
        baseline_rows = self.db.query(
            "SELECT * FROM health_daily WHERE date>=? AND date<? ORDER BY date", (week_ago, latest["date"] if latest else day))

        def avg(field: str) -> float | None:
            # watch-off days would drag the step average down as if he'd sat still: they're gaps, not zeros
            values = [r[field] for r in baseline_rows if r.get(field) is not None
                      and not (field == "steps" and watch_off(r[field], r["date"], day))]
            return round(sum(values) / len(values), 1) if values else None

        baseline = {f: avg(f) for f in ("sleep_hours", "sleep_score", "resting_hr", "hrv", "steps", "body_battery")}
        food_rows = {d: self.db.one(
            "SELECT COUNT(*) AS items, SUM(calories) AS calories, SUM(protein_g) AS protein_g, "
            "SUM(carbs_g) AS carbs_g, SUM(fat_g) AS fat_g FROM food_log WHERE date=?", (d,)) for d in (yesterday, day)}
        workouts = self.db.query("SELECT * FROM workouts WHERE date>=? ORDER BY date DESC, start DESC",
                                 ((today - timedelta(days=6)).isoformat(),))  # seven days, today included
        readiness = self.readiness(latest, baseline)
        newest = None
        if latest is None:
            # nothing for today or yesterday: say how old the newest real numbers are (the watch hasn't
            # synced since), not a bare "no data" that reads like Basil lost them
            newest = self.db.one("SELECT date FROM health_daily WHERE COALESCE(source, '') NOT IN "
                                 "('demo', 'simulator', 'sim') ORDER BY date DESC LIMIT 1")
            if newest:
                last = date.fromisoformat(newest["date"])
                readiness["reasons"] = [f"the newest numbers from your watch are from {last:%A}, {last:%b} {last.day}"]
        # The simulator seeds sample rows (source="demo") so screens aren't empty. Never let them pass as the user's.
        sources = {r["source"] for r in self.db.query("SELECT DISTINCT source FROM health_daily")}
        demo = bool(sources) and sources <= {"demo"}
        return {
            "date": day,
            "demo": demo,
            "demo_note": ("This is the simulator's SAMPLE data, not the user's real sleep or training. Connect Garmin "
                          "or import a file for real numbers; never present this as his.") if demo else "",
            "latest": {k: latest.get(k) for k in ("date", *DAILY_FIELDS)} if latest else None,
            "last_data": latest["date"] if latest else (newest["date"] if newest else None),
            "sleep_debt": _sleep_debt(self.db, today),
            "body": self.body_trend(today),
            "baseline_7d": baseline,
            "readiness": readiness,
            "food": {"yesterday": _food(food_rows[yesterday]), "today": _food(food_rows[day])},
            "workouts_7d": [{k: w[k] for k in ("date", "start", "kind", "duration_min", "avg_hr")} for w in workouts],
            # two weeks, oldest first, for the HUD's trend lines
            "watch_off_days": [r["date"] for r in self.db.query(
                "SELECT date, steps FROM health_daily WHERE date>? AND date<? AND COALESCE(source,'') != 'demo'",
                ((today - timedelta(days=14)).isoformat(), day)) if watch_off(r["steps"], r["date"], day)],
            "history": [{k: r.get(k) for k in ("date", *DAILY_FIELDS)} for r in self.db.query(
                "SELECT * FROM health_daily WHERE date>? AND date<=? ORDER BY date",
                ((today - timedelta(days=14)).isoformat(), day))],
            "note": "Readiness is a rough heuristic from your own data, not medical advice.",
        }

    @staticmethod
    def readiness(latest: dict[str, Any] | None, baseline: dict[str, Any]) -> dict[str, Any]:
        if not latest:
            return {"score": None, "label": "no data", "reasons": ["no recent Garmin data"]}  # the HUD adds the period
        if all(latest.get(k) is None for k in ("sleep_hours", "sleep_score", "hrv")):
            # a steps-only sync says nothing about recovery: no score beats calling the day normal
            return {"score": None, "label": "waiting for sleep", "reasons": ["last night's sleep hasn't synced yet"]}
        score = 70.0
        reasons = []
        sleep = latest.get("sleep_hours")
        if sleep is not None:
            if sleep >= 7.5:
                score += 10
                reasons.append(f"good sleep ({sleep:.1f} h)")
            elif sleep < 6:
                score -= 15
                reasons.append(f"short sleep ({sleep:.1f} h)")
        if latest.get("sleep_score") is not None:
            score += (latest["sleep_score"] - 75) * 0.3
        rhr, base_rhr = latest.get("resting_hr"), baseline.get("resting_hr")
        if rhr is not None and base_rhr:
            delta = rhr - base_rhr
            if delta >= 5:
                score -= 12
                reasons.append(f"resting HR {delta:+.0f} vs your week")
            elif delta <= -2:
                score += 5
                reasons.append(f"resting HR {delta:+.0f} vs your week")
        hrv, base_hrv = latest.get("hrv"), baseline.get("hrv")
        if hrv is not None and base_hrv:
            ratio = hrv / base_hrv
            if ratio < 0.85:
                score -= 12
                reasons.append("HRV below your baseline")
            elif ratio > 1.05:
                score += 6
                reasons.append("HRV above your baseline")
        if latest.get("body_battery") is not None and latest["body_battery"] < 40:
            score -= 8
            reasons.append("low body battery")
        score = max(0, min(100, round(score)))
        label = "ready to push" if score >= 80 else "normal training" if score >= 60 else "take it easier"
        return {"score": score, "label": label, "reasons": reasons}


def garmin_error_kind(exc: BaseException) -> str:
    """"rate" (a 429: Garmin wants Basil to slow down), "auth" (the saved sign-in was rejected) or "" for anything
    else (Garmin down, the network, one odd day). Read from garminconnect's error types and the HTTP status."""
    name = type(exc).__name__
    status = getattr(getattr(exc, "response", None), "status_code", None)
    text = str(exc)
    if "TooManyRequests" in name or status in (427, 429) or re.search(r"\b42[79]\b|too many requests|rate.?limit",
                                                                       text, re.I):
        return "rate"
    if "Authentication" in name or status == 401 or re.search(r"\b401\b|unauthori[sz]ed", text, re.I):
        return "auth"
    return ""


def _raise_if_limited(exc: BaseException) -> None:
    if garmin_error_kind(exc):
        raise exc


def _food(row: dict[str, Any] | None) -> dict[str, Any]:
    if not row or not row.get("items"):
        return {"items": 0}
    return {k: (round(v) if isinstance(v, float) else v) for k, v in row.items()}


class _Peek(HealthStore):
    """The same importers, writing to a list instead of the database: the preview before the user confirms."""

    def __init__(self) -> None:
        super().__init__(SimpleNamespace(transaction=contextlib.nullcontext))  # type: ignore[arg-type]
        self.writes: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    def clear_demo(self) -> int:
        return 0

    def upsert_daily(self, day: str, source: str = "manual", **values: Any) -> None:
        if any(values.get(k) is not None for k in DAILY_FIELDS):
            self.writes.append(("upsert_daily", (day,), {"source": source, **values}))

    def add_workout(self, *args: Any) -> None:
        self.writes.append(("add_workout", args, {}))

    def add_food(self, *args: Any) -> None:
        self.writes.append(("add_food", args, {}))

    def result(self, kind: str) -> dict[str, Any]:
        days = {a[0]: {} for m, a, _ in self.writes if m == "upsert_daily"}
        workouts = [a for m, a, _ in self.writes if m == "add_workout"]
        meals = sum(1 for m, _, _ in self.writes if m == "add_food")
        return {"source": kind, "writes": self.writes, "days": days, "workouts": workouts, "meals": meals,
                "notes": []}


def seed_demo_health(store: HealthStore, today: date | None = None) -> None:
    """Sample data so the simulator's briefing has something to say."""
    today = today or date.today()
    rows = [(7.4, 78, 52, 61, 9800, 82), (6.8, 72, 53, 58, 11200, 75), (7.9, 84, 51, 64, 8700, 88),
            (6.1, 65, 55, 54, 6400, 60), (7.2, 77, 52, 60, 10400, 80), (8.0, 86, 50, 66, 7300, 90),
            (7.6, 81, 51, 63, 12100, 85)]
    for offset, (sleep, score, rhr, hrv, steps, battery) in enumerate(rows):
        day = (today - timedelta(days=len(rows) - 1 - offset)).isoformat()
        store.upsert_daily(day, source="demo", sleep_hours=sleep, sleep_score=score, resting_hr=rhr, hrv=hrv,
                           steps=steps, body_battery=battery)
    yesterday = (today - timedelta(days=1)).isoformat()
    for when, item, kcal, p, c, f in zip(("08:00", "12:30", "19:00"), DEMO_MEALS,
                                         (620, 780, 850), (42, 55, 48), (90, 85, 70), (12, 20, 35)):
        store.add_food(yesterday, item, when, kcal, p, c, f)
    store.add_workout(yesterday, "Strength Training", "06:15", 55, 128, 410, "demo")
    store.add_workout((today - timedelta(days=3)).isoformat(), "Running", "17:30", 32, 151, 360, "demo")


def _sleep_debt(db: Any, today: date) -> dict[str, Any] | None:
    try:
        from ..cos.bedtime import sleep_debt

        return sleep_debt(db, today)
    except Exception:  # noqa: BLE001  (the summary never fails over the debt line)
        log.debug("sleep debt failed", exc_info=True)
        return None


def register_health_tools(registry: ToolRegistry, store: HealthStore, workspace: Any = None,
                          garmin_login: Any = None, garmin_sync: Any = None) -> None:
    """``garmin_sync`` (the sync job, or a callable that returns it) makes "sync my Garmin" one of the job's own
    rounds: its signed-in client, its backoff and the strength-set import."""
    async def health_summary(a: dict[str, Any], c: ToolContext) -> Any:
        day = date.fromisoformat(a["date"]) if a.get("date") else None
        return store.summary(day)

    async def log_food(a: dict[str, Any], c: ToolContext) -> Any:
        day = a.get("date") or date.today().isoformat()
        store.add_food(day, a["item"], a.get("time", datetime.now().strftime("%H:%M")), a.get("calories"),
                       a.get("protein_g"), a.get("carbs_g"), a.get("fat_g"))
        return {"logged": a["item"], "date": day}

    async def log_weight(a: dict[str, Any], c: ToolContext) -> Any:
        day = a.get("date") or date.today().isoformat()
        store.add_weigh_in(day, a["pounds"], a.get("body_fat_pct"))
        trend = store.body_trend(date.today())
        return {"logged_lb": a["pounds"], "date": day, "trend": trend["say"] if trend else None}

    async def import_health_file(a: dict[str, Any], c: ToolContext) -> Any:
        if workspace is None:
            raise RuntimeError("no workspace configured")
        return await asyncio.to_thread(store.import_file, workspace.path(a["path"]))

    async def sync_garmin(a: dict[str, Any], c: ToolContext) -> Any:
        job = garmin_sync() if callable(garmin_sync) else garmin_sync
        if job is not None:
            out = await job.run_round(full=True, days=int(a.get("days", 3)))
            if out.get("ok"):
                return {k: out[k] for k in ("days", "workouts", "strength") if out.get(k) is not None}
            if out.get("error") == "not signed in":
                return {"synced": False, "reason": "Garmin isn't signed in. Run `python -m basil garmin-login` once "
                                                   "in a terminal, or import a Garmin export file."}
            return {"synced": False, "reason": out.get("say") or out.get("error") or "the Garmin pull failed"}
        # garmin_login may be a resolver that looks for saved tokens now, so signing in while Basil runs works
        login = garmin_login() if getattr(garmin_login, "resolves", False) else garmin_login
        if login is None:
            return {"synced": False, "reason": "Garmin isn't signed in. Run `python -m basil garmin-login` once in a "
                                               "terminal, or import a Garmin export file."}
        client = await asyncio.to_thread(login)
        return await asyncio.to_thread(store.sync_garmin, client, int(a.get("days", 3)))

    async def health_long_term(a: dict[str, Any], c: ToolContext) -> Any:
        from ..trends import long_term

        return long_term(store.db, date.today(), int(a.get("weeks", 26)))

    specs = [
        ("health_summary", "Sleep, resting HR, HRV, steps, food and workouts with a readiness estimate, plus the "
                           "weight and body-fat weekly averages under 'body' (quote those, not a single weigh-in).",
         obj_schema({"date": {"type": "string", "description": "YYYY-MM-DD, default today"}}), health_summary),
        ("health_long_term", "Months of sleep, HRV and resting heart rate: weekly averages, the best weeks, and the "
                             "last four weeks against the four before. For 'how's my sleep been over the months' or "
                             "'what was my best week'.",
         obj_schema({"weeks": {"type": "integer", "minimum": 4, "maximum": 104}}), health_long_term),
        ("log_food", "Add an item to the food log. From a meal photo, give the user the calorie and protein estimate as an "
                     "estimate and ask first; call this only after his yes, with \"(est.)\" ending the item. Leave "
                     "out any number you can't estimate, never zero.",
         obj_schema({"item": {"type": "string", "minLength": 1}, "calories": {"type": "number", "minimum": 0},
                     "protein_g": {"type": "number", "minimum": 0}, "carbs_g": {"type": "number", "minimum": 0},
                     "fat_g": {"type": "number", "minimum": 0}, "time": {"type": "string"},
                     "date": {"type": "string"}}, ["item"]), log_food),
        ("log_weight", "Record a weigh-in the user tells you ('I weighed 186 this morning'). Pounds; convert from kg.",
         obj_schema({"pounds": {"type": "number", "minimum": 50, "maximum": 600},
                     "body_fat_pct": {"type": "number", "minimum": 2, "maximum": 75},
                     "date": {"type": "string", "description": "YYYY-MM-DD, default today"}}, ["pounds"]), log_weight),
        ("import_health_file", "Import a Garmin CSV/FIT export or a food-log CSV from the workspace.",
         obj_schema({"path": {"type": "string"}}, ["path"]), import_health_file),
        ("sync_garmin", "Pull the last few days from Garmin Connect (if configured).",
         obj_schema({"days": {"type": "integer", "minimum": 1, "maximum": 14}}), sync_garmin),
    ]
    for name, description, schema, handler in specs:
        registry.register(Tool(name, description, schema, handler, category="health", timeout_s=120))


def has_garmin_tokens(tokenstore: str) -> bool:
    path = Path(tokenstore)
    return path.is_dir() and any(path.iterdir())


def garmin_login_factory(email: str, password: str, tokenstore: str) -> Any:
    """A login callable, or None when Garmin isn't set up. Saved tokens (from `python -m basil garmin-login`)
    are preferred, so the password never has to live in .env."""
    if not has_garmin_tokens(tokenstore) and not (email and password):
        return None

    def login() -> Any:
        try:
            from garminconnect import Garmin  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError("garminconnect is needed (pip install basil[health])") from exc
        Path(tokenstore).mkdir(parents=True, exist_ok=True)
        client = Garmin(email or None, password or None)
        client.login(tokenstore)  # loads saved tokens, or signs in and saves them
        return client

    return login


def garmin_sign_in(email: str, tokenstore: str) -> None:
    """One-time interactive sign-in: password and any 2FA code are typed in the terminal, never stored."""
    import getpass

    from garminconnect import Garmin  # type: ignore[import-not-found]

    email = email or input("Garmin email: ").strip()
    password = getpass.getpass("Garmin password (not saved): ")
    Path(tokenstore).mkdir(parents=True, exist_ok=True)
    client = Garmin(email, password, prompt_mfa=lambda: input("Garmin verification code: ").strip())
    client.login(tokenstore)
    print(f"Signed in. Garmin tokens saved to {tokenstore}; Basil will sync on its own from now on.")
