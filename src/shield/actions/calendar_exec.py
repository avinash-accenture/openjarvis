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


def _store(entity: int) -> Any:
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
    if status not in _GRANTED:
        what = "Reminders" if entity == _REMINDERS else "Calendars"
        raise ActionNotPerformed(
            f"SHIELD does not have full access to {what}. Allow it in System "
            f"Settings > Privacy & Security > {what}."
        )
    return store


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


def create_event(payload: Dict[str, Any]) -> str:
    store = _store(_EVENTS)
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
    calendar = _calendar_named(store, payload.get("calendar") or "", _EVENTS)
    event.setCalendar_(calendar or store.defaultCalendarForNewEvents())
    _save_event(store, event)
    return f"Added '{payload['title']}' on {start.strftime('%a %b %-d, %-I:%M %p')}."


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
