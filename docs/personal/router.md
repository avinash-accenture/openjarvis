# How SHIELD routes a request

Every request is first matched against a list of known kinds of request
(the taxonomy). Each kind is handled by the cheapest thing that can:

| Tier | What answers | Examples |
|---|---|---|
| 0 | Plain code on the Mac, no model | Lists, notes, reminders, clearly stated events, calendar and mail lookups, weather, maths, about-me questions, life areas ("what's going on with school this week?"), mail from someone in about-me |
| 1 | One narrow model call (planned) | Summarise this email, is this urgent? |
| 2 | The local assistant (Ollama) | Anything not recognised |

Anything that changes something outside SHIELD (email, calendar,
reminders) still waits for your approval, whichever tier prepared it.

## See it

What would happen to a request (nothing is carried out):

```bash
shield router explain "add dentist on Friday at 3pm"
```

It also says what the about-me store, which is checked first, made of the
request. The last requests and what answered each:

```bash
shield router recent
```

Where the time goes: requests by intent and tier, with median times:

```bash
shield router stats
```

Requests that went to the model: candidates for new instant answers:

```bash
shield router misses
```

Names and private values from about-me.toml are masked ("[person 1]"), so
the list is safe to paste somewhere; `--show-names` shows them. See
[private labels](about-me.md#private-labels-what-may-appear-where).

## The trace

Each request is recorded in `~/.shield/logs/router.jsonl` (on this Mac,
readable only by you): the intent, the tier that answered, the time taken
and the model used. To keep the intent and timing but not the words:

```bash
shield config set router.trace_text false
```

To turn the trace off:

```bash
shield config set router.trace false
```

## The test set

`tests/router/requests.toml` holds over 200 realistic requests and the
intent each should get. All of them route correctly now; a request that
doesn't yet goes in `GAPS` in `tests/router/test_router.py`, with the reason.
Your own misses (`shield router misses`) are the best source of new ones.
