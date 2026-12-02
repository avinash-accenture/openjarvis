# ruff: noqa: E501
"""``shield bench personal``: which local model suits SHIELD on this Mac?

Runs a few SHIELD-shaped tasks against each installed Ollama model and
checks the answers, so the recommendation balances speed with getting the
job right:

* a short factual answer (arithmetic),
* calling the calendar tool with the right date for "tomorrow",
* *not* calling a tool for a general request,
* summarising an email without inventing numbers.

Everything runs locally through Ollama. Results are saved under
``~/.shield/benchmarks/``.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional

import click
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from shield.core.types import Message, Role

CALENDAR_TOOL = {
    "type": "function",
    "function": {
        "name": "get_calendar_events",
        "description": "List calendar events between two dates (YYYY-MM-DD).",
        "parameters": {
            "type": "object",
            "properties": {
                "start_date": {"type": "string"},
                "end_date": {"type": "string"},
            },
            "required": ["start_date"],
        },
    },
}

EMAIL = (
    "Subject: Your auto policy renewal\n\nHi, your Allstate auto policy renews on "
    "January 3, 2027. Your new six-month premium is $812, up from $774. No "
    "action is needed if you pay by autopay. Questions? Call 1-800-555-0100."
)


@dataclass
class TaskResult:
    task: str
    seconds: float
    passed: bool
    detail: str = ""
    tokens_per_second: Optional[float] = None


@dataclass
class ModelResult:
    model: str
    load_seconds: float
    tasks: List[TaskResult] = field(default_factory=list)

    @property
    def passed(self) -> int:
        return sum(t.passed for t in self.tasks)

    @property
    def mean_seconds(self) -> float:
        return sum(t.seconds for t in self.tasks) / max(1, len(self.tasks))


def _tasks(today: date) -> List[Dict[str, Any]]:
    tomorrow = (today + timedelta(days=1)).isoformat()
    system = (
        f"You are a private assistant. Today is {today.isoformat()} "
        f"({today.strftime('%A')}); tomorrow is {tomorrow}. Use tools only for "
        "the user's own calendar. Answer briefly."
    )

    def text_has(*needles: str) -> Callable[[Dict], tuple]:
        def check(result: Dict) -> tuple:
            content = str(result.get("content") or "")
            ok = all(n.lower() in content.lower() for n in needles)
            return ok, content.strip()[:80]

        return check

    def calls_calendar(result: Dict) -> tuple:
        for call in result.get("tool_calls") or []:
            name = call.get("name") or call.get("function", {}).get("name")
            raw = call.get("arguments") or call.get("function", {}).get("arguments") or "{}"
            args = json.loads(raw) if isinstance(raw, str) else raw
            if name == "get_calendar_events":
                ok = str(args.get("start_date", "")).startswith(tomorrow)
                return ok, f"start_date={args.get('start_date')}"
        return False, "no tool call"

    def no_tool(result: Dict) -> tuple:
        calls = result.get("tool_calls") or []
        return (not calls and bool(result.get("content"))), (
            "answered directly" if not calls else "called a tool"
        )

    def grounded(result: Dict) -> tuple:
        content = str(result.get("content") or "")
        numbers = {n for n in __import__("re").findall(r"\$?\d[\d,]*", content)}
        allowed = {"$812", "812", "$774", "774", "3", "2027", "1", "800", "555", "0100", "6"}
        invented = [n for n in numbers if n.strip("$,") not in {a.strip("$") for a in allowed}]
        ok = "812" in content and not invented
        return ok, ("ok" if ok else f"missing $812 or invented {invented[:3]}")

    return [
        {
            "name": "Quick answer",
            "messages": [Message(role=Role.SYSTEM, content=system), Message(role=Role.USER, content="What is 17 times 23?")],
            "tools": None,
            "check": text_has("391"),
        },
        {
            "name": "Calendar tool",
            "messages": [Message(role=Role.SYSTEM, content=system), Message(role=Role.USER, content="What's on my calendar tomorrow?")],
            "tools": [CALENDAR_TOOL],
            "check": calls_calendar,
        },
        {
            "name": "No needless tool",
            "messages": [Message(role=Role.SYSTEM, content=system), Message(role=Role.USER, content="Write one sentence about autumn.")],
            "tools": [CALENDAR_TOOL],
            "check": no_tool,
        },
        {
            "name": "Email summary",
            "messages": [
                Message(role=Role.SYSTEM, content="Summarise the email in one sentence. Use only facts in it."),
                Message(role=Role.USER, content=EMAIL),
            ],
            "tools": None,
            "check": grounded,
        },
    ]


def run_model(engine: Any, model: str, today: date) -> ModelResult:
    started = time.monotonic()
    try:
        engine.generate([Message(role=Role.USER, content="Say OK.")], model=model, max_tokens=4, temperature=0)
    except Exception as exc:  # noqa: BLE001
        return ModelResult(model, time.monotonic() - started, [TaskResult("load", 0, False, str(exc)[:80])])
    result = ModelResult(model, time.monotonic() - started)
    for task in _tasks(today):
        kwargs: Dict[str, Any] = {"model": model, "max_tokens": 200, "temperature": 0}
        if task["tools"]:
            kwargs["tools"] = task["tools"]
        begin = time.monotonic()
        try:
            reply = engine.generate(task["messages"], **kwargs)
        except Exception as exc:  # noqa: BLE001
            result.tasks.append(TaskResult(task["name"], time.monotonic() - begin, False, str(exc)[:80]))
            continue
        seconds = time.monotonic() - begin
        passed, detail = task["check"](reply)
        tokens = (reply.get("usage") or {}).get("completion_tokens")
        result.tasks.append(
            TaskResult(task["name"], seconds, bool(passed), detail, (tokens / seconds) if tokens and seconds else None)
        )
    return result


def recommend(results: List[ModelResult]) -> Optional[ModelResult]:
    if not results:
        return None
    best = max(r.passed for r in results)
    candidates = [r for r in results if r.passed == best]
    return min(candidates, key=lambda r: r.mean_seconds)


@click.command("personal")
@click.option("--models", default="", help="Comma-separated models (default: all installed).")
def personal(models: str) -> None:
    """Time installed models on SHIELD's tasks and recommend one."""
    from shield.core.config import load_config
    from shield.core.paths import get_config_dir
    from shield.engine.ollama import OllamaEngine

    console = Console()
    config = load_config()
    engine = OllamaEngine(host=config.engine.ollama_host or None)
    names = [m.strip() for m in models.split(",") if m.strip()] or [
        m for m in engine.list_models() if "embed" not in m
    ]
    if not names:
        raise click.ClickException("No Ollama models installed. Try: ollama pull qwen3.5:4b")
    console.print(f"Benchmarking {len(names)} model(s). Each takes a minute or two on a CPU…")
    today = date.today()
    results = []
    for name in names:
        console.print(f"  {escape(name)}…")
        results.append(run_model(engine, name, today))

    table = Table(title="SHIELD on this Mac")
    table.add_column("Model")
    table.add_column("Load (s)", justify="right")
    for task in _tasks(today):
        table.add_column(task["name"], justify="center")
    table.add_column("Avg (s)", justify="right")
    table.add_column("Tok/s", justify="right")
    for r in results:
        cells = [f"{'✓' if t.passed else '✗'} {t.seconds:.1f}s" for t in r.tasks]
        speeds = [t.tokens_per_second for t in r.tasks if t.tokens_per_second]
        table.add_row(
            r.model,
            f"{r.load_seconds:.1f}",
            *cells,
            f"{r.mean_seconds:.1f}",
            f"{sum(speeds) / len(speeds):.1f}" if speeds else "-",
        )
    console.print(table)
    best = recommend(results)
    if best:
        console.print(
            f"\nRecommended: [bold]{escape(best.model)}[/bold] "
            f"({best.passed}/{len(best.tasks)} tasks right, {best.mean_seconds:.1f}s on average)."
            f"\nUse it with: shield config set intelligence.default_model {best.model}"
        )
    out_dir = get_config_dir() / "benchmarks"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"personal-{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps([asdict(r) for r in results], indent=2))
    console.print(f"[dim]Saved {path}[/dim]")
