# ruff: noqa: E501
"""Link mail and calendar to the people and places in about-me.

- An email's sender is matched to an entity by the ``email`` facts in
  about-me.toml (an address, or a whole domain: "@school.example.org").
  "Emails from Maya's school" then searches those addresses.
- A calendar event is matched to a responsibility (shared words, due that
  day) and to the people and places it names. An event without a location
  gets its place's address from about-me, so it shows where it is and gets
  a forecast (only the town goes to the weather service, as always).
- Each linked item gets a life area (school, health, activities...).

Everything is worked out on this Mac from data that is already here.
Sender names are only used for suggestions: nothing is added to
about-me.toml without your approval, and email text is never read for this.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from shield.ontology.store import Entity, OntologyStore, Responsibility, _due_on

_EMAIL = re.compile(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+")
_STOP = {"the", "and", "for", "with", "from", "class", "classes", "lesson", "lessons", "practice", "appointment",
         "meeting", "drop", "pick", "pickup", "dropoff", "take", "drive", "call", "day", "time", "week", "weekly",
         "today", "tomorrow", "event", "this", "that", "your", "our", "his", "her", "their"}


@dataclass
class Link:
    entities: List[Entity] = field(default_factory=list)  # who and what it's about
    responsibility: Optional[Responsibility] = None
    place: Optional[Entity] = None
    address: str = ""
    area: str = ""
    via: str = ""  # how it was linked: "sender address", "sender domain", "title", "location"
    relative: str = ""  # "Jordan Example's dad": about someone's family, not them

    @property
    def found(self) -> bool:
        return bool(self.entities or self.responsibility or self.relative)

    def describe(self) -> str:
        parts = []
        if self.responsibility is not None:
            parts.append(f"responsibility \"{self.responsibility.title}\"")
        names = [e.name for e in self.entities if self.place is None or e.id != self.place.id]
        if names:
            parts.append(", ".join(names))
        if self.place is not None:
            parts.append(f"at {self.place.name}" + (f" ({self.address})" if self.address else ""))
        if self.relative:
            parts.append(self.relative)
        if self.area:
            parts.append(f"area: {self.area}")
        return "; ".join(parts) + (f" [by {self.via}]" if self.via else "")


def _store(store: Optional[OntologyStore]) -> OntologyStore:
    if store is not None:
        return store
    from shield.ontology.live import refresh
    from shield.ontology.store import get_store

    refresh(notify=False)
    return get_store()


# -- mail -------------------------------------------------------------------------


def addresses(store: OntologyStore, entity: Entity) -> List[str]:
    """The email addresses and @domains about-me gives for *entity*."""
    out = []
    for fact in store.facts(entity, "email"):
        for found in re.split(r"[,\s;]+", fact.value.strip().lower()):
            if found.startswith("@") and "." in found:
                out.append(found)
            elif _EMAIL.fullmatch(found):
                out.append(found)
    return out


def _area_of(store: OntologyStore, entity: Entity) -> str:
    for r in store.responsibilities():
        if r.area and entity.name in (r.for_whom, r.place):
            return r.area
    if entity.type == "school":
        return "school"
    from shield.ontology.labels import entity_labels

    carried = entity_labels(store, entity)
    for label, area in (("health", "health"), ("work", "work"), ("finance", "finance")):
        if label in carried:
            return area
    return ""


def _plain(address: str) -> str:
    """"donotreply+f02a...@parentsquare.com" -> "donotreply@parentsquare.com"
    (many services tag each message's address)."""
    local, _, domain = (address or "").strip().lower().partition("@")
    return f"{local.split('+', 1)[0]}@{domain}" if domain else local


def _shared(address: str) -> bool:
    """Mail from a service that sends for many schools and clubs."""
    domain = address.rpartition("@")[2].lower()
    return ".".join(domain.split(".")[-2:]) in _SHARED


def _names_entity(display: str, entity: Entity) -> bool:
    """Does the sender name name this entity ("Lincoln Elementary via
    ParentSquare" names Lincoln Elementary)?"""
    own = [t for t in _tokens(entity.name) if t != "the"]
    shown = set(_tokens(display))
    return bool(own) and all(t in shown for t in own)


def link_sender(address: str, display: str = "", store: Optional[OntologyStore] = None) -> Link:
    """Who in about-me an email is from: by address first, then by domain.
    Mail from a shared service (ParentSquare, iClassPro...) also needs the
    sender name to name them, since the same address sends for everyone."""
    store = _store(store)
    address = _plain(address)
    if not address:
        return Link()
    shared = _shared(address)
    best: Optional[Tuple[int, Entity, str]] = None
    for entity in store.entities():
        for known in addresses(store, entity):
            if _plain(known) == address:
                score, via = 2, "sender address"
            elif known.startswith("@") and (address.endswith(known) or address.endswith("." + known[1:])):
                score, via = 1, "sender domain"
            else:
                continue
            if shared:
                if not _names_entity(display, entity):
                    continue
                via += " and name"
            if best is None or score > best[0]:
                best = (score, entity, via)
    if best is None:
        return Link()
    entity = best[1]
    return Link([entity], area=_area_of(store, entity), via=best[2])


def mail_senders(who: str, store: Optional[OntologyStore] = None) -> Optional[Tuple[str, List[str]]]:
    """For "emails from <who>": (how to say it, address patterns), when
    about-me has addresses for them. "Maya's school" and "Maya's teacher"
    follow the links; None leaves the search as it was."""
    store = _store(store)
    text = (who or "").strip()
    if not text or not store.entities():
        return None
    target = store.resolve(text)
    if target is None:
        return None
    lowered = text.lower()
    if target.type == "person" and re.search(r"\bschool\b", lowered):
        schools = store.related(target, "attends")
        if not schools:
            return None
        found = [a for s in schools for a in addresses(store, s)]
        return (f"{schools[0].name}", found) if found else None
    if target.type == "person" and re.search(r"\bteacher\b", lowered):
        found = [m.lower() for f in store.facts(target, "teacher") for m in _EMAIL.findall(f.value)]
        name = next((f.value.split(",")[0].strip() for f in store.facts(target, "teacher")), "")
        return (f"{target.name}'s teacher" + (f" ({name})" if name else ""), found) if found else None
    found = addresses(store, target)
    return (target.name, found) if found else None


def search_linked(who: str, *, unread_only: bool = False, days_back: int = 180, limit: int = 10,
                  account: str = "", store: Optional[OntologyStore] = None) -> Optional[Tuple[str, List[Any]]]:
    """Mail from everyone about-me links to *who*, newest first; None when
    about-me has no addresses for them."""
    found = mail_senders(who, store)
    if found is None:
        return None
    label, patterns = found
    from shield.connectors.apple_mail_search import search_messages

    store = _store(store)
    seen, refs = set(), []
    for pattern in patterns:
        plain = _plain(pattern) if not pattern.startswith("@") else pattern
        shared = _shared(plain)
        # A shared service tags addresses per message and sends for many
        # senders: look at its recent mail and keep what names them.
        term = "@" + plain.rpartition("@")[2] if shared else plain
        for ref in search_messages("", sender=term, account=account, unread_only=unread_only,
                                   days_back=days_back, limit=25 if shared else limit):
            if ref.row_id in seen:
                continue
            if shared:
                link = link_sender(ref.sender, getattr(ref, "sender_name", ""), store)
                if not link.found or link.entities[0].name != label:
                    continue
            seen.add(ref.row_id)
            refs.append(ref)
    refs.sort(key=lambda r: r.received, reverse=True)
    return label, refs[:limit]


_PERSONAL = {"gmail.com", "googlemail.com", "yahoo.com", "icloud.com", "me.com", "mac.com", "outlook.com",
             "hotmail.com", "live.com", "aol.com", "proton.me", "protonmail.com"}
# Services that send mail for many schools, clubs and shops: their domain
# isn't one sender's, so only the exact address is suggested.
_SHARED = {"parentsquare.com", "iclasspro.com", "schoolmessenger.com", "remind.com", "classdojo.com", "bloomz.net",
           "konstella.com", "signupgenius.com", "sendgrid.net", "mailchimp.com", "mcsv.net", "constantcontact.com",
           "amazonses.com", "mailgun.org", "mandrillapp.com", "hubspotemail.net", "squarespace.com", "jackrabbitclass.com"}
_SENDING = {"mg", "e", "em", "email", "emails", "mail", "mailer", "mailing", "ses", "news", "newsletter", "info",
            "notify", "notification", "notifications", "bounce", "send", "marketing", "comms", "reply", "noreply"}


def _tokens(text: str) -> List[str]:
    return re.findall(r"[a-z0-9]+", (text or "").lower().replace("'s", ""))


def _their_name(display: str, entity: Entity, store: OntologyStore) -> bool:
    """Is the sender name *display* this entity's own name? A person: only
    their name's words (an initial is fine), so "Maya's Collection by
    Portrait Co" isn't Maya. A school or organisation: all of its name's
    words, and a one-word name only on its own, so "The Home Depot" isn't
    a place called Home."""
    shown = [t for t in _tokens(display) if t not in ("the", "via", "from", "team")]
    if not shown:
        return False
    names = [entity.name] + [alias for alias, e in store.names() if e.id == entity.id]
    if entity.type == "person":
        allowed = {t for n in names for t in _tokens(n)}
        return all(t in allowed or len(t) == 1 for t in shown) and any(len(t) > 1 for t in shown)
    own = [t for t in _tokens(entity.name) if t != "the"]
    if len(own) == 1:
        before_via = [t for t in _tokens(display.lower().split(" via ")[0]) if t != "the"]
        return before_via == own
    return all(t in shown for t in own)


def _suggested_value(address: str, display: str, entity: Entity) -> str:
    """An exact address unless the domain is clearly that sender's own."""
    address = _plain(address)
    domain = address.split("@", 1)[1]
    labels_ = domain.split(".")
    base = ".".join(labels_[-2:])
    if (entity.type == "person" or domain in _PERSONAL or base in _SHARED or " via " in f" {display.lower()} "
            or (len(labels_) > 2 and labels_[0] in _SENDING) or address.split("@", 1)[0] in _SENDING):
        return address
    return "@" + domain


def suggest_senders(senders: List[Tuple[str, str]], store: Optional[OntologyStore] = None) -> List[Dict[str, str]]:
    """Senders (address, display name) whose name is an entity's own name in
    about-me but who aren't linked yet: [{"who", "value", "seen"}]. Only
    sender names and addresses are compared; nothing is added until you
    approve it."""
    store = _store(store)
    out: Dict[Tuple[str, str], Dict[str, str]] = {}
    for address, display in senders:
        address = (address or "").strip().lower()
        if not _EMAIL.fullmatch(address) or link_sender(address, display, store).found:
            continue
        for entity in store.mentioned(display or ""):
            if entity.is_me or entity.type in ("store", "place") or not _their_name(display, entity, store):
                continue
            value = _suggested_value(address, display, entity)
            out.setdefault((entity.name, value), {"who": entity.name, "value": value, "seen": display.strip() or address})
            break
    return list(out.values())


# -- calendar ------------------------------------------------------------------------


def _stem(word: str) -> str:
    """"swimming", "swimmer", "swim" -> "swim"; "dancing", "dance" -> "danc"."""
    word = word.lower().removesuffix("'s").strip("'")
    for suffix in ("ings", "ing", "ers", "er", "es", "s", "e"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            word = word[: -len(suffix)]
            break
    if len(word) >= 4 and word[-1] == word[-2] and word[-1] not in "aeiouls":
        word = word[:-1]
    return word


def _words(text: str) -> set:
    return {_stem(w) for w in re.findall(r"[a-z][a-z']+", (text or "").lower()) if len(w) >= 4 and w not in _STOP}


_FAMILY = (r"dad|daddy|father|mom|mommy|mum|mother|parents?|brother|sister|sibling|son|daughter|grandma|grandpa|"
           r"grandmother|grandfather|granny|nana|nani|nanna|thatha|paati|uncle|aunt|auntie|cousin|niece|nephew|"
           r"in-?laws?|father-in-law|mother-in-law|husband|wife|amma|appa")


def _relatives(store: OntologyStore, text: str) -> Tuple[List[int], str]:
    """People named only as someone's relative ("Jordan's dad's birthday",
    "Jordan Dad birthday"): their ids, and how to say it."""
    lowered = (text or "").lower().replace("’", "'")
    ids, said = [], ""
    for name, entity in store.names():
        if entity.type != "person":
            continue
        m = re.search(rf"(?<![\w']){re.escape(name.lower())}(?:'s)?\s+({_FAMILY})(?:'s)?\b", lowered)
        if m and entity.id not in ids:
            ids.append(entity.id)
            said = said or f"{entity.name}'s {m.group(1)}"
    return ids, said


def link_event(title: str, location: str = "", day: Optional[date] = None, store: Optional[OntologyStore] = None) -> Link:
    """What in about-me a calendar event is about."""
    store = _store(store)
    if not store.entities():
        return Link()
    text = f"{title} {location}"
    relative_ids, relative = _relatives(store, title)
    mentioned = [e for e in store.mentioned(text) if e.id not in relative_ids]
    people = {e.name.lower() for e in store.entities("person")} | {n.lower() for n, e in store.names() if e.type == "person"}
    name_words = {w for name in people for w in name.split()}
    name_words = {_stem(w) for w in name_words}
    event_words = _words(title) - name_words
    named = {e.name for e in mentioned}
    best: Optional[Tuple[float, Responsibility]] = None
    for r in store.responsibilities():
        shared = event_words & (_words(r.title) - name_words)
        at_its_place = bool(r.place) and r.place in named  # "Little Fish Swim School" -> the swim responsibility
        if not shared and not at_its_place:
            continue
        score = len(shared) + (2.0 if at_its_place else 0.0)
        score += 1.0 if day is not None and _resp_due(store, r, day) else 0.0
        if r.for_whom and any(e.name == r.for_whom for e in mentioned):
            score += 0.5
        if best is None or score > best[0]:
            best = (score, r)
    responsibility = best[1] if best else None
    place = None
    if responsibility is not None and responsibility.place:
        place = store.resolve(responsibility.place)
    if place is None:
        place = next((e for e in mentioned if e.type in ("place", "school", "organization", "store")), None)
    entities = list(mentioned)
    if responsibility is not None and responsibility.for_whom:
        who = store.resolve(responsibility.for_whom)
        if who is not None and all(e.id != who.id for e in entities):
            entities.append(who)
    if place is not None and all(e.id != place.id for e in entities):
        entities.append(place)
    address = next((f.value for f in store.facts(place, "address") if f.value), "") if place is not None else ""
    area = responsibility.area if responsibility is not None and responsibility.area else ""
    if not area:
        area = next((a for a in (_area_of(store, e) for e in entities) if a), "")
    via = "title" if responsibility is not None or any(e.name.lower() in title.lower() for e in entities) or relative else "location"
    if not entities and responsibility is None and not relative:
        return Link()
    if relative and not area:
        area = "family"
    return Link(entities, responsibility, place, address, area, via, relative)


def _resp_due(store: OntologyStore, r: Responsibility, day: date) -> bool:
    row = store._conn.execute("SELECT * FROM responsibilities WHERE id = ?", (r.id,)).fetchone()
    return bool(row) and _due_on(row, day)


def enrich_event(doc: Any, store: Optional[OntologyStore] = None) -> Any:
    """Add what about-me knows to a calendar event (in place; never raises).
    metadata["about"] gets the link; an empty location gets the place's
    address (marked location_from = "about-me")."""
    try:
        meta = doc.metadata if doc.metadata is not None else {}
        if "about" in meta:
            return doc
        from datetime import datetime

        day = None
        try:
            day = datetime.fromisoformat(str(meta.get("start", ""))[:19]).date()
        except ValueError:
            pass
        link = link_event(doc.title or "", str(meta.get("location") or ""), day, store)
        if not link.found:
            meta["about"] = {}
            return doc
        meta["about"] = {
            "people": [e.name for e in link.entities if e.type == "person"],
            "responsibility": link.responsibility.title if link.responsibility else "",
            "place": link.place.name if link.place else "",
            "area": link.area,
            "relative": link.relative,
        }
        if not str(meta.get("location") or "").strip() and link.address:
            meta["location"] = f"{link.place.name}, {link.address}" if link.place else link.address
            meta["location_from"] = "about-me"
        doc.metadata = meta
    except Exception:  # noqa: BLE001 - linking never breaks the calendar
        pass
    return doc
