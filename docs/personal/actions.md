# Actions: SHIELD prepares, you approve

SHIELD can draft and send email, add and change calendar events, and set
reminders. It never does any of these by itself: it **proposes** the action,
and nothing happens until **you** approve it.

## Using it

Ask in the chat, on the iPhone, with Siri or in Terminal:

- "Email Sam that I'm running 10 minutes late"
- "Reply to the landlord's email saying I'll renew"
- "Schedule lunch with Priya on Friday at noon at Café Rose"
- "Move my dentist appointment to Thursday at 9"
- "Remind me to call mum tomorrow at 6pm"

SHIELD answers that the action is ready for your approval. Then:

- **App (Mac or iPhone):** the bell at the top right shows the count and
  opens by itself when something new arrives. Each card shows exactly what
  will happen: the full email, the event times, or the change from old to
  new. Tap **Send** (or **Approve**), then confirm. **Cancel** discards it.
  **Actions** in the sidebar lists everything, with recent history.
- **Terminal:**
  ```bash
  shield actions list
  ```
  ```bash
  shield actions approve A1B2C3
  ```
  `approve` shows the action and asks before doing it. Also:
  `shield actions show ID`, `shield actions cancel ID` and
  `shield actions log`.

Emails are prepared as **drafts** unless you clearly ask SHIELD to send. A
draft opens in Mail for you to edit and send yourself.

## What keeps it safe

| Protection | How |
|---|---|
| The model can't act | Its tools only *propose*. There is no tool that approves, sends or executes. |
| The model can't fake an approval | Approval happens only through the app's button (an authenticated request the model cannot make) or `shield actions approve`. Typing "yes, approve" in the chat does nothing. |
| You approve exactly what you saw | Approval carries the action's content fingerprint. Proposals can't be edited; a change means a new proposal. |
| No accidental double sends | Approving is a single atomic step: a double tap, two devices or a retried request can only run it once. If SHIELD is interrupted mid-way, the action is marked "interrupted, check before retrying" and is never re-run automatically. An identical action repeated within an hour is flagged. |
| Emails can't give orders | Email text is treated as untrusted. If SHIELD read an email just before proposing something, or your own message didn't ask for an action, the card warns you. Recipients you've never exchanged email with are flagged. |
| No code injection | Email text is passed to Mail as plain values, never as script. |
| Old proposals die | Unapproved proposals expire after 24 hours. The morning briefing mentions any still waiting, and `shield actions list` shows ones that expired in the last three days. |
| Everything is recorded | `~/.shield/logs/actions.jsonl` records every proposal and decision (without email bodies), hash-chained: `shield actions log --verify` detects edits. |
| You choose what's possible | `[actions]` in `config.toml` turns kinds on or off. |

What SHIELD still can't do: delete anything, or act without asking.

## First-time permissions (on the Mac)

The first approved action of each kind asks macOS for permission:

- **Mail:** "Terminal (or python) wants to control Mail" → **OK**.
  Settings: System Settings → Privacy & Security → **Automation**.
- **Calendar:** already granted for reading (full access covers changes).
- **Reminders:** System Settings → Privacy & Security → **Reminders**.

Approvals from the iPhone run in the background server, so allow the same
program there (the Python path from `readlink -f .venv/bin/python`). Check
the state with:

```bash
shield actions doctor
```

## Approved, but the event isn't on my calendar

After approval the card (and `shield actions list --all`) says what happened:

- **"Added 'Dentist' on Fri Dec 18, 3:00 PM to your Home calendar (iCloud)."**
  The event is there. If you don't see it, that calendar is probably hidden
  on your phone (Calendar app → Calendars) or the account hasn't synced yet.
- **"… That calendar is only on this Mac"**: it went to an "On My Mac"
  calendar, which never reaches your iPhone. Pick a synced one.
- **"Failed — nothing happened"** with an access message: the background
  server isn't allowed to change Calendar. Follow the message, restart
  SHIELD, and approve again.

See where new events go, and which calendars SHIELD can add to:

```bash
shield calendar doctor
```

Send them to a calendar that syncs to your phone (the name as Calendar shows it):

```bash
shield config set calendar.default_calendar Family
```

You can also name one when asking: "add dentist on Friday at 3pm on my
Family calendar".

## Settings

Change them with `shield config set` (safer than editing the file by hand):

```bash
shield config set actions.email_send false
```

| Setting | Default | Meaning |
|---|---|---|
| `actions.enabled` | `true` | `false`: SHIELD can't even propose actions |
| `actions.email_drafts` | `true` | Drafts that open in Mail |
| `actions.email_send` | `true` | `false`: drafts only; you send them yourself |
| `actions.calendar` | `true` | New events and changes to events |
| `actions.reminders` | `true` | Apple Reminders |
| `actions.expire_hours` | `24` | Unapproved proposals expire |
| `calendar.default_calendar` | empty | Calendar for new events; empty uses the macOS default |

If you edit `~/.shield/config.toml` by hand and SHIELD reports it can't read
it, run `shield config check --fix`. It repairs curly quotes from pasting and
keeps a `.bak` copy.
