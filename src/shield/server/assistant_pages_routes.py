# ruff: noqa: E501
"""Notes and the briefing page: list, add, edit, delete notes; briefing
status, run now and schedule time. Behind the API key like every /api route.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api", tags=["assistants"])


class NewNote(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)


class EditNote(BaseModel):
    text: Optional[str] = Field(default=None, max_length=4000)
    pinned: Optional[bool] = None


def _notes():
    from shield.notes import get_store

    return get_store()


@router.get("/notes")
async def list_notes(q: str = "") -> Dict[str, Any]:
    items = _notes().search(q, limit=50) if q.strip() else _notes().list()
    return {"notes": [n.to_dict() for n in items]}


@router.post("/notes")
async def add_note(body: NewNote) -> Dict[str, Any]:
    from shield.notes import NoteRefused

    try:
        return _notes().add(body.text, source="you", provenance={"channel": "app"}).to_dict()
    except NoteRefused as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.patch("/notes/{note_id}")
async def edit_note(note_id: int, body: EditNote) -> Dict[str, Any]:
    from shield.notes import NoteRefused

    try:
        note = _notes().get(note_id)
        if note is None:
            raise HTTPException(status_code=404, detail="No such note.")
        if body.text is not None:
            note = _notes().update(note_id, body.text)
        if body.pinned is not None:
            note = _notes().set_pinned(note_id, body.pinned)
    except NoteRefused as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return note.to_dict()


@router.delete("/notes/{note_id}")
async def delete_note(note_id: int) -> Dict[str, Any]:
    from shield.notes import NoteRefused

    try:
        _notes().delete(note_id)
    except NoteRefused as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"deleted": note_id}


# ---------------------------------------------------------------------------
# Briefing
# ---------------------------------------------------------------------------


def _shield_executable() -> str:
    found = shutil.which("shield") or str(Path(sys.executable).with_name("shield"))
    if not Path(found).exists():
        raise HTTPException(status_code=500, detail="Could not find the shield command.")
    return found


@router.get("/briefing")
async def briefing_status() -> Dict[str, Any]:
    from shield.cli.briefing_cmd import _scheduled_time, plist_path, read_status
    from shield.core.config import load_config

    config = load_config()
    hour, minute = _scheduled_time(config)
    return {
        "time": f"{hour:02d}:{minute:02d}",
        "timezone": config.digest.timezone,
        "scheduled": plist_path().exists(),
        "last": read_status() or None,
    }


@router.post("/briefing/run")
async def briefing_run() -> Dict[str, Any]:
    """Start a briefing in the background (it takes a few minutes)."""
    subprocess.Popen(  # noqa: S603 - our own command, fixed arguments
        [_shield_executable(), "briefing", "run", "--notify"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    return {"started": True}


class BriefingTime(BaseModel):
    time: str = Field(..., pattern=r"^\d{1,2}:\d{2}$")


@router.post("/briefing/schedule")
async def briefing_schedule(body: BriefingTime) -> Dict[str, Any]:
    hour, minute = (int(p) for p in body.time.split(":"))
    if not (0 <= hour < 24 and 0 <= minute < 60):
        raise HTTPException(status_code=422, detail="Use a time like 09:10.")
    shield = _shield_executable()
    cron = f"{minute} {hour} * * *"
    for args in (["config", "set", "digest.schedule", cron], ["briefing", "install-schedule"]):
        done = subprocess.run([shield, *args], capture_output=True, text=True, timeout=60)
        if done.returncode != 0:
            detail = re.sub(r"\s+", " ", (done.stderr or done.stdout).strip())[:200]
            raise HTTPException(status_code=500, detail=detail or "Could not save the time.")
    from shield.core.config import load_config

    load_config.cache_clear()
    return {"time": f"{hour:02d}:{minute:02d}"}
