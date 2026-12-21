"""Run an approved action. Called only by ActionStore.approve."""

from __future__ import annotations

from shield.actions.store import Action, ActionNotPerformed


def execute(action: Action) -> str:
    from shield.actions import calendar_exec, mail_exec

    if action.kind == "email_draft":
        return mail_exec.compose(action.payload, "draft")
    if action.kind == "email_send":
        return mail_exec.compose(action.payload, "send")
    if action.kind == "calendar_create":
        return calendar_exec.create_event(action.payload)
    if action.kind == "calendar_update":
        return calendar_exec.update_event(action.payload)
    if action.kind == "reminder_create":
        return calendar_exec.create_reminder(action.payload)
    if action.kind == "about_change":
        from shield.ontology import changes

        return changes.apply(action.payload)
    raise ActionNotPerformed(f"Unknown action type {action.kind!r}.")
