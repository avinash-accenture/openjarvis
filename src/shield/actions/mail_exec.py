# ruff: noqa: E501  (AppleScript lines)
"""Create drafts and send email through Apple Mail (AppleScript).

Values are passed to ``osascript`` as arguments, never pasted into the
script text, so nothing in a subject or body can change what the script
does. The first run asks for permission to control Mail (System Settings >
Privacy & Security > Automation).
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from typing import Any, Dict

from shield.actions.store import ActionNotPerformed

_SCRIPT = r"""
on run argv
    set theMode to item 1 of argv
    set theSubject to item 2 of argv
    set theBody to item 3 of argv
    set theSender to item 4 of argv
    set toList to paragraphs of (item 5 of argv)
    set ccList to paragraphs of (item 6 of argv)
    tell application "Mail"
        set msg to make new outgoing message with properties {subject:theSubject, content:theBody, visible:(theMode is "draft")}
        if theSender is not "" then set sender of msg to theSender
        tell msg
            repeat with anAddress in toList
                if (anAddress as text) is not "" then make new to recipient at end of to recipients with properties {address:(anAddress as text)}
            end repeat
            repeat with anAddress in ccList
                if (anAddress as text) is not "" then make new cc recipient at end of cc recipients with properties {address:(anAddress as text)}
            end repeat
        end tell
        if theMode is "send" then
            send msg
            return "sent"
        end if
        activate
        return "draft"
    end tell
end run
"""


def compose(payload: Dict[str, Any], mode: str, timeout: float = 60.0) -> str:
    """Open a draft (mode "draft") or send (mode "send") an email."""
    if sys.platform != "darwin":
        raise ActionNotPerformed("Email actions need Apple Mail on macOS.")
    osascript = shutil.which("osascript")
    if not osascript:
        raise ActionNotPerformed("macOS 'osascript' was not found.")
    to = [str(a) for a in payload.get("to") or []]
    if not to:
        raise ActionNotPerformed("The email has no recipient.")
    args = [
        mode,
        str(payload.get("subject") or ""),
        str(payload.get("body") or ""),
        str(payload.get("from") or ""),
        "\n".join(to),
        "\n".join(str(a) for a in payload.get("cc") or []),
    ]
    try:
        completed = subprocess.run(
            [osascript, "-", *args],
            input=_SCRIPT,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        # Mail may have sent it before the timeout: not safe to retry blindly.
        raise RuntimeError("Mail did not answer in time") from exc
    if completed.returncode != 0:
        message = completed.stderr.strip() or "Mail reported an error."
        if "-1743" in message or "Not authorized" in message:
            message = (
                "SHIELD is not allowed to control Mail. Allow it in System "
                "Settings > Privacy & Security > Automation, then try again."
            )
        # AppleScript stops at the failing line, before `send`.
        raise ActionNotPerformed(message)
    recipients = ", ".join(to)
    if mode == "send":
        return f"Sent to {recipients}."
    return f"Draft to {recipients} opened in Mail."
