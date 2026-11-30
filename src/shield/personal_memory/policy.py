# ruff: noqa: E501
"""What SHIELD may remember, and how much to trust it.

Allowed: useful, lasting context. Preferences ("keep answers short"),
people ("Priya is my sister"), projects, decisions, routines and
commitments.

Never stored: secrets and identifiers that would be dangerous if the Mac
were compromised. Passwords and PINs, API keys and tokens, card numbers,
bank account and routing numbers, government ID numbers, one-time codes.

Stored only when you say so yourself, marked sensitive, and never brought
into a conversation automatically: health, religion, sexuality and
political views. These are retrieved only when you ask about them.

Trust: a memory is *active* (used in answers) only when you stated it
yourself: you asked SHIELD to remember it, or added it in the app or
Terminal. Anything the assistant inferred, and anything that came up after
SHIELD read an email, starts as a *suggestion* for you to accept or delete.
Email text can never create a trusted memory directly.
"""

from __future__ import annotations

import re
from typing import Optional

CATEGORIES = (
    "preference",
    "person",
    "project",
    "decision",
    "routine",
    "commitment",
    "fact",
)

MAX_TEXT = 500

#: The user's own message asks SHIELD to remember something.
REMEMBER_REQUEST = re.compile(
    r"\b(remember|don'?t forget|do not forget|keep in mind|make a note|"
    r"note that|take note|for future reference|from now on|going forward)\b",
    re.IGNORECASE,
)
#: The user's own message asks SHIELD to forget something.
FORGET_REQUEST = re.compile(
    r"\b(forget|delete|remove|erase|stop remembering|don'?t remember)\b",
    re.IGNORECASE,
)
#: Standing instructions are kept in every conversation (pinned).
STANDING = re.compile(
    r"\b(always|never|from now on|going forward|call me|my name is|"
    r"i prefer|prefer that you|please (?:don'?t|do not))\b",
    re.IGNORECASE,
)

_SECRET_PATTERNS = [
    (
        r"\b(password|passcode|passphrase|pin(?: code| number)?)\b\s*(?:is|:|=)",
        "a password or PIN",
    ),
    (
        r"\b(api[ _-]?key|secret key|access token|auth token|bearer)\b",
        "an API key or token",
    ),
    (
        r"\b(sk|pk|rk)[-_][A-Za-z0-9_-]{16,}\b|\bghp_[A-Za-z0-9]{20,}\b|\bAKIA[0-9A-Z]{16}\b",
        "an API key or token",
    ),
    (
        r"\b(routing number|account number|iban|swift code|sort code)\b",
        "a bank account number",
    ),
    (
        r"\b\d{3}-\d{2}-\d{4}\b|\b(ssn|social security number|passport number|driver'?s licen[cs]e number)\b",
        "a government ID number",
    ),
    (
        r"\b(one[- ]time (?:code|password)|otp|verification code|2fa code|security code)\b",
        "a one-time code",
    ),
    (r"\b(cvv|cvc|security code on)\b", "card details"),
]
_SENSITIVE_TOPICS = re.compile(
    r"\b(diagnos\w*|medication|prescri\w*|therapy|therapist|illness|disease|"
    r"cancer|hiv|pregnan\w*|mental health|depress\w*|anxiety|religio\w*|"
    r"sexual\w*|gay|lesbian|bisexual|transgender|political|vote[sd]? for)\b",
    re.IGNORECASE,
)


def _luhn_card(text: str) -> bool:
    for match in re.finditer(r"(?:\d[ -]?){13,19}", text):
        digits = [int(d) for d in re.sub(r"\D", "", match.group(0))]
        if not 13 <= len(digits) <= 19:
            continue
        total = 0
        for index, digit in enumerate(reversed(digits)):
            if index % 2:
                digit *= 2
                if digit > 9:
                    digit -= 9
            total += digit
        if total % 10 == 0:
            return True
    return False


def refusal(text: str) -> Optional[str]:
    """Why this must not be stored, or None if it may be."""
    if not text.strip():
        return "There is nothing to remember."
    if len(text) > MAX_TEXT:
        return f"That's too long to remember (keep it under {MAX_TEXT} characters)."
    for pattern, what in _SECRET_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            return (
                f"That looks like {what}. SHIELD never stores secrets; keep "
                "them in Passwords or Keychain."
            )
    if _luhn_card(text):
        return "That looks like a card number. SHIELD never stores card numbers."
    return None


def is_sensitive(text: str) -> bool:
    return bool(_SENSITIVE_TOPICS.search(text))


def guess_category(text: str) -> str:
    lowered = text.lower()
    if re.search(
        r"\b(prefer|like|love|hate|dislike|always|never|call me|please)\b", lowered
    ):
        return "preference"
    if re.search(
        r"\b(my (wife|husband|partner|son|daughter|mom|mum|mother|dad|father|sister|brother|boss|friend|manager|colleague|doctor|landlord)|is my)\b",
        lowered,
    ):
        return "person"
    if re.search(r"\b(project|working on|launch|deadline|migration)\b", lowered):
        return "project"
    if re.search(r"\b(decided|decision|we chose|going with)\b", lowered):
        return "decision"
    if re.search(
        r"\b(every (day|morning|week|monday|tuesday|wednesday|thursday|friday|saturday|sunday)|usually|routine|weekly|daily)\b",
        lowered,
    ):
        return "routine"
    if re.search(
        r"\b(promised|owe|committed|agreed to|need to|have to|due)\b", lowered
    ):
        return "commitment"
    return "fact"


def normalize(text: str) -> str:
    """Comparable form, for spotting duplicates."""
    return re.sub(r"[^a-z0-9 ]", "", re.sub(r"\s+", " ", text.lower())).strip()
