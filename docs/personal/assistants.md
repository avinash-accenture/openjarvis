# Your assistants

Your assistant is called **Sam** (or **Samantha**). Start with her name if you
like: "Hey Sam, what's on tomorrow?", "What's 15% of 80, Samantha?". The name
is taken off before the question is answered, so quick answers stay quick.
In talk mode you can have her answer **only** when you say her name
(Settings → Voice → "Talk mode: answer only to Sam"), so other talk in the
room is ignored. "Bye Sam" ends talk mode. Different name:
`shield config set agent.assistant_name Jess` and
`shield config set agent.assistant_aliases Jessica`.

On the iPhone, name the Siri Shortcut **Sam** and say "Hey Siri, Sam".
A web app can't listen for "Hey Sam" with the screen locked; Siri can.

SHIELD's chat screen offers these assistants. Each works by text, talk mode
or Siri; the first three have their own page in the menu.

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

## Weather and your plans

- "Hey Sam, what's the weather this Saturday, and will it affect my plans?"
- "Will it rain tomorrow?" / "Weather in London on Friday"

Answered in about a second: the forecast for that day next to that day's
calendar, with a note on each plan the weather could touch (outdoor events
in rain, travel in snow or storms). Set your town once:

```bash
shield config set tools.weather.default_location "Boston, MA"
shield config set tools.weather.units imperial
```

**Forecast at your events.** Any event whose location is an address gets
the forecast for that town at the event's time, in calendar answers and in
the morning briefing:

> There is 1 upcoming event on Sun at 4:30p at Bass Pro Shops, Sayreville, NJ:
> Fishing. The forecast is 32°F with clear skies.

The town is read from the address ("Sayreville, NJ"). Events without an
address (Zoom, a meeting room), birthdays and anniversaries get none. Turn
it off with `shield config set tools.weather.event_weather false`.

The forecast comes from Open-Meteo (free, no account or key), up to 16 days
ahead. Only town names and coordinates are sent (never an event's title,
venue or street); your calendar and questions never leave the Mac. Nothing
is sent at all until you set your town.

## Reading your mail

- "Hey Sam, read my last sent email from Avi Gmail account"
- "What was the last email I sent to Priya?"
- "What's my latest email in my Work account?" / "Any unread email in Avi Gmail?"
- "Read my latest email from Allstate"

Accounts are called by the names `shield mail doctor` shows (set them with
`shield mail name`). "Read" reads the message out in full (without the quoted
earlier messages); "what did … say" gives a short summary. Sent mail comes
from each account's Sent folder (Gmail: messages from your own address).
