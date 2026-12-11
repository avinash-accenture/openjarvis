"""Shared lists: one shopping list per shop, plus any list you name.

Kept on the Mac in ~/.shield/lists.db. Every change is numbered so the app,
the phone and anyone you share the lists with see it live.
"""

from shield.lists.store import ListItem, ListRefused, ListsStore, get_store

__all__ = ["ListItem", "ListRefused", "ListsStore", "get_store"]
