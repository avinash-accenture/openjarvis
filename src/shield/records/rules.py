# ruff: noqa: E501
"""What the records' dates mean: renewals, trip checks, travel windows.

These are checks, not legal advice: they compare dates on file and flag
what usually matters (a passport valid 6 months past the trip, a US visa
stamp for re-entry, a Canada visitor visa). Immigration questions still go
to your attorney.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import asdict, dataclass
from datetime import date
from typing import Dict, List, Optional

from shield.records.store import KINDS, Document, RecordsStore

DOMESTIC = {"", "us", "usa", "u.s.", "united states", "domestic", "home"}
# Needed to come back into the US, if you have them on file.
_REENTRY = ("us_visa", "i797", "ead", "green_card")


def months_before(day: date, months: int) -> date:
    month = day.month - months
    year = day.year + (month - 1) // 12
    month = (month - 1) % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def months_after(day: date, months: int) -> date:
    return months_before(day, -months)


def _when(day: date, today: date) -> str:
    days = (day - today).days
    if days < 0:
        return f"expired {day.strftime('%b %-d, %Y')}"
    if days < 45:
        return f"expires {day.strftime('%b %-d, %Y')} ({days} days)"
    return f"expires {day.strftime('%b %-d, %Y')} (about {round(days / 30.4)} months)"


@dataclass
class Due:
    document: Document
    expires: date
    days_left: int
    text: str

    def to_dict(self) -> dict:
        return {"document": self.document.to_dict(), "expires": self.expires.isoformat(),
                "days_left": self.days_left, "text": self.text}


def due(store: RecordsStore, today: date, months: int = 6) -> List[Due]:
    """Documents that have expired or expire within *months*."""
    limit = months_after(today, months)
    out = []
    for doc in store.documents():
        exp = doc.expires_on()
        if exp is not None and exp <= limit:
            out.append(Due(doc, exp, (exp - today).days, f"{doc.name} ({doc.whose}): {_when(exp, today)}"))
    return sorted(out, key=lambda d: d.expires)


@dataclass
class Issue:
    whose: str
    level: str  # blocker | warning | note
    text: str
    document_id: Optional[int] = None

    def to_dict(self) -> dict:
        return asdict(self)


def _latest(docs: List[Document]) -> Dict[str, Document]:
    out: Dict[str, Document] = {}
    for d in docs:
        if d.kind not in out or (d.expires or "") > (out[d.kind].expires or ""):
            out[d.kind] = d
    return out


_US = {"us", "usa", "u.s.", "u.s.a.", "united states", "united states of america", "america", "american"}


def is_us_citizen(docs) -> bool:  # noqa: ANN001 - documents of one person (list or {kind: doc})
    """A US passport on file means a US citizen: no US visa, I-94, green card
    or I-485 for them, and no Canada visitor visa or eTA."""
    items = docs.values() if isinstance(docs, dict) else docs
    return any(d.kind == "passport" and (d.country or "").strip().casefold() in _US for d in items)


def us_citizens(store: RecordsStore) -> set:
    return {w for w in {d.whose for d in store.documents()} if is_us_citizen(store.documents(w))}


def _advance_parole(docs: Dict[str, Document]) -> Optional[Document]:
    """An advance parole document on file: its own record, or an EAD marked as
    the combo card ("serves as I-512 advance parole")."""
    if "advance_parole" in docs:
        return docs["advance_parole"]
    ead = docs.get("ead")
    if ead is not None and re.search(r"parole|i-?\s?512|combo", f"{ead.label} {ead.country}", re.I):
        return ead
    return None


def _pending_i485(docs: Dict[str, Document], person: str, end: date, today: date) -> Issue:
    """Leaving the US with an I-485 pending abandons it (8 CFR 245.2(a)(4)(ii)),
    unless advance parole covers the trip or the H/L exception applies."""
    ap = _advance_parole(docs)
    rule = " (8 CFR 245.2(a)(4)(ii); shield chief rules)"
    if ap is not None:
        exp = ap.expires_on()
        if exp is None or exp >= end:
            return Issue(person, "note", "I-485 pending: advance parole on file covers the trip. Carry it and be inspected when you return."
                         + rule, ap.id)
        return Issue(person, "blocker", f"I-485 pending and the advance parole {_when(exp, today)}, before you're back: "
                     "leaving without valid advance parole abandons the I-485 unless the H/L exception applies. Ask your attorney."
                     + rule, ap.id)
    visa = docs.get("us_visa")
    hl = visa is not None and (visa.expires_on() or date.max) >= end
    text = ("I-485 pending and no advance parole on file. Leaving the US abandons a pending I-485 unless you have advance "
            "parole, or you're in H-1/L-1 status returning to the same employer with a valid H or L visa (H-4/L-2 dependents "
            "with theirs). Confirm with your attorney before booking." + rule)
    return Issue(person, "warning" if hl else "blocker", text)


def trip_check(store: RecordsStore, start: date, end: date, destination: str = "",
               whose: Optional[List[str]] = None, today: Optional[date] = None) -> List[Issue]:
    """Problems with a trip from *start* to *end*, per traveller."""
    if end < start:
        raise ValueError("The trip ends before it starts.")
    today = today or date.today()
    dest = destination.strip().lower()
    abroad = dest not in DOMESTIC
    people = whose or sorted({d.whose for d in store.documents()})
    issues: List[Issue] = []
    for person in people:
        docs = _latest(store.documents(person))
        if not docs:
            issues.append(Issue(person, "note", "Nothing on file in records."))
            continue

        def expiry(kind: str) -> Optional[date]:
            return docs[kind].expires_on() if kind in docs else None

        if abroad:
            passport = docs.get("passport")
            exp = expiry("passport")
            if passport is None:
                issues.append(Issue(person, "blocker", "No passport on file."))
            elif exp is None:
                issues.append(Issue(person, "note", "Passport on file has no expiry date.", passport.id))
            elif exp < end:
                issues.append(Issue(person, "blocker", f"Passport {_when(exp, today)}, before the trip ends.", passport.id))
            elif exp < months_after(end, 6):
                issues.append(Issue(person, "warning", f"Passport {_when(exp, today)}: under 6 months left after the trip. "
                                    "Many countries and airlines want 6 months.", passport.id))
            citizen = is_us_citizen(docs)
            for kind in () if citizen else _REENTRY:
                exp = expiry(kind)
                if exp is not None and exp < end:
                    if kind == "us_visa":
                        from shield.chief.travel import avr, explain, place_of

                        result = avr(docs, start, end, dest)
                        if result.applies:
                            issues.append(Issue(person, "note", f"{KINDS[kind]} {_when(exp, today)}, but "
                                                + explain(result, short=True), docs[kind].id))
                            continue
                        if place_of(dest):
                            issues.append(Issue(person, "warning", f"{KINDS[kind]} {_when(exp, today)}, before you're back. "
                                                + explain(result)[0].upper() + explain(result)[1:], docs[kind].id))
                            continue
                    level = "blocker" if kind == "green_card" else "warning"
                    issues.append(Issue(person, level, f"{KINDS[kind]} {_when(exp, today)}, before you're back. "
                                        "Coming back into the US usually needs it valid; check with your attorney.",
                                        docs[kind].id))
            pending = "i485" in docs and "green_card" not in docs and not citizen
            if pending:
                issues.append(_pending_i485(docs, person, end, today))
            if "canada" in dest and not citizen:
                exp = expiry("canada_visa")
                if "canada_visa" not in docs:
                    issues.append(Issue(person, "note", "No Canada visitor visa on file: check whether you need one or an eTA."))
                elif exp is not None and exp < end:
                    issues.append(Issue(person, "blocker", f"Canada visitor visa {_when(exp, today)}, before the trip ends.",
                                        docs["canada_visa"].id))
        else:
            ids = [k for k in ("drivers_license", "state_id", "passport") if k in docs]
            valid = [k for k in ids if (expiry(k) or date.max) >= end]
            if not ids:
                issues.append(Issue(person, "note", "No ID on file (driver's license, state ID or passport)."))
            elif not valid:
                issues.append(Issue(person, "warning", "Every ID on file expires before the trip ends."))
        exp = expiry("i94")
        if exp is not None and exp < end and not is_us_citizen(docs):
            issues.append(Issue(person, "warning", f"I-94 (authorized stay) {_when(exp, today)}, before the trip ends. "
                                "Check your status dates with your attorney.", docs["i94"].id))
        exp = expiry("drivers_license")
        if exp is not None and start <= exp <= end:
            issues.append(Issue(person, "note", f"Driver's license {_when(exp, today)}, during the trip (renting a car?).",
                                docs["drivers_license"].id))
    order = {"blocker": 0, "warning": 1, "note": 2}
    return sorted(issues, key=lambda i: (order[i.level], i.whose))


def travel_windows(store: RecordsStore, today: date) -> Dict[str, dict]:
    """Per person: until when international travel (and coming back) works
    on the documents on file, and what limits it. For planning months ahead."""
    out: Dict[str, dict] = {}
    for person in sorted({d.whose for d in store.documents()}):
        docs = _latest(store.documents(person))
        citizen = is_us_citizen(docs)
        if citizen:  # only the US passport limits a US citizen (OCI and other cards don't expire it)
            docs = {k: v for k, v in docs.items() if k == "passport"}
        limits = []
        if "passport" in docs and docs["passport"].expires_on():
            limits.append((months_before(docs["passport"].expires_on(), 6), "passport (6 months' validity)"))
        for kind in _REENTRY + ("i94",):
            if kind in docs and docs[kind].expires_on():
                limits.append((docs[kind].expires_on(), KINDS[kind]))
        if "passport" not in docs:
            out[person] = {"international_until": None, "limited_by": "no passport on file", "ok_now": False}
            continue
        if not limits:
            out[person] = {"international_until": None, "limited_by": "no expiry dates on file", "ok_now": True,
                           **({"us_citizen": True} if citizen else {})}
            continue
        until, by = min(limits)
        out[person] = {"international_until": until.isoformat(), "limited_by": by, "ok_now": until > today,
                       **({"us_citizen": True} if citizen else {})}
        # Canada (and Mexico): an expired US visa stamp doesn't stop a trip of
        # 30 days or less when the I-94 is on file (automatic visa revalidation).
        near = [(d, b) for d, b in limits if not (b == KINDS["us_visa"] and "i94" in docs and docs["i94"].expires_on())]
        avr = len(near) < len(limits)
        if near:
            m_until, m_by = min(near)
            out[person].update({"mexico_until": m_until.isoformat(), "mexico_limited_by": m_by})
        if "canada_visa" in docs and docs["canada_visa"].expires_on():
            near.append((docs["canada_visa"].expires_on(), KINDS["canada_visa"]))
        if near:
            c_until, c_by = min(near)
            out[person].update({"canada_until": c_until.isoformat(), "canada_limited_by": c_by, "canada_avr": avr,
                                "canada_visa_on_file": "canada_visa" in docs})
    return out


# -- renewal reminders -------------------------------------------------------------------

def reminders_due(store: RecordsStore, today: date) -> List[tuple]:
    """(document, months) to remind about today: the most urgent threshold
    passed and not yet sent. Earlier thresholds passed at the same time are
    marked sent too, so adding a document late doesn't send three at once."""
    out = []
    for doc in store.documents():
        exp = doc.expires_on()
        if exp is None:
            continue
        thresholds = sorted({int(m) for m in doc.remind.split(",") if m} | {0})
        passed = [m for m in thresholds if today >= months_before(exp, m)]
        if not passed:
            continue
        nearest = min(passed)
        if not store.was_reminded(doc, nearest):
            out.append((doc, nearest))
        for m in passed:
            if m != nearest and not store.was_reminded(doc, m):
                store.mark_reminded(doc, m)
    return out


def check_reminders(store: Optional[RecordsStore] = None, today: Optional[date] = None) -> List[tuple]:
    """Send renewal reminders that are due. Lock-screen safe: no names or numbers."""
    from shield.records.store import exists, get_records

    if store is None:
        if not exists():
            return []
        store = get_records()
    today = today or date.today()
    sent = []
    for doc, months in reminders_due(store, today):
        exp = doc.expires_on()
        if months == 0:
            body = "A document on file has expired."
        else:
            body = f"A document on file expires in about {months} month{'s' if months != 1 else ''}: time to start the renewal."
        try:
            from shield.push import devices
            from shield.push.notify import send_all

            if devices.devices():
                send_all({"title": "Renewal coming up", "body": body + " Details: shield records due",
                          "url": "/", "tag": f"records-{doc.id}-{exp}-{months}"}, topic="reminders", urgency="normal")
        except Exception:  # noqa: BLE001 - mark it anyway; `shield records due` still shows it
            pass
        store.mark_reminded(doc, months)
        sent.append((doc, months))
    return sent
