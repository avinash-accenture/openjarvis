# Your three assistants

SHIELD's chat screen offers three assistants. Each works by text, talk mode
or Siri, and each has its own page in the menu.

## Daily briefing (menu → Briefing)

Your calendar, birthdays and important mail, read to you in Serena's voice.

- Runs every day at the time on the Briefing page (9:10 by default). Change
  the time there and tap **Save**.
- **Make a new briefing now** builds one on demand. It takes a few minutes;
  the Mac shows a notification when it's ready.
- Today's briefing (text and **Play**) is on the Briefing page and on the
  empty chat screen.
- It covers **all mail that arrived in the last 24 hours, read or unread**,
  wherever it is now (Inbox, Archive or your own folders), leaving out Sent,
  Drafts, Junk and Trash. For Inbox only:
  `shield config set mail.briefing_scope inbox`. `shield mail doctor --days 1`
  shows the counts per account.

## Notes (menu → Notes)

Quick things to jot down: your words, stored only on the Mac.

- "Note: call the plumber about the leak"
- "Take a note that the WiFi router is in the hall cupboard"
- "Jot down: parking is on level 3"
- "What did I note about the plumber?" / "Show my notes"

On the Notes page you can write, search, pin, edit and delete notes. In
Terminal: `shield notes add|list|search|delete`.

Notes are different from **Memory**. "Remember that…" stores a lasting fact
about you that SHIELD uses in conversations (your sister's city, how you
like briefings). "Note…" saves something for you to look up later; SHIELD
reads notes only when you ask. Neither keeps passwords or account numbers.

## Reminders (in Apple Reminders)

- "Remind me to call mum tomorrow at 6pm"
- "Remind me in 20 minutes to check the oven"
- "Remind me to pay rent on Friday" (9 am that day)
- "Remind me to take the bins out tonight" (8 pm)

SHIELD understands the time directly and prepares the reminder. As with
every action, it's added to Apple Reminders when you **approve** it from
the bell (or `shield actions approve <id>`). If SHIELD can't tell the time
for sure, the assistant asks instead of guessing.

**Optional: skip the approval for reminders you ask for yourself.**

```bash
shield config set actions.auto_approve_reminders true
```

Then "remind me…" adds the reminder straight away. This applies only to
reminders, only when your own message asked for one, and never when SHIELD
read an email in the same conversation turn. Emails and calendar changes
always need your approval. Each auto-approved reminder is recorded in the
actions log as "auto-approve".
