# ruff: noqa: E501
"""Shared lists over HTTP, live.

    GET    /api/lists                 everything, with the change number
    GET    /api/lists/stream?since=N  Server-Sent Events: each change as it
                                      happens (from any phone, the Mac, the
                                      CLI or Sam), with catch-up after N
    GET    /api/lists/changes?since=N the same, once (for polling clients)
    POST   /api/lists                 {name}: a new list
    DELETE /api/lists/{name}
    POST   /api/lists/items           {list, text}: "milk, eggs" adds two
    PATCH  /api/lists/items/{id}      {done?, text?, list?, version?}
    DELETE /api/lists/items/{id}
    POST   /api/lists/clear           {list?, done_only}
    POST   /api/quick                 {text}: the phone shortcut ("add milk
                                      to Costco", "what do I need from
                                      Costco?"); answers in a sentence

Behind the API key, or the lists key that opens these paths only.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api", tags=["lists"])

POLL_SECONDS = 0.5
HEARTBEAT_SECONDS = 15.0


def _store():
    from shield.lists import get_store

    return get_store()


def _actor(request: Request) -> str:
    from shield.lists.access import actor_from_headers

    return actor_from_headers(request.headers.get)


def _lists_only(request: Request) -> bool:
    return bool(getattr(request.state, "lists_only", False))


def _refused(exc: Exception) -> HTTPException:
    from shield.lists.store import Conflict

    return HTTPException(status_code=409 if isinstance(exc, Conflict) else 422, detail=str(exc))


class NewList(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)


class NewItems(BaseModel):
    list: str = Field(default="", max_length=60)
    text: str = Field(default="", max_length=2000)
    items: List[str] = Field(default_factory=lambda: [], max_length=100)


class EditItem(BaseModel):
    done: Optional[bool] = None
    text: Optional[str] = Field(default=None, max_length=200)
    list: Optional[str] = Field(default=None, max_length=60)
    version: Optional[int] = None


class Clear(BaseModel):
    list: str = Field(default="", max_length=60)
    done_only: bool = True


class Quick(BaseModel):
    text: str = Field(..., min_length=1, max_length=300)
    # Hand what isn't instant to the full assistant (your own API key only).
    # Older shortcuts that leave this out get the full answer too; send
    # false to keep a shortcut instant-only.
    full: bool = True


#: How long Siri waits for the assistant before Sam says it'll send the
#: answer as a notification (Shortcuts gives up on slow requests).
QUICK_WAIT_SECONDS = 20.0
#: With no device set up for notifications there's nowhere to send a late
#: answer, so wait longer.
QUICK_WAIT_NO_PUSH_SECONDS = 50.0

_STOP = re.compile(
    r"^(?:ok(?:ay)?[,.]?\s+)?(?:thanks?(?: you)?[,.]?\s+)?(?:stop|goodbye|bye|that'?s all|that is all|"
    r"nothing|no(?:pe)?|no thanks?|i'?m done|done|end|cancel|never ?mind)[.!]?$",
    re.I,
)


def _list_name(spoken: str) -> str:
    from shield.lists import names

    spoken = (spoken or "").strip()
    if not spoken:
        return names.settings().default_list or "Groceries"
    found = names.resolve(spoken, _store().list_names())
    if found:
        return found
    if found == "":
        return names.settings().default_list or "Groceries"
    return names.display(spoken)


@router.get("/lists")
async def get_lists(request: Request) -> Dict[str, Any]:
    from shield.lists.access import actor_from_headers

    data = await run_in_threadpool(_store().snapshot)
    return {**data, "you": actor_from_headers(request.headers.get), "lists_only": _lists_only(request)}


@router.get("/lists/changes")
async def get_changes(since: int = 0) -> Dict[str, Any]:
    return await run_in_threadpool(_store().changes_since, since)


@router.get("/lists/stream")
async def stream(request: Request, since: int = -1) -> StreamingResponse:
    store = _store()

    def event(name: str, data: Any) -> str:
        return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

    async def gen():
        last = since
        if last < 0:
            snap = await run_in_threadpool(store.snapshot)
            last = snap["seq"]
            yield event("snapshot", snap)
        quiet = 0.0
        while not await request.is_disconnected():
            head = await run_in_threadpool(store.head)
            if head != last:
                batch = await run_in_threadpool(store.changes_since, last)
                if batch["reset"]:
                    snap = await run_in_threadpool(store.snapshot)
                    last = snap["seq"]
                    yield event("snapshot", snap)
                else:
                    for change in batch["changes"]:
                        yield event("change", change)
                    last = batch["seq"]
                quiet = 0.0
                continue
            await asyncio.sleep(POLL_SECONDS)
            quiet += POLL_SECONDS
            if quiet >= HEARTBEAT_SECONDS:
                quiet = 0.0
                yield ": still here\n\n"

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.post("/lists")
async def create_list(body: NewList) -> Dict[str, Any]:
    from shield.lists.store import ListRefused

    try:
        return await run_in_threadpool(_store().create_list, body.name)
    except ListRefused as exc:
        raise _refused(exc) from exc


@router.delete("/lists/{name}")
async def delete_list(name: str, request: Request) -> Dict[str, Any]:
    from shield.lists.store import ListRefused

    try:
        await run_in_threadpool(_store().delete_list, name, _actor(request))
    except ListRefused as exc:
        raise _refused(exc) from exc
    return {"deleted": name}


@router.post("/lists/items")
async def add_items(body: NewItems, request: Request) -> Dict[str, Any]:
    from shield.lists.commands import split_items
    from shield.lists.store import ListRefused

    texts = [t for t in body.items if t.strip()] or split_items(body.text)
    if not texts:
        raise HTTPException(status_code=422, detail="Nothing to add.")
    name = _list_name(body.list)
    try:
        added, already = await run_in_threadpool(_store().add, name, texts, _actor(request))
    except ListRefused as exc:
        raise _refused(exc) from exc
    return {"list": name, "added": [i.to_dict() for i in added], "already": [i.to_dict() for i in already]}


@router.patch("/lists/items/{item_id}")
async def edit_item(item_id: int, body: EditItem, request: Request) -> Dict[str, Any]:
    from shield.lists.store import ListRefused

    store, actor = _store(), _actor(request)

    def apply():
        item = None
        if body.text is not None:
            item = store.edit(item_id, body.text, actor, body.version)
        if body.list is not None:
            item = store.move(item_id, _list_name(body.list), actor)
        if body.done is not None:
            item = store.set_done(item_id, body.done, actor)
        return item or store.get(item_id)

    try:
        item = await run_in_threadpool(apply)
    except ListRefused as exc:
        raise _refused(exc) from exc
    if item is None:
        raise HTTPException(status_code=404, detail="No such item.")
    return item.to_dict()


@router.delete("/lists/items/{item_id}")
async def delete_item(item_id: int, request: Request) -> Dict[str, Any]:
    from shield.lists.store import ListRefused

    try:
        item = await run_in_threadpool(_store().delete, item_id, _actor(request))
    except ListRefused as exc:
        raise _refused(exc) from exc
    return {"deleted": item.id}


@router.post("/lists/clear")
async def clear(body: Clear, request: Request) -> Dict[str, Any]:
    name = _list_name(body.list) if body.list.strip() else None
    count = await run_in_threadpool(lambda: _store().clear(name, _actor(request), done_only=body.done_only))
    return {"cleared": count}


@router.post("/quick")
async def quick(body: Quick, request: Request) -> Dict[str, Any]:
    """One sentence in, one sentence out: for Siri, Shortcuts and widgets.

    List commands always work. With the full API key, notes ("note: ..."),
    reminders and other instant answers work too, and anything else goes to
    the full assistant: answered within QUICK_WAIT_SECONDS, or sent to your
    phone as a notification when it's ready. "Stop" / "that's all" returns
    ``end: true`` so a looping Shortcut knows to finish.
    """
    import time

    from shield.agents.addressing import strip_address
    from shield.lists.commands import handle

    text = strip_address(body.text).strip() or body.text.strip()
    actor = _actor(request)
    route = await run_in_threadpool(_route, text)
    started = time.monotonic()

    def done(answered_by: str) -> None:
        _trace(text, route, answered_by, started)

    if _STOP.match(text.strip()):
        # The Siri loop ends here ("Sam, that's all").
        done("not handled")
        return {"text": "Okay.", "kind": "stop", "handled": True, "end": True, "heard": text}

    reply = await run_in_threadpool(lambda: handle(text, actor=actor))
    if reply is not None:
        done(f"fast_path:lists.{reply.kind}")
        return {"text": reply.text, "kind": reply.kind, "handled": True, "heard": text}
    if not _lists_only(request):
        answer = await run_in_threadpool(_instant_answer, text)
        if answer is not None:
            done("fast_path:answer")
            return {"text": answer, "kind": "answer", "handled": True}
        agent = getattr(request.app.state, "agent", None)
        if body.full and agent is not None:
            spoken = await _ask_assistant(agent, text, route, started)
            return {"text": spoken, "kind": "answer", "handled": True, "heard": text}
    done("not handled")
    if _lists_only(request):
        hint = (
            f'I heard: "{text}". I can do lists from here, like "add milk to '
            'Costco" or "what do I need from Costco?".'
        )
    else:
        hint = (
            f'I heard: "{text}". From here I can do lists, events like "add '
            'dentist on Friday at 3pm", reminders and notes. For anything '
            "else, ask me in the SHIELD app."
        )
    return {"text": hint, "kind": "unknown", "handled": False, "heard": text}


async def _ask_assistant(agent, text: str, route, started: float) -> str:  # noqa: ANN001
    """The full assistant, for Siri: wait a while, else answer by notification.

    The answer is worked out in its own thread. If Siri has stopped waiting
    by the time it's ready, that thread sends it to your phone itself.
    """
    import threading

    from shield.push import devices
    from shield.server.assistant_routes import spoken_text

    can_push = bool(devices.devices())
    lock = threading.Lock()
    finished = threading.Event()
    state: Dict[str, Any] = {"late": False, "answer": "", "error": None}

    def run() -> None:
        try:
            result = agent.run(text)
            state["answer"] = spoken_text((getattr(result, "content", "") or "").strip())
            _trace(text, route, "model", started, model=str(getattr(agent, "_model", "") or ""))
        except Exception as exc:  # noqa: BLE001
            state["error"] = exc
        with lock:
            finished.set()
            late = state["late"]
        if late:
            from shield.push.notify import answer_ready

            if state["error"] is not None:
                answer_ready(text, f"I couldn't answer that: {state['error']}")
            else:
                answer_ready(text, state["answer"] or "I don't have an answer for that.")

    threading.Thread(target=run, name="shield-siri-answer", daemon=True).start()
    wait = QUICK_WAIT_SECONDS if can_push else QUICK_WAIT_NO_PUSH_SECONDS
    await run_in_threadpool(finished.wait, wait)
    with lock:
        if not finished.is_set():
            state["late"] = can_push
            if can_push:
                return "That needs a little longer. I'll send the answer to your phone."
            return "That's taking a while. Ask me again in the SHIELD app in a minute."
    if state["error"] is not None:
        return f"Sorry, that didn't work: {state['error']}"
    return state["answer"] or "I don't have an answer for that."


def _route(text: str):  # noqa: ANN202
    try:
        from shield.router import classify

        return classify(text)
    except Exception:  # noqa: BLE001
        return None


def _trace(text: str, route, answered_by: str, started: float, model: str = "") -> None:  # noqa: ANN001
    import time

    from shield.router import trace

    trace.record(
        source="shortcut",
        text=text,
        route=route,
        answered_by=answered_by,
        ms=(time.monotonic() - started) * 1000,
        model=model,
    )


def _instant_answer(text: str) -> Optional[str]:
    import re

    from shield.actions import context
    from shield.agents import fast_path
    from shield.tools.personal_data import today_local

    token = context.start_turn(text, "shortcut")
    try:
        found = fast_path.answer(text, today=today_local())
    except Exception:  # noqa: BLE001 - a shortcut gets a sentence, never a trace
        return None
    finally:
        context.end_turn(token)
    if found is None:
        return None
    # Source ids like [e1a2b3c4] mean nothing when spoken by Siri.
    return re.sub(r"\s*\[[a-z]{1,3}[0-9a-f]{2,}(?:,\s*[a-z]{1,3}[0-9a-f]{2,})*\]", "", found.text).strip()
