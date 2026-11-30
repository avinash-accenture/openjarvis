"""Controlled actions: the model proposes, only the user approves.

How it stays safe:

* The model has tools that *propose* an action (an email, a calendar event,
  a change to an event, a reminder). A proposal is stored and nothing else
  happens. There is no tool that approves or executes.
* Approval comes only from the user: the Approve button in the app (an
  authenticated API call the model cannot make) or ``shield actions
  approve`` in Terminal. Chat messages, including "yes, approve it", are
  never treated as approval.
* An approval names the exact proposal it approves (its id and content
  hash), so a proposal cannot be swapped after it was shown.
* Each approval executes at most once: the state change to "executing" is
  atomic, finished actions can't run again, and an action interrupted
  mid-way is marked "unknown" and never retried automatically.
* Every step is written to a local, hash-chained audit log.
"""

from shield.actions.store import (
    Action,
    ActionError,
    ActionStore,
    get_store,
)

__all__ = ["Action", "ActionError", "ActionStore", "get_store"]
