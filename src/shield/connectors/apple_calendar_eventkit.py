"""Read Calendar through Apple's EventKit framework (macOS 14 and later).

macOS 14 moved Calendar's data out of ``~/Library/Calendars/Calendar Cache``
and changed its format, so the SQLite reader no longer sees events there.
EventKit is Apple's supported API: it covers every calendar account and
expands repeating events itself. It needs ``pyobjc-framework-EventKit`` and
one-time Calendar permission (System Settings > Privacy & Security >
Calendars) for the app running SHIELD; ``shield calendar doctor`` requests it.
"""

from __future__ import annotations

import platform
import sys
import threading
from datetime import datetime, time, timedelta, timezone
from typing import Any, List, Optional
from zoneinfo import ZoneInfo

from shield.connectors._stubs import Document

_FULL_ACCESS = 3  # EKAuthorizationStatusFullAccess (macOS 14+)
_AUTHORIZED_LEGACY = 3  # EKAuthorizationStatusAuthorized (older SDKs)
_NOT_DETERMINED = 0
_STATUS_NAMES = {
    0: "not determined",
    1: "restricted",
    2: "denied",
    3: "granted",
    4: "write-only",
}


def macos_major() -> int:
    if sys.platform != "darwin":
        return 0
    try:
        return int(platform.mac_ver()[0].split(".")[0] or 0)
    except ValueError:
        return 0


def _eventkit() -> Any:
    import EventKit  # type: ignore[import-not-found]

    return EventKit


def available() -> bool:
    """EventKit can be imported (macOS with pyobjc-framework-EventKit)."""
    if sys.platform != "darwin":
        return False
    try:
        _eventkit()
        return True
    except Exception:  # noqa: BLE001
        return False


def authorization_status() -> str:
    ek = _eventkit()
    status = int(
        ek.EKEventStore.authorizationStatusForEntityType_(ek.EKEntityTypeEvent)
    )
    return _STATUS_NAMES.get(status, str(status))


def request_access(timeout: float = 60.0) -> bool:
    """Ask for full Calendar access (shows the macOS prompt once)."""
    ek = _eventkit()
    store = ek.EKEventStore.alloc().init()
    done = threading.Event()
    result = {"granted": False}

    def handler(granted, error):  # noqa: ANN001
        result["granted"] = bool(granted)
        done.set()

    if hasattr(store, "requestFullAccessToEventsWithCompletion_"):
        store.requestFullAccessToEventsWithCompletion_(handler)
    else:
        store.requestAccessToEntityType_completion_(ek.EKEntityTypeEvent, handler)
    done.wait(timeout)
    return result["granted"]


def _local_dt(nsdate: Any, tz: ZoneInfo) -> datetime:
    return datetime.fromtimestamp(
        float(nsdate.timeIntervalSince1970()), timezone.utc
    ).astimezone(tz)


def fetch_events(
    window_start: datetime, window_end: datetime, tz: ZoneInfo
) -> List[Document]:
    """Occurrences starting in [window_start, window_end), as Documents."""
    ek = _eventkit()
    import Foundation  # type: ignore[import-not-found]

    status = int(
        ek.EKEventStore.authorizationStatusForEntityType_(ek.EKEntityTypeEvent)
    )
    if status == _NOT_DETERMINED:
        request_access()
        status = int(
            ek.EKEventStore.authorizationStatusForEntityType_(ek.EKEntityTypeEvent)
        )
    if status not in (_FULL_ACCESS, _AUTHORIZED_LEGACY):
        raise PermissionError(
            "Calendar access is not granted. Run `shield calendar doctor`, or allow "
            "it in System Settings > Privacy & Security > Calendars."
        )

    store = ek.EKEventStore.alloc().init()
    start = Foundation.NSDate.dateWithTimeIntervalSince1970_(window_start.timestamp())
    end = Foundation.NSDate.dateWithTimeIntervalSince1970_(window_end.timestamp())
    predicate = store.predicateForEventsWithStartDate_endDate_calendars_(
        start, end, None
    )
    documents = [
        _document(event, tz)
        for event in store.eventsMatchingPredicate_(predicate) or []
    ]
    documents.sort(key=lambda doc: str(doc.metadata.get("start", "")))
    return documents


def _document(event: Any, tz: ZoneInfo) -> Document:
    all_day = bool(event.isAllDay())
    start = _local_dt(event.startDate(), tz)
    end = _local_dt(event.endDate(), tz) if event.endDate() is not None else start
    if all_day:
        # EventKit ends all-day events at 23:59:59 of the last day; use the
        # exclusive next-midnight convention of the SQLite reader.
        start_value = start.date().isoformat()
        end_value = (end.date() + timedelta(days=1)).isoformat()
        timestamp = datetime.combine(start.date(), time.min, tzinfo=timezone.utc)
        start_text = start.strftime("%A, %B %-d %Y (all day)")
    else:
        start_value, end_value = start.isoformat(), end.isoformat()
        timestamp = start
        start_text = start.strftime("%A, %B %-d at %-I:%M %p %Z")

    title = str(event.title() or "Untitled event").strip()
    calendar = event.calendar()
    calendar_title = str(calendar.title()) if calendar is not None else "Calendar"
    location = str(event.location() or "").strip()
    notes = str(event.notes() or "").strip()
    uid = str(event.eventIdentifier() or event.calendarItemIdentifier() or title)
    event_tz = event.timeZone()

    parts = [title, start_text, f"Calendar: {calendar_title}"]
    if location:
        parts.append(f"Location: {location}")
    if notes:
        parts.append(f"Notes: {notes}")
    return Document(
        doc_id=f"apple_calendar:{uid}:{start_value.replace(':', '-')}",
        source="apple_calendar",
        doc_type="calendar_event",
        title=title,
        content="\n".join(parts),
        timestamp=timestamp,
        metadata={
            "start": start_value,
            "end": end_value,
            "calendar": calendar_title,
            "all_day": all_day,
            "location": location,
            "has_attendees": bool(event.hasAttendees()),
            "event_timezone": str(event_tz.name()) if event_tz is not None else "",
            # EventKit identifier, used to change this event after approval.
            "uid": uid,
        },
    )


def should_use(backend: str = "auto") -> bool:
    if backend == "eventkit":
        return True
    if backend == "sqlite":
        return False
    return macos_major() >= 14 and available()


def describe() -> Optional[str]:
    """Short status line for diagnostics."""
    if not available():
        return "EventKit not available (install pyobjc-framework-EventKit on macOS)."
    return f"EventKit available; Calendar permission: {authorization_status()}."
