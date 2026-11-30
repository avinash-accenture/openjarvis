# Memory: what SHIELD remembers about you

SHIELD can remember useful, lasting context (your preferences, the people
in your life, projects, decisions, routines and commitments) and bring it up
when it's relevant. Everything stays on your Mac in
`~/.shield/personal_memory.db`, and you can see, change or delete all of it.

## Using it

In the chat (Mac, iPhone, Siri or Terminal):

- "Remember that my sister Priya lives in Boston"
- "Remember that I prefer briefings under two minutes"
- "Call me Avi from now on"
- "What do you remember about Priya?" / "What do you know about me?"
- "Forget about Priya", or "forget k3" for one specific memory

When a memory helps answer a question, SHIELD cites it like `[k3]` and says
when you told it. Memories are treated as **history, not fact**: "on Nov 30
you told me you prefer short briefings" may no longer be true, and if you
say otherwise SHIELD believes you and can update it.

**Memory page** (sidebar → Memory): add, search, edit (earlier wordings are
kept as history), pin (use it in every conversation), and delete. Terminal:

```bash
shield memories list
```
```bash
shield memories add "I'm vegetarian"
```

Also `search`, `edit k3 "…"`, `pin k3`, `accept k3`, `forget k3`,
`export` (all as JSON) and `clear`.

## What it will and won't keep

| | |
|---|---|
| **Kept** | Preferences, people, projects, decisions, routines, commitments. |
| **Never kept** | Passwords and PINs, API keys and tokens, card numbers, bank account and routing numbers, government ID numbers, one-time codes. SHIELD refuses and suggests Passwords or Keychain. |
| **Kept only if you say so, and only used when you ask** | Health, religion, sexuality, political views. These are marked sensitive and never added to a conversation automatically. |

## Trust

- A memory is **active** (used in answers) only when **you** stated it: you
  said "remember…", or added it on the Memory page or in Terminal.
- Anything SHIELD infers by itself is a **suggestion**. It isn't used until
  you tap **Keep** on the Memory page.
- **Email can never create a trusted memory.** If SHIELD read an email in
  the same turn, whatever it wants to remember becomes a suggestion marked
  "From an email", even if your message said "remember". Suggestions never
  reach the assistant's context.
- SHIELD deletes a memory only when your own message asks it to forget.
- Every change is recorded in `~/.shield/logs/memory.jsonl` (what happened
  and when, not the text), hash-chained like the actions log.

Up to 5 memories join each conversation: pinned ones, plus the ones that
match your question. Matching is by words, with a small list of related
everyday words ("food" finds "vegetarian"), so phrase memories plainly.

## Settings

```bash
shield config set memories.enabled false        # turn memory off entirely
```
```bash
shield config set memories.auto_context false   # only when you ask about it
```
```bash
shield config set memories.max_context 3
```
