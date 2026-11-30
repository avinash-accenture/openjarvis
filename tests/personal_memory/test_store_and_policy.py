"""Memory storage, policy (what may be kept) and retrieval accuracy."""

from __future__ import annotations

import pytest

from shield.actions import audit
from shield.personal_memory import MemoryRefused, policy


@pytest.mark.parametrize(
    "text",
    [
        "My Gmail password is hunter2",
        "the garage PIN: 4821",
        "my OpenAI api key is sk-abcdefghijklmnopqrstuv",
        "token ghp_abcdefghijklmnopqrstuvwxyz0123",
        "card 4111 1111 1111 1111 expires 09/29",
        "my SSN is 123-45-6789",
        "Chase routing number 021000021",
        "the verification code is 552901",
    ],
)
def test_secrets_are_never_stored(memory_store, text) -> None:
    with pytest.raises(MemoryRefused):
        memory_store.add(text, source="you", trusted=True)
    assert memory_store.list() == []


def test_ordinary_numbers_are_fine(memory_store) -> None:
    memory = memory_store.add(
        "My flat number is 1234 and I park in bay 17", source="you", trusted=True
    )
    assert memory.status == "active"


def test_sensitive_topics_are_marked_and_kept_out_of_auto_context(memory_store) -> None:
    memory = memory_store.add(
        "I take medication for my thyroid", source="you", trusted=True
    )
    assert memory.sensitive and not memory.pinned
    assert memory_store.search("thyroid medication", include_sensitive=False) == []
    assert memory_store.search("thyroid medication")[0].id == memory.id


def test_timestamps_provenance_duplicates_and_versions(memory_store) -> None:
    first = memory_store.add(
        "I prefer briefings under two minutes",
        source="you",
        trusted=True,
        provenance={"question": "remember that I prefer briefings under two minutes"},
    )
    assert first.created_at and first.provenance["question"].startswith("remember")
    assert first.category == "preference" and first.pinned
    again = memory_store.add(
        "I prefer  briefings under two minutes.", source="you", trusted=True
    )
    assert again.id == first.id and len(memory_store.list()) == 1

    changed = memory_store.update(
        first.id, "I prefer briefings under three minutes", source="you"
    )
    assert changed.text.endswith("three minutes")
    assert changed.versions[0]["text"] == "I prefer briefings under two minutes"
    assert (
        memory_store.search("two minutes") == []
        or "three" in memory_store.search("two minutes")[0].text
    )
    assert memory_store.search("briefings")[0].text.endswith("three minutes")


def test_suggestions_are_not_used_until_accepted(memory_store) -> None:
    memory = memory_store.add("Priya likes tulips", source="assistant", trusted=False)
    assert memory.status == "suggested"
    assert memory_store.search("tulips") == []
    assert memory_store.search("tulips", include_suggested=True)[0].id == memory.id
    memory_store.accept(memory.id)
    assert memory_store.search("tulips")[0].id == memory.id


def test_delete_removes_everything_and_logs_without_text(
    memory_store, tmp_path
) -> None:
    memory = memory_store.add(
        "My dentist is Dr Shah on Main St", source="you", trusted=True
    )
    memory_store.update(memory.id, "My dentist is Dr Shah on Elm St", source="you")
    memory_store.delete(memory.id)
    assert memory_store.get(memory.id) is None
    assert memory_store.search("dentist") == []
    assert (
        memory_store._conn.execute("SELECT COUNT(*) FROM memory_versions").fetchone()[0]
        == 0
    )
    log = (tmp_path / "memory.jsonl").read_text()
    assert "Shah" not in log
    assert [e["event"] for e in audit.read(tmp_path / "memory.jsonl")] == [
        "created",
        "updated",
        "deleted",
    ]
    assert audit.verify(tmp_path / "memory.jsonl")[0]


MEMORIES = [
    "My sister Priya lives in Boston",
    "I prefer briefings under two minutes",
    "My manager is Dana Lee",
    "We decided to move the Q3 launch to October",
    "I go to the gym every Tuesday and Thursday morning",
    "I promised Sam I would review his deck by Friday",
    "My landlord is Mr Patel and the lease renews in March",
    "I'm vegetarian",
    "My son Arjun plays soccer on Saturdays",
    "I'm working on the website migration project",
    "Call me Avi",
    "My doctor is Dr Kim at Main Street Clinic",
]

QUESTIONS = [
    ("Where does Priya live?", "Priya"),
    ("Who is my manager?", "Dana"),
    ("When is the launch now?", "Q3 launch"),
    ("What did I promise Sam?", "review his deck"),
    ("When does my lease renew?", "lease renews"),
    ("Book a restaurant, any food restrictions?", "vegetarian"),
    ("When does Arjun have soccer?", "Arjun"),
    ("How is the migration going?", "website migration"),
    ("Which days do I go to the gym?", "gym"),
    ("Who is my doctor?", "Dr Kim"),
    ("How long should my briefing be?", "briefings"),
    ("What's my landlord's name?", "Patel"),
]


def test_retrieval_accuracy(memory_store) -> None:
    for text in MEMORIES:
        memory_store.add(text, source="you", trusted=True)
    hits = 0
    for question, expected in QUESTIONS:
        found = memory_store.search(question, limit=3)
        if found and expected in found[0].text:
            hits += 1
    assert hits == len(QUESTIONS), f"top-1 accuracy {hits}/{len(QUESTIONS)}"
    # Unrelated questions bring back nothing rather than noise.
    assert memory_store.search("What is 17 times 23?") == []


def test_category_guesses() -> None:
    assert policy.guess_category("I prefer tea") == "preference"
    assert policy.guess_category("Dana is my manager") == "person"
    assert policy.guess_category("We decided to go with Postgres") == "decision"
    assert policy.guess_category("I go swimming every Monday") == "routine"
