"""The network gate: the only way out of the Mac for a SHIELD process.

SHIELD keeps your data on this Mac. This module makes that a property of
the process rather than of each feature: once installed, every outgoing
connection a SHIELD process makes is checked here, whichever library opens
it (httpx, urllib, requests, asyncio's default resolver).

* This machine, your local network and your Tailscale network are always
  allowed (localhost, private and Tailscale addresses, ``*.local``,
  ``*.ts.net``).
* Anything on the internet must be on the allowed list: the named
  destinations below (each with its purpose), plus hosts you add yourself
  with ``[security] egress_allow``.
* Everything else is refused before a connection is made, and recorded.

Every request that leaves for the internet, and every refusal, is written
to ``~/.shield/logs/egress.jsonl`` (``shield egress log``).

Modes (``[security] egress``): ``"enforce"`` (default) refuses and records;
``"log"`` only records what would be refused. Like the local-only switch,
the gate is one-way: once enforcing in a process it cannot be loosened in
that process.

What it cannot see: other programs (Ollama, Mail, Tailscale itself) and
native code that resolves names without Python (for example uvloop). A
per-app firewall such as LuLu covers those; see docs/personal/network.md.
"""

from __future__ import annotations

import contextlib
import ipaddress
import json
import os
import socket
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Tuple

__all__ = [
    "DESTINATIONS",
    "EgressBlocked",
    "Decision",
    "decide",
    "install",
    "install_from_config",
    "is_installed",
    "mode",
    "purpose",
    "read_log",
    "log_path",
]

#: Named destinations on the internet, with why SHIELD talks to them. A
#: leading dot means "this domain and its subdomains".
DESTINATIONS: Dict[str, Tuple[str, Tuple[str, ...]]] = {
    "weather": (
        "Forecasts: only a town name or its coordinates are sent",
        ("geocoding-api.open-meteo.com", "api.open-meteo.com"),
    ),
    "official sources": (
        "Public US and Canadian government pages and news feeds, to check travel "
        "rules: nothing about you is sent",
        (
            "www.ecfr.gov",
            "www.uscis.gov",
            "www.federalregister.gov",
            "www.canada.ca",
            "www.cbp.gov",
            "travel.state.gov",
        ),
    ),
    "flight prices": (
        "Prices for trips you watch (shield plan): airport codes, dates and the number "
        "of travellers are sent, no names; only after you add a key",
        ("serpapi.com",),
    ),
    "notifications": (
        "iPhone and browser notifications, encrypted end to end",
        (
            "web.push.apple.com",
            "fcm.googleapis.com",
            "updates.push.services.mozilla.com",
            ".notify.windows.com",
        ),
    ),
}

_LOCAL_SUFFIXES = (".local", ".localhost", ".ts.net", ".home.arpa")
_LOCAL_NAMES = {"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"}
_TAILSCALE_V4 = ipaddress.ip_network("100.64.0.0/10")
_TAILSCALE_V6 = ipaddress.ip_network("fd7a:115c:a1e0::/48")

_LOG_MAX_BYTES = 2 * 1024 * 1024

_lock = threading.Lock()
_state: Dict[str, Any] = {
    "installed": False,
    "mode": "off",
    "extra": (),  # hosts added in config
    "resolved": set(),  # public IPs returned for allowed names
    "real_getaddrinfo": None,
    "real_connect": None,
    "real_connect_ex": None,
}
_local = threading.local()


class EgressBlocked(socket.gaierror):
    """Raised instead of connecting to a host that isn't allowed.

    A ``socket.gaierror`` so that every library treats it as an ordinary
    network failure ("couldn't reach the host") rather than crashing.
    """


@dataclass(frozen=True)
class Decision:
    allowed: bool
    local: bool  # this machine, the LAN or the tailnet: never logged
    destination: str  # "weather", "notifications", "you allowed it", "local", ""
    reason: str


# ---------------------------------------------------------------------------
# Deciding
# ---------------------------------------------------------------------------


def _ip(host: str) -> Optional[ipaddress._BaseAddress]:
    try:
        return ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return None


def _local_ip(ip: ipaddress._BaseAddress) -> bool:
    if ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_unspecified:
        return True
    if ip.version == 4:
        return ip in _TAILSCALE_V4
    return ip in _TAILSCALE_V6


def _matches(host: str, entry: str) -> bool:
    entry = entry.strip().lower().rstrip(".")
    if not entry:
        return False
    if entry.startswith("."):
        return host == entry[1:] or host.endswith(entry)
    return host == entry


def _clean_host(host: Any) -> str:
    if isinstance(host, bytes):
        host = host.decode("idna", "replace")
    return str(host or "").strip().lower().rstrip(".").strip("[]")


def decide(host: Any, extra: Optional[Iterable[str]] = None) -> Decision:
    """Whether a SHIELD process may connect to *host*, and why."""
    name = _clean_host(host)
    if not name:
        return Decision(True, True, "local", "no host (local socket)")
    ip = _ip(name)
    if ip is not None:
        if _local_ip(ip):
            return Decision(True, True, "local", "this Mac, your network or tailnet")
        if name in _state["resolved"]:
            return Decision(
                True, False, "allowed address", "address of an allowed host"
            )
        return Decision(False, False, "", "internet address not on the allowed list")
    if name in _LOCAL_NAMES or name.endswith(_LOCAL_SUFFIXES) or "." not in name:
        return Decision(True, True, "local", "this Mac, your network or tailnet")
    for key, (_why, hosts) in DESTINATIONS.items():
        if any(_matches(name, h) for h in hosts):
            return Decision(True, False, key, "on the allowed list")
    extra_hosts = _state["extra"] if extra is None else tuple(extra)
    if any(_matches(name, h) for h in extra_hosts):
        return Decision(True, False, "you allowed it", "in [security] egress_allow")
    return Decision(False, False, "", "not on the allowed list")


# ---------------------------------------------------------------------------
# Purpose labels and the log
# ---------------------------------------------------------------------------


@contextlib.contextmanager
def purpose(label: str) -> Iterator[None]:
    """Label outgoing requests in this block for the log (e.g. "weather for
    an event"). Labels never change what is allowed."""
    previous = getattr(_local, "purpose", "")
    _local.purpose = label
    try:
        yield
    finally:
        _local.purpose = previous


def log_path() -> Path:
    from shield.core.paths import get_config_dir

    return get_config_dir() / "logs" / "egress.jsonl"


def _process_name() -> str:
    args = [a for a in sys.argv[1:3] if not a.startswith("-")]
    return " ".join(["shield", *args]) if args else Path(sys.argv[0] or "shield").name


def _record(host: str, port: Any, decision: Decision, outcome: str) -> None:
    entry = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "host": host,
        "port": port,
        "outcome": outcome,  # "sent" | "blocked" | "would block"
        "destination": decision.destination,
        "purpose": getattr(_local, "purpose", ""),
        "process": _process_name(),
    }
    try:
        path = log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with _lock:
            if path.exists() and path.stat().st_size > _LOG_MAX_BYTES:
                path.replace(path.with_suffix(".jsonl.1"))
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry) + "\n")
    except OSError:
        pass  # the log must never break the request it describes


def read_log(limit: int = 50, blocked_only: bool = False) -> List[Dict[str, Any]]:
    """The newest *limit* log entries, newest last."""
    entries: List[Dict[str, Any]] = []
    for path in (log_path().with_suffix(".jsonl.1"), log_path()):
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if blocked_only and entry.get("outcome") == "sent":
                continue
            entries.append(entry)
    return entries[-limit:]


# ---------------------------------------------------------------------------
# The hooks
# ---------------------------------------------------------------------------


def _check(host: Any, port: Any) -> Decision:
    name = _clean_host(host)
    decision = decide(name)
    if decision.local:
        return decision
    if decision.allowed:
        if decision.destination != "allowed address":  # logged at lookup
            _record(name, port, decision, "sent")
        return decision
    if _state["mode"] == "log":
        _record(name, port, decision, "would block")
        return Decision(True, False, "", "log mode")
    _record(name, port, decision, "blocked")
    raise EgressBlocked(
        socket.EAI_NONAME,
        f"SHIELD's network gate blocked {name}: it isn't on the allowed list "
        "(shield egress status shows the list).",
    )


def _getaddrinfo(host, port, *args, **kwargs):  # noqa: ANN001, ANN202
    decision = _check(host, port)
    results = _state["real_getaddrinfo"](host, port, *args, **kwargs)
    if not decision.local and decision.allowed and decision.destination:
        for *_rest, sockaddr in results:
            try:
                _state["resolved"].add(_clean_host(sockaddr[0]))
            except (IndexError, TypeError):
                pass
    return results


def _address_host(address: Any) -> Tuple[str, Any]:
    if isinstance(address, tuple) and address:
        return _clean_host(address[0]), address[1] if len(address) > 1 else None
    return "", None  # AF_UNIX path or similar: local


def _connect(self, address):  # noqa: ANN001, ANN202
    if self.family in (socket.AF_INET, socket.AF_INET6):
        host, port = _address_host(address)
        _check(host, port)
    return _state["real_connect"](self, address)


def _connect_ex(self, address):  # noqa: ANN001, ANN202
    if self.family in (socket.AF_INET, socket.AF_INET6):
        host, port = _address_host(address)
        _check(host, port)
    return _state["real_connect_ex"](self, address)


def install(gate_mode: str = "enforce", extra: Iterable[str] = ()) -> None:
    """Turn the gate on in this process. One-way: "enforce" can't be
    relaxed to "log" once on, and allowed hosts can only be added at start."""
    gate_mode = (gate_mode or "enforce").strip().lower()
    if gate_mode not in ("enforce", "log"):
        gate_mode = "enforce"
    with _lock:
        if _state["installed"]:
            if gate_mode == "enforce":
                _state["mode"] = "enforce"
            return
        _state["extra"] = tuple(str(h).strip().lower() for h in extra if str(h).strip())
        _state["mode"] = gate_mode
        _state["real_getaddrinfo"] = socket.getaddrinfo
        _state["real_connect"] = socket.socket.connect
        _state["real_connect_ex"] = socket.socket.connect_ex
        socket.getaddrinfo = _getaddrinfo
        socket.socket.connect = _connect
        socket.socket.connect_ex = _connect_ex
        _state["installed"] = True


def _as_list(value: Any) -> List[str]:
    if isinstance(value, str):
        return [p.strip() for p in value.replace(";", ",").split(",") if p.strip()]
    return [str(v) for v in (value or [])]


def install_from_config(config: Any = None) -> None:
    """Install with the ``[security]`` settings (``egress``, ``egress_allow``)."""
    try:
        if config is None:
            from shield.core.config import load_config

            config = load_config()
        security = config.security
        gate_mode = str(getattr(security, "egress", "enforce") or "enforce")
        extra = _as_list(getattr(security, "egress_allow", []))
    except Exception:  # noqa: BLE001 - an unreadable config still gets the gate
        gate_mode, extra = "enforce", []
    if gate_mode.strip().lower() == "off":
        # Only honoured before the gate is on; there is no way to turn it off.
        return
    install(gate_mode, extra)


def is_installed() -> bool:
    return bool(_state["installed"])


def mode() -> str:
    return str(_state["mode"]) if _state["installed"] else "off"


def _reset_for_tests() -> None:
    with _lock:
        if _state["installed"]:
            socket.getaddrinfo = _state["real_getaddrinfo"]
            socket.socket.connect = _state["real_connect"]
            socket.socket.connect_ex = _state["real_connect_ex"]
        _state.update(
            installed=False,
            mode="off",
            extra=(),
            resolved=set(),
            real_getaddrinfo=None,
            real_connect=None,
            real_connect_ex=None,
        )
