# ruff: noqa: E501
"""Shopping lists: names, phrasing, the store and its change log."""

import pytest

from shield.lists import names
from shield.lists.commands import handle, split_items


@pytest.mark.parametrize(
    "spoken,expected",
    [
        ("costco", "Costco"),
        ("Costco list", "Costco"),
        ("traders joe", "Trader Joe's"),
        ("trader joes", "Trader Joe's"),
        ("TJ's", "Trader Joe's"),
        ("tjs", "Trader Joe's"),
        ("Patel Bros", "Patel Brothers"),
        ("patel", "Patel Brothers"),
        ("my grocery list", ""),
        ("the shopping list", ""),
        ("wegmans", None),
    ],
)
def test_resolve(spoken, expected):
    assert names.resolve(spoken, [], names._Defaults()) == expected


def test_split_keeps_pairs_together():
    assert split_items("milk, eggs and mac and cheese") == ["milk", "eggs", "mac and cheese"]
    assert split_items("ghee & toor dal plus rice") == ["ghee", "toor dal", "rice"]


def test_costco_question(store):
    assert handle("what do I need to buy from Costco?", store=store).text == "Your Costco list is empty."
    reply = handle("add milk, eggs and paper towels to Costco", store=store)
    assert reply.text == "Added milk, eggs and paper towels to Costco."
    assert reply.changed
    reply = handle("Hey Sam, what do I need to buy from Costco?", store=store)
    assert reply.text == "From Costco you need 3 things: milk, eggs and paper towels."


@pytest.mark.parametrize(
    "said,where",
    [
        ("add bananas to the traders joe list", "Trader Joe's"),
        ("put ghee on my Patel Bros list.", "Patel Brothers"),
        ("we need olive oil from Costco", "Costco"),
        ("I need to buy coriander at Patel", "Patel Brothers"),
        ("add dish soap to my grocery list", "Groceries"),
        ("we're out of dish soap", "Groceries"),
        ("add nails to the Home Depot list", "Home Depot"),
        ("add Amul milk to buy from Costco", "Costco"),
        ("Ask Sam to add Amul milk to buy from Costco", "Costco"),
        ("to add Amul milk to buy at Costco", "Costco"),
        ("add Amul paneer for Patel Brothers", "Patel Brothers"),
        ("add bananas from trader joes", "Trader Joe's"),
        ("add eggs to the shopping list for Costco", "Costco"),
    ],
)
def test_adding(store, said, where):
    reply = handle(said, store=store)
    assert reply is not None and reply.kind == "add", said
    assert [i.list for i in store.items()] == [where]


def test_no_duplicates_and_ticked_items_come_back(store):
    handle("add milk to Costco", store=store)
    assert handle("add Milk to costco", store=store).text == "Milk is already on the Costco list."
    handle("I bought the milk", store=store)
    assert store.items("Costco", include_done=False) == []
    handle("add milk to Costco", store=store)
    assert len(store.items("Costco")) == 1 and not store.items("Costco")[0].done


def test_ticking_off(store):
    handle("add eggs to Costco", store=store)
    handle("add bananas to Trader Joe's", store=store)
    assert handle("I bought the eggs", store=store).text == "Ticked off eggs from Costco."
    assert handle("cross off banana", store=store).text == "Ticked off bananas from Trader Joe's."
    assert handle("cross off kale", store=store).text == "Kale isn't on your lists."
    assert handle("I got an email from Bob", store=store) is None


def test_overview_of_all_lists(store):
    handle("add milk to Costco", store=store)
    handle("add ghee to Patel", store=store)
    handle("we're out of soap", store=store)
    text = handle("what do I need to buy?", store=store).text
    assert text == (
        "You need 3 things: from Costco, milk; from Patel Brothers, ghee; "
        "on your Groceries list, soap."
    )


@pytest.mark.parametrize(
    "said",
    [
        "add lunch with Bob to my calendar",
        "add lunch with Bob at Olive Garden",
        "add dentist on Friday at 3",
        "add dentist on Friday",
        "what's on Saturday?",
        "show my notes",
        "add call mum to my reminders",
        "what is the weather this saturday",
    ],
)
def test_leaves_other_questions_alone(store, said):
    assert handle(said, store=store) is None


def test_unknown_shop(store):
    assert handle("do I need anything from Wegmans?", store=store).text == "You don't have a Wegmans list."


def test_clear(store):
    handle("add milk, eggs to Costco", store=store)
    assert handle("clear my Costco list", store=store).text == "Cleared 2 things from the Costco list."
    assert store.items("Costco") == []


def test_change_log_catch_up(store):
    start = store.head()
    store.add("Costco", ["milk"], "priya")
    item = store.items("Costco")[0]
    store.set_done(item.id, True, "you")
    batch = store.changes_since(start)
    assert not batch["reset"]
    assert [c["data"]["done"] for c in batch["changes"]] == [False, True]
    assert batch["changes"][0]["data"]["added_by"] == "priya"
    assert batch["changes"][1]["data"]["done_by"] == "you"
    assert store.changes_since(batch["seq"])["changes"] == []
    assert store.changes_since(batch["seq"] + 50)["reset"]


def test_edit_conflict(store):
    from shield.lists.store import Conflict

    store.add("Costco", ["milk"])
    item = store.items("Costco")[0]
    store.edit(item.id, "2% milk", version=item.version)
    with pytest.raises(Conflict):
        store.edit(item.id, "whole milk", version=item.version)


@pytest.mark.parametrize(
    "said",
    [
        "read my list from Costco",
        "Sam, read my list from Costco",
        "read my Costco list",
        "what's on the list for Costco?",
        "show me my shopping list for costco",
    ],
)
def test_reading_a_shop_list(store, said):
    store.add("Costco", ["milk"])
    assert handle(said, store=store).text == "From Costco you need 1 thing: milk."


@pytest.mark.parametrize(
    "said",
    [
        "What\u2019s on my Costco list?",
        "Read my Costco list.",
        "Costco list.",
        "What do I still need to buy at Costco today",
        "Read me what I need to get at Costco please.",
        "Costco shopping, what do I need",
    ],
)
def test_dictated_list_questions(store, said):
    store.add("Costco", ["milk"])
    assert handle(said, store=store).text == "From Costco you need 1 thing: milk."


@pytest.mark.parametrize(
    "said",
    [
        "What time does Costco open?",
        "read my email from Costco",
        "When is my Costco appointment?",
        "what's the weather at Costco on Saturday",
    ],
)
def test_loose_questions_leave_other_things_alone(store, said):
    assert handle(said, store=store) is None
