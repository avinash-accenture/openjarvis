# ruff: noqa: E501
"""Phone reminders for your timed responsibilities ("meet Maya at the bus").

A responsibility can say where (``place``); one that follows a bus time
without a place of its own uses that bus stop. Its time can be a clock time ("07:35") or one of the
person's facts ("bus_dropoff"): then it follows that day's time, so a half
day's earlier bus moves the reminder too. School responsibilities are
skipped on days with no school (about-me or the school's calendar).

The server checks every 30 seconds and sends each reminder once, a few
minutes before (``notifications.reminder_minutes``), to the devices that
turned notifications on. Everything is worked out on this Mac.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from shield.ontology.store import OntologyStore, Responsibility, days_match

logger = logging.getLogger(__name__)

CHECK_SECONDS = 30.0
_CLOCK = re.compile(r"^\d{1,2}:\d{2}$")


@dataclass
class Reminder:
    key: str
    at: datetime
    title: str
    body: str


@dataclass
class Plan:
    """A responsibility on one day: when, and why it moved or was skipped."""

    responsibility: Responsibility
    at_time: str = ""  # "13:35"; "" = no time that day
    note: str = ""  # "Half day (about-me), time moved": for `shield about check`
    label: str = ""  # "Half day": for the phone
    skipped: str = ""  # "No school (Winter break)"
    place: str = ""  # the responsibility's place, or the bus stop of the fact it follows


_FOLLOWS = re.compile(r"^([a-z_]+)\s*([+-].*)?$")


def _attribute_time(store: OntologyStore, person_name: str, expression: str, day: date,
                    events: Optional[List[Any]] = None) -> Tuple[str, bool, str]:
    """"bus_dropoff" or "bus_dropoff -10m": that day's time for *person_name*
    (and whether it moved, and the fact's place)."""
    from shield.ontology import school_days
    from shield.ontology.importer import shift_time

    person = store.resolve(person_name) if person_name else None
    match = _FOLLOWS.match(expression.strip())
    if person is None or match is None:
        return "", False, ""
    fact = school_days.time_on(store, person, match.group(1), day, events=events)
    if fact is None:
        return "", False, ""
    at = fact.at_time
    if match.group(2):
        at = shift_time(at, match.group(2).replace(" ", "")) or at
    return at, fact.dated, fact.place


def _minutes(hhmm: str) -> int:
    h, m = (int(x) for x in hhmm.split(":"))
    return h * 60 + m


def _near_afternoon(store: OntologyStore, person: Any, hhmm: str, day: date) -> bool:
    """Is a fixed time close to the usual afternoon bus / end of school (the
    times an early dismissal moves)? A morning walk or homework isn't."""
    from shield.ontology import school_days

    for attribute in school_days.EARLY_ATTRIBUTES:
        usual = next((f for owner in [person, *store.related(person, "attends")]
                      for f in store.facts(owner, attribute) if f.at_time and days_match(f.days, day)), None)
        if usual is not None and -45 <= _minutes(hhmm) - _minutes(usual.at_time) <= 15:
            return True
    return False


def plan_day(store: OntologyStore, day: date, events: Optional[List[Any]] = None, owner: Optional[Any] = None) -> List[Plan]:
    """Your responsibilities (or *owner*'s) due on *day*, with that day's times."""
    from shield.ontology import school_days

    me = owner or store.me()
    plans = []
    for r in store.responsibilities(day, owner=me):
        if owner is not None and not owner.is_me and r.owner != owner.name:
            continue  # someone else's: only what's theirs, not the unassigned ones
        plan = Plan(r, place=r.place)
        raw = (r.at_time or "").strip()
        person = store.resolve(r.for_whom) if r.for_whom else None
        is_school = r.area == "school" or raw in school_days.SCHOOL_ATTRIBUTES
        follows = _FOLLOWS.match(raw)
        is_school = is_school or bool(follows and follows.group(1) in school_days.SCHOOL_ATTRIBUTES)
        if person is not None and is_school:
            info = school_days.day_info(store, person, day, events)
            if info.no_school:
                plan.skipped = f"No school: {info.label} ({info.source})"
            elif info.special:
                plan.note = f"{info.label} ({info.source})"
                plan.label = info.label
        if raw and not _CLOCK.match(raw):
            plan.at_time, moved, fact_place = _attribute_time(store, r.for_whom, raw, day, events)
            plan.place = plan.place or fact_place
            if moved and plan.note:
                plan.note += ", time moved"
            if not plan.at_time and not plan.skipped:
                plan.skipped = f"No {raw.split()[0].replace('_', ' ')} that day"
        elif raw:
            plan.at_time = raw
            if plan.note and person is not None and _near_afternoon(store, person, raw, day):
                plan.note += ", fixed time: won't move (use time = \"bus_dropoff -10m\" to follow the bus)"
        plans.append(plan)
    # In the order of the day, by each day's actual time (one that follows
    # the bus is only known now). Untimed critical things lead; other
    # untimed things come last.
    order = {"critical": 0, "high": 1, "normal": 2, "low": 3}

    def key(p: Plan) -> tuple:
        rank = order.get(p.responsibility.importance, 2)
        group = 1 if p.at_time else (0 if rank == 0 else 2)
        return (group, _minutes(p.at_time) if p.at_time else rank, p.responsibility.title)

    plans.sort(key=key)
    return plans


def due(store: OntologyStore, now: datetime, lead_minutes: int, events: Optional[List[Any]] = None) -> List[Reminder]:
    """Reminders that should go out now (from *lead_minutes* before, until the time)."""
    from shield.ontology.answers import spoken_time

    out = []
    for plan in plan_day(store, now.date(), events):
        if plan.skipped or not plan.at_time:
            continue
        h, m = (int(x) for x in plan.at_time.split(":"))
        at = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if not at - timedelta(minutes=lead_minutes) <= now < at:
            continue
        r = plan.responsibility
        body = f"{spoken_time(plan.at_time)}" + (f" for {r.for_whom}" if r.for_whom else "")
        if plan.place:
            body += f" at {plan.place}"
        if plan.note:
            body += f" ({plan.label or plan.note})"
        key = f"{now.date().isoformat()}|{r.title}|{plan.at_time}"
        out.append(Reminder(key, at, r.title, body))
    return out


# -- sending ---------------------------------------------------------------


def _sent_path():  # noqa: ANN202
    from shield.core.paths import get_config_dir

    return get_config_dir() / "run" / "reminders-sent.json"


def _load_sent() -> Dict[str, str]:
    try:
        return dict(json.loads(_sent_path().read_text()))
    except (OSError, ValueError):
        return {}


def _save_sent(sent: Dict[str, str], today: date) -> None:
    keep = {k: v for k, v in sent.items() if k[:10] >= (today - timedelta(days=3)).isoformat()}
    path = _sent_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(keep, fh)


def _settings() -> Tuple[bool, int]:
    try:
        from shield.core.config import load_config

        n = load_config().notifications
        return bool(n.enabled and n.reminders), int(n.reminder_minutes)
    except Exception:  # noqa: BLE001
        return True, 10


def check_once(now: Optional[datetime] = None, store: Optional[OntologyStore] = None) -> List[Reminder]:
    """Send what's due and not sent yet. Returns what was sent."""
    from shield.push import devices
    from shield.push.notify import send_all

    enabled, lead = _settings()
    if not enabled or not devices.devices():
        return []
    if now is None:
        from shield.tools.personal_data import _tz

        now = datetime.now(_tz())
    if store is None:
        from shield.ontology.live import refresh
        from shield.ontology.store import get_store

        refresh()  # edits to about-me.toml reach reminders within a check or two
        store = get_store()
    if not store.entities():
        return []
    sent = _load_sent()
    fresh = [r for r in due(store, now, lead) if r.key not in sent]
    for reminder in fresh:
        send_all({"title": reminder.title, "body": reminder.body, "url": "/", "tag": f"reminder-{reminder.key}"},
                 topic="reminders", urgency="high")
        sent[reminder.key] = now.isoformat()
    if fresh:
        _save_sent(sent, now.date())
    return fresh


class ReminderService:
    """Checks every CHECK_SECONDS in a background thread (started by `shield serve`)."""

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="shield-reminders", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        tidied: Optional[date] = None
        while not self._stop.wait(CHECK_SECONDS):
            try:
                check_once()
            except Exception:  # noqa: BLE001 - try again next time
                logger.exception("Reminder check failed")
            try:
                from shield.chief.refresh import bulletin_tick

                bulletin_tick()  # the Visa Bulletin every 6 hours, when an I-140 is on file (own thread)
            except Exception:  # noqa: BLE001
                logger.exception("Visa Bulletin check failed")
            try:
                from shield.planning.plans import tick as plan_tick

                plan_tick()  # flight prices for school breaks, within the monthly budget (only with a key)
            except Exception:  # noqa: BLE001
                logger.exception("Flight price check failed")
            try:
                from shield.planning.trips import tick as trip_tick

                trip_tick()  # airline confirmations in mail (every 6 hours); check-in and airport reminders
            except Exception:  # noqa: BLE001
                logger.exception("Trip check failed")
            if tidied != date.today():  # once a day: old special days Sam added
                tidied = date.today()
                try:
                    from shield.records.rules import check_reminders

                    check_reminders()  # documents to renew (6, 3, 1 months before)
                except Exception:  # noqa: BLE001
                    logger.exception("Records renewal check failed")
                try:
                    from shield.chief.refresh import daily

                    daily()  # official sources: re-check rules, collect news (own thread)
                except Exception:  # noqa: BLE001
                    logger.exception("Official sources refresh failed")
                try:
                    from shield.ontology.changes import tidy

                    done = tidy()
                    if done.removed:
                        logger.info("Tidied about-me.toml: removed %d past special day(s) Sam added (backup %s)",
                                    len(done.removed), done.backup)
                except Exception:  # noqa: BLE001
                    logger.exception("about-me tidy failed")
