"""Create and change calendar events and reminders through EventKit."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, Optional

from shield.actions.store import ActionNotPerformed
from shield.connectors import apple_calendar_eventkit as ek

_EVENTS = 0  # EKEntityTypeEvent
_REMINDERS = 1  # EKEntityTypeReminder
_THIS_EVENT = 0  # EKSpanThisEvent: change only this occurrence
_GRANTED = (3,)  # full access
_WRITE_ONLY = 4  # may add events but not read or change them
_LOCAL_SOURCE = 0  # EKSourceTypeLocal: "On My Mac", never leaves this Mac


def _store(entity: int, write_only_ok: bool = False) -> Any:
    if not ek.available():
        raise ActionNotPerformed(
            "Calendar and Reminders actions need EventKit on macOS."
        )
    kit = ek._eventkit()
    status = int(kit.EKEventStore.authorizationStatusForEntityType_(entity))
    store = kit.EKEventStore.alloc().init()
    if status == 0:
        _request(store, entity)
        status = int(kit.EKEventStore.authorizationStatusForEntityType_(entity))
    if status in _GRANTED or (write_only_ok and status == _WRITE_ONLY):
        return store
    what = "Reminders" if entity == _REMINDERS else "Calendars"
    state = {0: "was never asked", 1: "is restricted", 2: "was denied",
             4: "is add-only"}.get(status, f"has status {status}")
    raise ActionNotPerformed(
        f"Nothing was added: {what} access for SHIELD {state}. On the Mac, "
        f"open System Settings > Privacy & Security > {what} and set the "
        f"entry for SHIELD's Python (or Terminal) to Full Access, then "
        f"restart SHIELD and approve again."
    )


def _request(store: Any, entity: int) -> None:
    import threading

    done = threading.Event()
    method = (
        "requestFullAccessToRemindersWithCompletion_"
        if entity == _REMINDERS
        else "requestFullAccessToEventsWithCompletion_"
    )
    getattr(store, method)(lambda granted, error: done.set())
    done.wait(60)


def _nsdate(value: datetime) -> Any:
    import Foundation  # type: ignore[import-not-found]

    return Foundation.NSDate.dateWithTimeIntervalSince1970_(value.timestamp())


def _calendar_named(store: Any, name: str, entity: int) -> Optional[Any]:
    if not name:
        return None
    for calendar in store.calendarsForEntityType_(entity) or []:
        if str(calendar.title()).casefold() == name.casefold():
            return calendar
    raise ActionNotPerformed(f"No calendar or list named {name!r}.")


def _save_event(store: Any, event: Any) -> None:
    result = store.saveEvent_span_commit_error_(event, _THIS_EVENT, True, None)
    ok, error = result if isinstance(result, tuple) else (result, None)
    if not ok:
        raise ActionNotPerformed(f"Calendar refused the change: {error}")


def _text(obj: Any, method: str) -> str:
    try:
        value = getattr(obj, method)()
    except Exception:  # noqa: BLE001
        return ""
    return "" if value is None else str(value)


def describe_calendar(calendar: Any) -> Dict[str, Any]:
    """Name, account and whether it stays on this Mac, for a calendar."""
    if isinstance(calendar, str):
        return {"title": calendar, "account": "", "mac_only": False}
    source = None
    try:
        source = calendar.source()
    except Exception:  # noqa: BLE001
        pass
    kind = None
    if source is not None:
        try:
            kind = int(source.sourceType())
        except Exception:  # noqa: BLE001
            kind = None
    return {
        "title": _text(calendar, "title"),
        "account": _text(source, "title") if source is not None else "",
        "mac_only": kind == _LOCAL_SOURCE,
    }


def _configured_calendar() -> str:
    try:
        from shield.core.config import load_config

        return str(load_config().calendar.default_calendar or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def _confirm_saved(store: Any, event: Any) -> None:
    """Read the event back so "added" means it is really in Calendar."""
    finder = getattr(store, "eventWithIdentifier_", None)
    ident = _text(event, "eventIdentifier")
    if finder is None or not ident:
        return
    try:
        found = finder(ident)
    except Exception:  # noqa: BLE001
        return
    if found is None:
        raise ActionNotPerformed(
            "Calendar accepted the event but it could not be found afterwards. "
            "Run `shield calendar doctor` on the Mac to check access."
        )


def create_event(payload: Dict[str, Any]) -> str:
    named = (payload.get("calendar") or "").strip()
    chosen = named or _configured_calendar()
    store = _store(_EVENTS, write_only_ok=not chosen)
    kit = ek._eventkit()
    start = datetime.fromisoformat(payload["start"])
    end = datetime.fromisoformat(payload["end"])
    event = kit.EKEvent.eventWithEventStore_(store)
    event.setTitle_(payload["title"])
    event.setStartDate_(_nsdate(start))
    event.setEndDate_(_nsdate(end))
    event.setAllDay_(bool(payload.get("all_day")))
    if payload.get("location"):
        event.setLocation_(payload["location"])
    if payload.get("notes"):
        event.setNotes_(payload["notes"])
    calendar = _calendar_named(store, chosen, _EVENTS)
    calendar = calendar or store.defaultCalendarForNewEvents()
    if calendar is None:
        raise ActionNotPerformed(
            "Nothing was added: this Mac has no default calendar for new events. "
            "Set one in Calendar > Settings > General, or run "
            "`shield config set calendar.default_calendar <name>`."
        )
    event.setCalendar_(calendar)
    _save_event(store, event)
    _confirm_saved(store, event)
    when = (
        start.strftime("%a %b %-d")
        if payload.get("all_day")
        else start.strftime("%a %b %-d, %-I:%M %p")
    )
    where = describe_calendar(calendar)
    place = f" to your {where['title']} calendar" if where["title"] else ""
    if where["account"] and where["account"] != where["title"]:
        place += f" ({where['account']})"
    text = f"Added '{payload['title']}' on {when}{place}."
    if where["mac_only"]:
        text += (
            " That calendar is only on this Mac, so it won't show on your "
            "phone. Pick a synced one: shield calendar doctor lists them."
        )
    return text


def _find_occurrence(store: Any, uid: str, start: datetime) -> Any:
    predicate = store.predicateForEventsWithStartDate_endDate_calendars_(
        _nsdate(start - timedelta(minutes=1)), _nsdate(start + timedelta(days=1)), None
    )
    for event in store.eventsMatchingPredicate_(predicate) or []:
        if str(event.eventIdentifier()) == uid:
            return event
    raise ActionNotPerformed("That event no longer exists or has moved.")


def update_event(payload: Dict[str, Any]) -> str:
    store = _store(_EVENTS)
    target = payload["target"]
    event = _find_occurrence(
        store, target["uid"], datetime.fromisoformat(target["start"])
    )
    changes = payload["changes"]
    if "title" in changes:
        event.setTitle_(changes["title"])
    if "start" in changes:
        event.setStartDate_(_nsdate(datetime.fromisoformat(changes["start"])))
    if "end" in changes:
        event.setEndDate_(_nsdate(datetime.fromisoformat(changes["end"])))
    if "location" in changes:
        event.setLocation_(changes["location"])
    if "notes" in changes:
        event.setNotes_(changes["notes"])
    _save_event(store, event)
    return f"Updated '{changes.get('title', target.get('title', 'event'))}'."


def create_reminder(payload: Dict[str, Any]) -> str:
    store = _store(_REMINDERS)
    kit = ek._eventkit()
    reminder = kit.EKReminder.reminderWithEventStore_(store)
    reminder.setTitle_(payload["title"])
    if payload.get("notes"):
        reminder.setNotes_(payload["notes"])
    calendar = _calendar_named(store, payload.get("list") or "", _REMINDERS)
    reminder.setCalendar_(calendar or store.defaultCalendarForNewReminders())
    due_text = ""
    if payload.get("due"):
        import Foundation  # type: ignore[import-not-found]

        due = datetime.fromisoformat(payload["due"])
        components = Foundation.NSDateComponents.alloc().init()
        for setter, value in (
            ("setYear_", due.year),
            ("setMonth_", due.month),
            ("setDay_", due.day),
            ("setHour_", due.hour),
            ("setMinute_", due.minute),
        ):
            getattr(components, setter)(value)
        reminder.setDueDateComponents_(components)
        reminder.addAlarm_(kit.EKAlarm.alarmWithAbsoluteDate_(_nsdate(due)))
        due_text = f" for {due.strftime('%a %b %-d, %-I:%M %p')}"
    result = store.saveReminder_commit_error_(reminder, True, None)
    ok, error = result if isinstance(result, tuple) else (result, None)
    if not ok:
        raise ActionNotPerformed(f"Reminders refused it: {error}")
    return f"Reminder '{payload['title']}' added{due_text}."
