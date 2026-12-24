# ruff: noqa: E501
"""Instant replies to thanks, praise, greetings and goodbyes: no model.

"Oh my goodness, that's cool!" took the local model almost a minute to
answer on a CPU-only Mac. A message counts as small talk only when every
word is small-talk vocabulary and at least one says thanks, praise, hello
or goodbye. So "great, send it", "perfect, do it" and a bare "yes" (which
may answer a question Sam asked) still go where they did before.
"""

from __future__ import annotations

import re
import zlib
from typing import Optional

_THANKS = {"thanks", "thank", "thx", "ty", "appreciate", "appreciated", "cheers", "kudos", "grateful"}
_PRAISE = {"cool", "awesome", "great", "amazing", "nice", "neat", "perfect", "excellent", "brilliant", "wonderful",
           "fantastic", "impressive", "sweet", "love", "wow", "whoa", "goodness", "gosh", "omg", "bravo", "incredible",
           "fabulous", "helpful", "nailed", "yay", "best", "job", "beautiful", "superb", "outstanding", "genius", "smart", "lovely"}
_HELLO = {"hi", "hey", "hello", "hiya", "howdy", "morning", "afternoon", "evening"}
_BYE = {"bye", "goodbye", "night", "goodnight", "later", "cya"}
_FILLER = {
    "oh", "my", "god", "that", "that's", "thats", "it's", "its", "is", "was", "so", "very", "really", "super", "pretty",
    "it", "this", "you", "your", "you're", "youre", "much", "a", "lot", "good", "job", "work", "well", "done", "sam",
    "samantha", "haha", "hahaha", "lol", "ok", "okay", "got", "gotcha", "alright", "all", "right", "sure", "fine",
    "the", "best", "are", "yes", "yep", "yeah", "exactly", "correct", "indeed", "there", "see", "ya", "for", "now",
    "and", "just", "totally", "absolutely", "truly", "such", "an", "answer", "one", "again", "to", "me", "i", "too",
    "dear", "buddy", "friend", "have", "nice", "day", "good", "ah", "aw", "aww", "ooh", "wonderfully", "works",
}
_VOCAB = _THANKS | _PRAISE | _HELLO | _BYE | _FILLER
_QUESTION_START = re.compile(r"^(?:is|are|was|were|do|does|did|can|could|will|would|should|what|when|where|who|why|how|which)\b")

_REPLIES = {
    "thanks": ["You're welcome!", "Happy to help.", "Any time."],
    "praise": ["Glad that helped!", "Happy to help.", "Thank you! Anything else?"],
    "hello": ["Hi! What can I do for you?", "Hello! What do you need?"],
    "morning": ["Good morning! Ask for your briefing any time."],
    "bye": ["Bye for now.", "Talk soon."],
    "night": ["Good night!", "Good night. Sleep well."],
}


def reply(text: str) -> Optional[str]:
    """A short reply if *text* is only small talk, else None."""
    raw = (text or "").strip()
    if not raw or len(raw) > 120 or "?" in raw:
        return None
    lowered = raw.lower().replace("’", "'")
    words = re.findall(r"[a-z']+", lowered)
    words = [w.strip("'") for w in words if w.strip("'")]
    if not words or len(words) > 12 or _QUESTION_START.match(" ".join(words)):
        return None
    if any(w not in _VOCAB for w in words):
        return None
    found = set(words)
    if "well done" in " ".join(words):
        found.add("bravo")
    if found & {"night", "goodnight"}:
        kind = "night"
    elif found & _BYE:
        kind = "bye"
    elif found & _THANKS:
        kind = "thanks"
    elif "morning" in found and found & {"good", "morning"} == {"good", "morning"}:
        kind = "morning"
    elif found & _PRAISE:
        kind = "praise"
    elif found & _HELLO:
        kind = "hello"
    else:
        return None  # only fillers ("ok", "yes"): may answer Sam's question
    options = _REPLIES[kind]
    return options[zlib.crc32(lowered.encode()) % len(options)]
