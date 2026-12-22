# ruff: noqa: E501
"""What gets a notification: an action waiting for approval, the morning
briefing (ready or failed), and an answer Siri couldn't wait for. Never
raises; never blocks answering."""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

#: Seconds to wait before announcing an approval. An action approved at
#: once (e.g. auto-approved reminders) then needs no notification.
APPROVAL_DELAY = 4.0


def _settings():
    try:
        from shield.core.config import load_config

        return load_config().notifications
    except Exception:  # noqa: BLE001
        return None


def send_all(message: Dict[str, Any], *, topic: str = "", urgency: str = "normal") -> List[Dict[str, Any]]:
    """Send *message* to every device. Returns one result per device."""
    from shield.push import devices
    from shield.push.webpush import PushError, send

    targets = devices.devices()
    if not targets:
        return []
    # What a locked phone may show: masked or hidden by the labels of the
    # people and values it mentions (vocabulary.toml [labels]).
    from shield.ontology.labels import for_lock_screen

    message = dict(message)
    message["title"], message["body"] = for_lock_screen(str(message.get("title", "")), str(message.get("body", "")))
    settings = _settings()
    subject = str(getattr(settings, "contact", "") or "mailto:shield@example.com")
    try:
        key = devices.signing_key()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Notifications unavailable: %s", exc)
        return [{"device": d["id"], "ok": False, "error": str(exc)} for d in targets]
    results = []
    for device in targets:
        try:
            status, reason = send(device, message, key, subject=subject, topic=topic, urgency=urgency)
        except PushError as exc:
            status, reason = 0, str(exc)
        ok = 200 <= status < 300
        if status in (404, 410):
            devices.remove(device["id"])  # turned off on that device
            reason = "This device turned notifications off; removed."
        elif ok:
            devices.mark(device["id"])
        else:
            devices.mark(device["id"], error=f"{status} {reason}".strip())
        results.append({"device": device["id"], "name": device.get("name", ""), "ok": ok, "status": status, "error": "" if ok else reason})
    return results


def _wanted(topic: str) -> Optional[Any]:
    settings = _settings()
    if settings is None or not getattr(settings, "enabled", True):
        return None
    if not getattr(settings, topic, True):
        return None
    return settings


def _in_background(fn, *args) -> None:
    def run():
        try:
            fn(*args)
        except Exception:  # noqa: BLE001
            logger.exception("Notification failed")

    threading.Thread(target=run, name="shield-notify", daemon=False).start()


# -- approvals -----------------------------------------------------------------


def approval_waiting(action: Any) -> None:
    """Called when a new proposal is stored."""
    from shield.push import devices

    if not devices.devices() or _wanted("approvals") is None:
        return
    _in_background(_announce_approval, action.id, APPROVAL_DELAY)


def approval_message(action: Any, details: bool) -> Dict[str, Any]:
    body = f"{action.label}: {action.summary}" if details else "Something is waiting for your approval."
    return {
        "title": "Waiting for your approval",
        "body": body[:240],
        "url": "/actions",
        "tag": f"action-{action.id}",
    }


def _announce_approval(action_id: str, delay: float) -> None:
    time.sleep(delay)
    from shield.actions.store import PENDING, get_store

    action = get_store().get(action_id)
    settings = _wanted("approvals")
    if action is None or action.status != PENDING or settings is None:
        return
    send_all(approval_message(action, bool(getattr(settings, "details", True))), topic="approvals", urgency="high")


# -- the briefing ---------------------------------------------------------------


def briefing_message(status: Dict[str, Any], details: bool) -> Dict[str, Any]:
    if status.get("ok"):
        minutes = round((status.get("estimated_seconds") or 0) / 60)
        length = f" (about {minutes} min)" if minutes else ""
        from shield.agents.briefing_builder import greeting

        try:
            now = datetime.fromisoformat(str(status.get("finished")))
        except ValueError:
            now = datetime.now()
        kind = "morning briefing" if greeting(now) == "Good morning" else "briefing"
        body = f"Your {kind} is ready{length}. Tap to listen."
        return {"title": greeting(now), "body": body, "url": "/briefing", "tag": "briefing"}
    problem = ""
    if details and status.get("problems"):
        problem = " " + str(status["problems"][0])[:140].rstrip(".") + "."
    return {
        "title": "Briefing didn't finish",
        "body": f"The morning briefing couldn't be made.{problem} Tap to try again.",
        "url": "/briefing",
        "tag": "briefing",
    }


def briefing_finished(status: Dict[str, Any]) -> None:
    """Called by `shield briefing run` once it has finished (sends at once:
    the command exits right after)."""
    try:
        from shield.push import devices

        settings = _wanted("briefing")
        if settings is None or not devices.devices():
            return
        send_all(briefing_message(status, bool(getattr(settings, "details", True))), topic="briefing")
    except Exception:  # noqa: BLE001
        logger.exception("Briefing notification failed")


# -- an answer Siri couldn't wait for ---------------------------------------------


def answer_message(question: str, answer: str, details: bool) -> Dict[str, Any]:
    if not details:
        return {"title": "Sam", "body": "Your answer is ready. Tap to open SHIELD.", "url": "/", "tag": "answer"}
    return {
        "title": f"Sam: {question[:60]}",
        "body": answer[:900],
        "url": "/",
        "tag": "answer",
    }


def answer_ready(question: str, answer: str) -> None:
    """Send the answer to a question asked through Siri that took too long."""
    try:
        from shield.push import devices

        settings = _settings()
        if settings is None or not getattr(settings, "enabled", True) or not devices.devices():
            return
        message = answer_message(question, answer, bool(getattr(settings, "details", True)))
        _in_background(lambda: send_all(message, topic="answer"))
    except Exception:  # noqa: BLE001
        logger.exception("Answer notification failed")
