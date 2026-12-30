# ruff: noqa: E501
"""Getting ready for the I-485 (employment-based green card application).

- **When**: your I-140's priority date, category and country of
  chargeability (from records) against the Visa Bulletin chart USCIS
  designates this month and next (``bulletin.py``).
- **What**: the USCIS initial-evidence checklist (``rules/us_i485_checklist.toml``,
  checked word for word against uscis.gov), for you and each family member,
  marked ready from records (passport, I-94, I-140...) or by you
  (``shield chief i485 ready medical``).
- **Alert**: one notification the first time your date is current in a
  designated chart.

Everything personal stays in records on the Mac; only public pages are read.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from shield.chief import bulletin as bulletin_mod
from shield.chief import rules as chief_rules

logger = logging.getLogger(__name__)

_WHEN = re.compile(r"\b(?:when can (?:i|we) file|file (?:my |our |the )?(?:i-?485|green card|adjustment)|priority date|visa bulletin|"
                   r"dates? for filing|final action|(?:is|are) (?:my|our) (?:date|pd)|pd current)\b", re.I)
_DOCS = re.compile(r"\b(?:documents?|checklist|paperwork|evidence|prepare|get ready|ready to file|what do (?:i|we) need)\b", re.I)
_TOPIC = re.compile(r"\b(?:i-?485|green card|adjustment of status|aos|priority date|visa bulletin|eb-?[1-5]|cut-?off)\b", re.I)
_HISTORY = re.compile(r"\b(?:moved?|movement|moving|history|trend|progress(?:ed)?|retrogress\w*|how fast|pace|over (?:the )?(?:last|past)|"
                      r"last \d+ (?:months|bulletins)|past year|when will (?:my|our) (?:date|pd|priority date)|"
                      r"what was the cut-?off|cut-?off (?:in|for|last))\b", re.I)
_CATEGORY = re.compile(r"\beb-?\s?([1-5])\b", re.I)
_COUNTRY = re.compile(r"\b(india|china|mexico|philippines|row|rest of (?:the )?world|all other countries)\b", re.I)
_ELSEWHERE = re.compile(r"\b(?:e-?mails?|inbox|calendar|remind(?:er)?|note|shopping|grocery)\b", re.I)


@dataclass
class Item:
    id: str
    text: str
    prepare: str
    for_: str  # principal | family | everyone
    optional: bool
    records: List[str]
    records_of: str


def items() -> List[Item]:
    rule = chief_rules.get("us.i485_checklist")
    return [Item(i["id"], i["text"], i.get("prepare", ""), i.get("for", "everyone"), bool(i.get("optional", False)),
                 list(i.get("records", [])), i.get("records_of", "")) for i in rule.params.get("items", [])]


def _store():
    from shield.records import store as records_store

    return records_store.get_records() if records_store.exists() else None


def petitions(store: Any = None) -> List[Any]:
    """I-140s on file with a priority date (yours first)."""
    store = store or _store()
    if store is None:
        return []
    docs = [d for d in store.documents() if d.kind == "i140"]
    return sorted(docs, key=lambda d: (d.whose != "me", d.id))


def _who(whose: str) -> str:
    return "You" if whose == "me" else whose


def when_lines(today: date, store: Any = None, kb: Any = None) -> List[str]:
    """Where the priority date stands in this month's and next month's designated chart."""
    store = store or _store()
    found = petitions(store)
    if not found:
        return ["No I-140 in records yet. Add it with its priority date:",
                "  shield records add i140 --whose me --category EB-2 --priority-date YYYY-MM-DD --country <country of birth>"]
    if kb is None:
        from shield.chief.kb import exists, get_kb

        kb = get_kb() if exists() else None
    data = bulletin_mod.load(kb) if kb is not None else {}
    lines = []
    for doc in found:
        if not doc.priority_date or not doc.category:
            lines.append(f"{_who(doc.whose)}: the I-140 (#{doc.id}) needs its priority date and category: "
                         f"shield records edit {doc.id} priority_date=YYYY-MM-DD category=EB-2")
            continue
        where = doc.country or "all countries"
        head = f"{_who(doc.whose)}: {doc.category}, priority date {doc.priority_date}, chargeability {where}."
        if not data.get("months"):
            lines.append(head + " The Visa Bulletin hasn't been read on this Mac yet: run shield chief refresh.")
            continue
        lines.append(head)
        for s in bulletin_mod.standing(data, doc.category, doc.country, doc.priority_date):
            if s.cutoff == "C":
                verdict = "CURRENT: you can file"
            elif s.cutoff == "U":
                verdict = "unavailable this month"
            elif s.current is True:
                verdict = f"CURRENT: cutoff {s.cutoff} is after your date, so you can file"
            elif s.current is False:
                verdict = f"not yet: cutoff {s.cutoff} (your date must be earlier)"
            else:
                verdict = "couldn't read the cutoff: check the chart"
            lines.append(f"  {s.month}, {s.chart} chart (designated by USCIS): {verdict}.")
            lines.append("    " + final_line(s))
        lines.append(f"  Checked {data.get('checked_at', '')}. Chart: {bulletin_mod.CHARTS_PAGE}")
        trend = _trend(doc)
        if trend:
            lines.append("  " + trend)
    lines.append(chief_rules.status_line("us.i485_when"))
    return lines


def final_line(s: Any) -> str:
    """Final Action Dates for one month, in words: when an approval can happen."""
    if not s.final_cutoff:
        why = s.final_status or "not read yet"
        return (f"Final Action Dates (when approval can happen): {why} on travel.state.gov. Open "
                f"{bulletin_mod.dos_url(s.month)} in Safari, File > Save As, then: shield chief final-action <saved file>")
    if s.final_cutoff == "C":
        verdict = "current: a visa number can be given, so approval can happen"
    elif s.final_cutoff == "U":
        verdict = "unavailable this month"
    elif s.final_current:
        verdict = f"cutoff {s.final_cutoff} is after your date, so approval can happen"
    elif s.final_current is False:
        verdict = f"not yet: cutoff {s.final_cutoff} (approval waits until your date is earlier)"
    else:
        verdict = f"cutoff {s.final_cutoff}"
    return f"Final Action Dates (when approval can happen): {verdict}."


def _memory():
    from shield.chief.memory import exists, get_memory

    return get_memory() if exists() else None


def _trend(doc: Any, months: int = 6) -> str:
    """One line: how the cutoff for this I-140 moved over the last few bulletins."""
    mem = _memory()
    if mem is None:
        return ""
    steps = bulletin_mod.timeline(mem, bulletin_mod.subject(doc.category, doc.country), months)
    if len(steps) < 2:
        return ""
    moves = [s.moved for s in steps[1:] if s.moved and s.moved != "no change"]
    first, last = steps[0], steps[-1]
    if first.cutoff in ("C", "U") or last.cutoff in ("C", "U") or first.chart != last.chart:
        summary = f"{len(moves)} change{'s' if len(moves) != 1 else ''} in the last {len(steps)} bulletins"
    else:
        n = bulletin_mod._months_between(first.cutoff, last.cutoff)
        summary = (f"moved {'forward' if n >= 0 else 'back'} {abs(n):g} months over the last {len(steps)} bulletins"
                   if n else f"no movement over the last {len(steps)} bulletins")
    return f"Trend: {summary} ({first.month} to {last.month}). History: shield chief timeline"


_FINAL = re.compile(r"\bfinal\s+action\b|\bapprov(?:al|ed|e)\b", re.I)


def timeline_lines(question: str = "", months: int = 12, store: Any = None, final: Optional[bool] = None) -> List[str]:
    """The cutoff month by month for the category asked about (or your I-140's), with the pace."""
    mem = _memory()
    if mem is None:
        return ["The Visa Bulletin hasn't been read on this Mac yet: run shield chief refresh."]
    cat = _CATEGORY.search(question or "")
    country = _COUNTRY.search(question or "")
    found = petitions(store)
    doc = found[0] if found else None
    category = f"EB-{cat.group(1)}" if cat else (doc.category if doc else "")
    where = country.group(1) if country else (doc.country if doc else "")
    if not category:
        return ["Which category? For example: how has EB-2 India moved? (or add your I-140: shield records add i140)"]
    subj = bulletin_mod.subject(category, where)
    final = bool(_FINAL.search(question or "")) if final is None else final
    steps = bulletin_mod.timeline(mem, subj, months, final=final)
    if not steps:
        what = "Final Action Dates" if final else "Visa Bulletin"
        return [f"No {what} history for {subj} on this Mac yet: run shield chief refresh."]
    fmt = lambda v: v if v in ("C", "U") else datetime.strptime(v, "%Y-%m-%d").strftime("%d %b %Y")  # noqa: E731
    lines = ([f"{subj}: Final Action Dates by month, when approval can happen (C = current):"] if final else
             [f"{subj}: filing cutoff by month, in the chart USCIS designated for filing (C = current):"])
    for st in steps:
        lines.append(f"  {st.month:<15} {st.chart or '?':<18} {fmt(st.cutoff):<12} {st.moved}".rstrip())
    mine = doc if doc and doc.priority_date and bulletin_mod.subject(doc.category, doc.country) == subj else None
    line = projection(mem, subj, steps, mine.priority_date if mine else "", final=final)["text"]
    if line:
        lines.append(line)
    lines.append(f"From USCIS's monthly filing charts ({bulletin_mod.CHARTS_PAGE}), kept on this Mac as dated facts.")
    return lines


def projection(mem: Any, subj: str, steps: List[Any], priority_date: str = "", final: bool = False) -> Dict[str, Any]:
    """Pace over all stored history on the latest chart (the two charts' dates
    don't compare), how far *priority_date* is past the latest cutoff, and the
    plain-words line. Keys: chart, span, rate, gap, eta, current, text."""
    out: Dict[str, Any] = {"chart": "", "span": "", "rate": None, "gap": None, "eta": None, "current": None, "text": ""}
    if not steps:
        return out
    last = steps[-1]
    longer = [st for st in bulletin_mod.timeline(mem, subj, 120, final=final) if st.chart == last.chart and st.cutoff not in ("C", "U")]
    rate = bulletin_mod.pace(longer)
    span = f"{longer[0].month} to {longer[-1].month}" if longer else ""
    out.update(chart=last.chart, span=span, rate=rate)
    if priority_date and last.cutoff not in ("C", "U") and priority_date >= last.cutoff:
        gap = bulletin_mod._months_between(last.cutoff, priority_date)
        out.update(gap=gap, current=False)
        text = f"Your priority date is {gap:g} months past the latest cutoff."
        if rate and rate > 0:
            out["eta"] = max(1, round(gap / rate))
            text += (f" On the {last.chart} chart from {span}, the cutoff moved about {rate:g} months per month; at that pace it's roughly "
                     f"{out['eta']} months away. That's an extrapolation, not a forecast: bulletins stall and retrogress.")
        elif rate is not None:
            text += f" The cutoff hasn't moved forward on the {last.chart} chart ({span}), so there's no pace to go by."
        out["text"] = text
    elif priority_date and (last.cutoff == "C" or (last.cutoff != "U" and priority_date < last.cutoff)):
        out.update(current=True, text=("Your priority date is current in the latest Final Action Dates: approval can happen."
                                       if final else "Your priority date is current in the latest chart: see shield chief i485."))
    elif rate:
        out["text"] = f"Average movement: about {rate:g} months per bulletin month (on the {last.chart} chart, {span})."
    elif rate is not None:
        out["text"] = f"No forward movement on the {last.chart} chart ({span})."
    return out


def overview(today: date, store: Any = None, kb: Any = None, mem: Any = None, months: int = 12) -> Dict[str, Any]:
    """Everything the app's green card page shows, as data: each I-140 (no
    receipt number) with where it stands in the designated charts, the cutoff
    history and pace, and the checklist per person. Read-only."""
    store = store or _store()
    if kb is None:
        from shield.chief.kb import exists, get_kb

        kb = get_kb() if exists() else None
    mem = mem if mem is not None else _memory()
    data = bulletin_mod.load(kb) if kb is not None else {}
    found = petitions(store)
    out_petitions = []
    for doc in found:
        entry: Dict[str, Any] = {"id": doc.id, "whose": doc.whose, "category": doc.category, "priority_date": doc.priority_date,
                                 "country": doc.country, "subject": "", "standing": [], "timeline": [], "projection": None,
                                 "final_timeline": [], "final_projection": None}
        if doc.category:
            subj = bulletin_mod.subject(doc.category, doc.country)
            entry["subject"] = subj
            if doc.priority_date and data.get("months"):
                entry["standing"] = [{"month": s.month, "chart": s.chart, "cutoff": s.cutoff, "current": s.current,
                                      "final_cutoff": s.final_cutoff, "final_current": s.final_current,
                                      "final_status": s.final_status, "final_source": bulletin_mod.dos_url(s.month)}
                                     for s in bulletin_mod.standing(data, doc.category, doc.country, doc.priority_date)]
            steps = bulletin_mod.timeline(mem, subj, months) if mem is not None else []
            entry["timeline"] = [{"month": st.month, "chart": st.chart, "cutoff": st.cutoff, "moved": st.moved} for st in steps]
            if steps:
                entry["projection"] = projection(mem, subj, steps, doc.priority_date)
            final_steps = bulletin_mod.timeline(mem, subj, months, final=True) if mem is not None else []
            entry["final_timeline"] = [{"month": st.month, "chart": st.chart, "cutoff": st.cutoff, "moved": st.moved}
                                       for st in final_steps]
            entry["final_projection"] = projection(mem, subj, final_steps, doc.priority_date, final=True) if final_steps else None
        out_petitions.append(entry)
    rows = checklist(today, store) if found or store is not None else []
    people_out = []
    for person in dict.fromkeys(r["whose"] for r in rows):
        mine = [r for r in rows if r["whose"] == person]
        people_out.append({"whose": person, "role": mine[0]["role"],
                           "ready": sum(1 for r in mine if r["status"] in ("ready", "on file", "not needed")),
                           "total": len(mine), "items": mine})
    citizens: List[str] = []
    if store is not None:
        from shield.records.rules import us_citizens

        citizens = sorted(us_citizens(store))
    return {"today": today.isoformat(), "checked_at": data.get("checked_at", ""), "charts_page": bulletin_mod.CHARTS_PAGE,
            "petitions": out_petitions, "people": people_out, "not_filing": citizens,
            "rules": {"when": chief_rules.status_line("us.i485_when"), "checklist": chief_rules.status_line("us.i485_checklist")},
            "note": "From your records and USCIS's official pages, kept on this Mac. Not legal advice: confirm with your immigration attorney."}


def mark(item: str, whose: str, status: str, store: Any = None) -> None:
    """Set a checklist item for someone already on the checklist (the app's ticks)."""
    store = store or _store()
    if store is None:
        raise ValueError("No records on this Mac yet.")
    if item not in {i.id for i in items()} | {APPLICANT}:
        raise ValueError(f"Unknown item {item!r}.")
    on_list = set(people(store)) | {d.whose for d in store.documents()}
    if whose not in on_list:
        raise ValueError(f"{whose!r} isn't in records.")
    store.set_checklist(whose, item, status)


def notify_movement(changes: List[Dict[str, str]], today: date, kb: Any = None, mem: Any = None) -> int:
    """One notification per new bulletin month when your category's cutoff moves
    (forward or back). Silent on the first run, which reads the history."""
    from shield.chief.kb import get_kb

    kb = kb or get_kb()
    if not kb.meta("bulletin_alerts_ready"):
        kb.set_meta("bulletin_alerts_ready", today.isoformat())
        return 0
    mem = mem or _memory()
    if mem is None:
        return 0
    sent = 0
    for doc in petitions():
        if not (doc.category and doc.priority_date):
            continue
        subj = bulletin_mod.subject(doc.category, doc.country)
        months = {c["month"] for c in changes if c["subject"] == subj}
        if not months:
            continue
        for st in bulletin_mod.timeline(mem, subj, 60):
            key = f"bulletin_move:{doc.id}:{st.month}"
            if st.month not in months or not st.moved or st.moved == "no change" or kb.meta(key):
                continue
            try:
                from shield.push import devices
                from shield.push.notify import send_all

                if devices.devices():
                    send_all({"title": "Visa Bulletin", "body": f"{st.month}: your category's cutoff {st.moved}. Details: shield chief i485",
                              "url": "/", "tag": f"bulletin-{st.month}"}, topic="reminders")
            except Exception:  # noqa: BLE001
                logger.debug("bulletin push failed", exc_info=True)
            kb.set_meta(key, today.isoformat())
            sent += 1
    return sent


APPLICANT = "_applicant"  # checklist entry: "not needed" leaves a person out of the I-485


def people(store: Any = None) -> List[str]:
    """Who would file: the I-140's beneficiary first, then family in records.
    US citizens (a US passport on file) never file an I-485, and anyone
    marked with `shield chief i485 not-filing` is left out."""
    store = store or _store()
    if store is None:
        return ["me"]
    from shield.records.rules import us_citizens

    found = petitions(store)
    principal = found[0].whose if found else "me"
    marked = store.checklist()
    skip = us_citizens(store) | {w for (w, item), s in marked.items() if item == APPLICANT and s == "not needed"}
    others = sorted({d.whose for d in store.documents()} - {principal} - skip)
    return [principal, *others]


def checklist(today: date, store: Any = None) -> List[Dict[str, Any]]:
    """[{whose, role, id, text, prepare, status, why}] for each person who would file."""
    store = store or _store()
    marked = store.checklist() if store is not None else {}
    who = people(store)
    principal = who[0]
    docs = store.documents() if store is not None else []
    out = []
    for person in who:
        role = "principal" if person == principal else "family"
        for item in items():
            if item.for_ not in ("everyone", role):
                continue
            status, why = marked.get((person, item.id), ""), ""
            if not status and item.records:
                owner = principal if item.records_of == "principal" else person
                on_file = [d for d in docs if d.whose == owner and d.kind in item.records
                           and (d.expires_on() is None or d.expires_on() > today)]
                if on_file:
                    status, why = "on file", f"{on_file[0].name} #{on_file[0].id} in records"
            out.append({"whose": person, "role": role, "id": item.id, "text": item.text, "prepare": item.prepare,
                        "optional": item.optional, "status": status or "todo", "why": why})
    return out


def checklist_lines(today: date, store: Any = None) -> List[str]:
    rows = checklist(today, store)
    lines = []
    for person in dict.fromkeys(r["whose"] for r in rows):
        mine = [r for r in rows if r["whose"] == person]
        done = sum(1 for r in mine if r["status"] in ("ready", "on file", "not needed"))
        lines.append(f"{_who(person)} ({'principal applicant' if mine[0]['role'] == 'principal' else 'family member'}): {done} of {len(mine)} ready")
        for r in mine:
            mark = {"ready": "[x]", "on file": "[x]", "not needed": "[-]"}.get(r["status"], "[ ]")
            extra = f" ({r['why']})" if r["why"] else ""
            opt = " (if applicable)" if r["optional"] and "if applicable" not in r["text"] else ""
            lines.append(f"  {mark} {r['id']}: {r['text']}{opt}{extra}")
            if r["status"] == "todo" and r["prepare"]:
                lines.append(f"        prepare: {r['prepare']}")
    store = _store()
    if store is not None:
        from shield.records.rules import us_citizens

        citizens = sorted(us_citizens(store))
        if citizens:
            lines.append("Not filing (US citizen" + ("s" if len(citizens) > 1 else "") + "): " + ", ".join(_who(c) for c in citizens) + ".")
    lines.append("Mark items: shield chief i485 ready <item> [--whose NAME] (or todo / skip). "
                 "Leave someone out: shield chief i485 not-filing --whose NAME.")
    lines.append(f"From the USCIS checklist (informational; the form instructions are the full requirement). {chief_rules.status_line('us.i485_checklist')}")
    return lines


def answer(question: str, today: date) -> Optional[str]:
    """Sam: "when can I file my I-485?", "is my priority date current?",
    "what documents do I need for the I-485?" (no model; from records and USCIS)."""
    q = (question or "").strip()
    if not q or len(q) > 250 or _ELSEWHERE.search(q) or not _TOPIC.search(q):
        return None
    wants_docs, wants_when, wants_history = bool(_DOCS.search(q)), bool(_WHEN.search(q)), bool(_HISTORY.search(q))
    if wants_history and not wants_docs:
        return "\n".join([*timeline_lines(q), "Not legal advice: confirm with your immigration attorney."])
    if not wants_docs and not wants_when:
        return None
    parts = []
    if wants_when or not wants_docs:
        parts += when_lines(today)
    if wants_docs:
        if parts:
            parts.append("")
        parts += checklist_lines(today)
    parts.append("Not legal advice: confirm with your immigration attorney.")
    return "\n".join(parts)


def _push(title: str, body: str, tag: str) -> None:
    try:
        from shield.push import devices
        from shield.push.notify import send_all

        if devices.devices():
            send_all({"title": title, "body": body, "url": "/green-card", "tag": tag}, topic="reminders", urgency="high")
    except Exception:  # noqa: BLE001
        logger.debug("i485 push failed", exc_info=True)


def notify_if_current(today: date, kb: Any = None) -> int:
    """One lock-screen-safe notification the first time a designated chart opens for your date."""
    from shield.chief.kb import get_kb

    kb = kb or get_kb()
    data = bulletin_mod.load(kb)
    sent = 0
    for doc in petitions():
        if not (doc.priority_date and doc.category and data.get("months")):
            continue
        for s in bulletin_mod.standing(data, doc.category, doc.country, doc.priority_date):
            key = f"i485_alert:{doc.id}:{s.month}"
            final_key = f"i485_final:{doc.id}:{s.month}"
            if s.final_current and not kb.meta(final_key):
                _push("Green card", f"The {s.month} Final Action Dates may allow an approval for your category. Details: shield chief i485",
                      f"i485-final-{s.month}")
                kb.set_meta(final_key, today.isoformat())
                sent += 1
            if s.current and not kb.meta(key):
                try:
                    from shield.push import devices
                    from shield.push.notify import send_all

                    if devices.devices():
                        send_all({"title": "Green card filing", "body": f"A filing window may be open in the {s.month} chart. "
                                  "Details: shield chief i485", "url": "/", "tag": f"i485-{s.month}"}, topic="reminders", urgency="high")
                except Exception:  # noqa: BLE001
                    logger.debug("i485 push failed", exc_info=True)
                kb.set_meta(key, today.isoformat())
                sent += 1
    return sent
