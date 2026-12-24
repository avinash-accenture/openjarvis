# About me: your people, places and responsibilities

SHIELD can know who's who in your life: your partner, your children, their
school and bus times, what each of you does, and what you're responsible
for. Sam then answers questions like these at once, without the model:

- "What time is Maya's bus?" / "When is my kid's bus coming home?"
- "Where does my daughter go to school?" / "When does school end?"
- "What does my wife do?" / "What's my wife's work schedule?"
- "Who's the decision maker?" / "Who is the primary contact for school?"
- "When's the bus on the 23rd?" (half days and school holidays count)
- "Who's Maya's teacher?", "What's her shoe size?", "Who can pick her up?", "Is my wife vegetarian?"
- "Who is Jordan?" / "Is Maya allergic to anything?"
- "What am I handling today?" / "What's on my plate today?"

Everything lives on your Mac only: `~/.shield/about-me.toml` (what you write)
and `~/.shield/ontology.db` (what SHIELD reads), both readable only by you.
Nothing about your family is in SHIELD's code or on GitHub.

## Fill it in

Create the file from the template:

```bash
shield about init
```

Open it in any text editor:

```bash
open -e ~/.shield/about-me.toml
```

Save it. That's all: SHIELD notices each save by itself (before Sam
answers a question about your people, and every 30 seconds for reminders).
A changed file is checked on a scratch copy first. If it has a mistake, the
previous version stays in use, your phone gets one notification, and
`shield about status` says what to fix.

```bash
shield about status
```

See what SHIELD now knows, or ask it something:

```bash
shield about show
```

```bash
shield about ask "when is the bus?"
```

Your about-me file is checked before the calendar and the model. To see
what it made of a question (who it recognised, and its answer if it had
one), and where the question went:

```bash
shield router explain "when do I pick up Maya this week?"
```

What answered your last few questions (`fast_path:about` is this file):

```bash
shield router recent
```

A person's first name is enough ("Maya" for "Maya Q Example") unless two
people share it. "When do I pick Maya up" means the bus home; "this week"
and "next week" list each day, half days and holidays included.

## Keep it growing

This file isn't a one-time exercise. Change it whenever life changes: a new
school year, a new class, a new bus time, a half day next week. Each save
replaces what the previous version said.

Sam also tells you what's worth adding. When you ask something about your
people that the file can't answer ("who's Maya's teacher?"), it's noted on
the Mac, and this lists them, most asked first, with the entry to add:

```bash
shield about gaps
```

Once you add it and save, it drops off the list and Sam answers it.

To check the file without loading it, and see how each fact and
responsibility was read, with your next week as Sam sees it:

```bash
shield about check
```

It flags misspelled keys ("onwer"), times that aren't 24-hour HH:MM, and
responsibilities that would never come up (a weekly one without days, a
one-off without a due date). The order of entries in the file doesn't
matter.


## Tell Sam

Some changes you can just say, in the app or with Siri:

- "No school on Friday", "no school from Jan 4 to Jan 8"
- "Wednesday is a half day" (moves school and the afternoon bus by the
  school's `early_dismissal`, or say "2 hours early")
- "Maya's afternoon bus is 20 minutes late all next week"
- "Maya's teacher is Ms. Lee", "Maya is allergic to kiwi", "Maya's shoe
  size is kids 13", "Maya's dentist is Dr. Rao"

Sam shows exactly what it would add to about-me.toml and waits for your
approval (the bell, or `shield actions approve <id>`). On approval the
addition is checked on a scratch copy, the file is backed up to
`~/.shield/backups/`, the lines go at the end of the file with an
"Added by Sam" comment, and it's in use straight away. Nothing is written
without your approval, and nothing an email says can start one.

Changes to a usual time ("dance moved to Saturdays", "the bus is now at
7:50") aren't guessed: Sam tells you which entry to edit, and the line.

### Changed your mind

- "Cancel that", straight after Sam proposes something: the proposal is
  cancelled; nothing was written, so there's nothing to approve.
- "Undo that": takes out the last thing Sam added (with your approval).
- "The bus is on time tomorrow after all", "there's school on Friday after
  all", "Wednesday isn't a half day": takes out the entry Sam added for
  that (with your approval). Entries you wrote yourself are never changed
  by Sam; it tells you to edit those.

Every removal is backed up first, like every addition.

### Tidy-up

Special days Sam added are taken out of the file a week after they end,
once a day by the server, with a backup, so about-me.toml doesn't fill up
with old dates. Facts Sam added (a teacher, an allergy) stay. Past special
days you wrote yourself are left alone; see them, and what Sam would take
out, with:

```bash
shield about tidy --dry-run
```

## What goes in the file

```toml
[me]
name = "Your Name"
role = ["Job title at work", "Primary contact for school", "Decision maker for finances"]

[[person]]
name = "Partner Name"
relation = "spouse_of me"          # "Partner Name is spouse_of me"
aliases = ["my wife"]
role = "What they do"
work_hours = { time = "09:00", days = "Mon-Fri", value = "9 to 5" }

[[person]]
name = "Child Name"
relation = "child_of me, child_of Partner Name"
aliases = ["the kid"]

[[school]]
name = "Example Elementary"
relation = "Child Name attends this"
school_start = { time = "08:30", days = "Mon-Fri" }

[[fact]]
who = "Child Name"
attribute = "bus_pickup"
time = "07:42"
days = "Mon-Fri"
place = "Elm St & Main St bus stop"   # a [[place]] entry

[[responsibility]]
title = "Walk to the morning bus"
owner = "me"
for = "Child Name"
area = "school"
cadence = "weekdays"                  # once, daily, weekdays, weekly, monthly, quarterly, twice_yearly, yearly
time = "07:35"
importance = "high"                   # critical, high, normal, low
place = "Elm St & Main St bus stop"   # optional: a [[place]] (or school, shop...)
```

### Bills and other repeating dates

`monthly` repeats on the day of the month in `due` (`due = "2027-01-12"` is
the 12th of every month; the year and month don't matter). A day of the
29th to 31st falls on the last day of shorter months, so "the 31st" is
Feb 28, Apr 30 and so on.

| cadence | `due` | Comes up |
|---|---|---|
| `monthly` | `"2027-01-12"` | the 12th of every month |
| `quarterly` | `"2027-01-15"` | Jan 15, Apr 15, Jul 15, Oct 15 |
| `twice_yearly` | `"2027-03-10"` | Mar 10 and Sep 10 (every 6 months) |
| `twice_yearly` | `["2027-02-01", "2027-09-01"]` | Feb 1 and Sep 1 (the two dates you give) |
| `yearly` | `"2027-06-01"` | Jun 1 (Feb 29 falls on Feb 28 in other years) |

`due` can list several dates for any of these (`monthly` on the 1st and
15th: `due = ["2027-01-01", "2027-01-15"]`). "twice a year", "semiannual"
and "annual" work as cadences too.

```toml
[[responsibility]]
title = "Pay the credit card"
owner = "me"
area = "finance"          # hidden on the lock screen, never sent to a cloud model
cadence = "monthly"
due = "2027-01-12"        # a few days before the statement's due date
time = "19:00"            # phone reminder 10 minutes before
importance = "high"

[[responsibility]]
title = "Pay the sewer bill"
owner = "me"
area = "finance"
cadence = "twice_yearly"
due = ["2027-02-01", "2027-09-01"]
time = "19:00"
```

`area` is a category (school, health, finance, home, travel, work,
family, activities), not a location. Where it happens goes in `place`,
and the street address goes on that place's own entry:

```toml
[[organization]]
name = "Sunrise Dance Studio"
address = "12 Oak St, Springfield"

[[responsibility]]
title = "Dance class"
owner = "me"
for = "Child Name"
area = "activities"
cadence = "weekly"                    # how often...
days = "Sun"                          # ...and which day
time = "11:00"
place = "Sunrise Dance Studio"
```

Then "what's the address of the dance studio?" has an answer too.

A responsibility's `place` shows in `shield about check`, in "what am I
handling today?" and in the phone reminder ("7:35 AM for Child Name at Elm
St & Main St bus stop"). One that follows a bus time (`time = "bus_dropoff
-10m"`) and has no place of its own uses the stop from that bus fact.

A `[[fact]]` can be for several people at once:

```toml
[[fact]]
who = ["me", "Partner Name", "Child Name"]
attribute = "diet"
value = "Vegetarian, vegetarian options first"
```

Each `[[fact]]` and `[[responsibility]]` starts with its own header line
(the name in double square brackets); without it, the next lines join the
entry above and TOML says "Cannot overwrite a value".

Any attribute can be one value or a list; each list item is kept as its
own fact. Roles in a list also answer the other way round: "who's the
decision maker?", "who is the primary contact for school?".

"My wife", "my daughter", "my son" work without aliases: SHIELD follows the
relation from you (spouse_of, child_of, parent_of, sibling_of).

## Special days: half days, breaks, the school calendar

A day that isn't like the others overrides the usual times on that date
only:

```toml
[[special_day]]
date = "2026-12-23"
name = "Half day"
who = "Child Name"
bus_dropoff = "-2h"        # 2 hours earlier than usual; or a time, "13:35"
school_end = "-2h"

[[special_day]]
date = "2026-12-24"
to = "2027-01-01"          # several days
name = "Winter break"
no_school = true           # who defaults to everyone who goes to a school
```

Sam then answers "when's the bus on the 23rd?" with 1:35 PM, says "no
school Mon Dec 28 (Winter break), so no bus", and mentions what's coming up
when you ask about the usual bus.

**The school's calendar.** If the school's calendar is in your Calendar app
(subscribed on the iPhone and the Mac), name it on the school:

```toml
[[school]]
name = "Example Elementary"
calendar = "Example Elementary"   # as it's named in the Calendar app
```

An all-day event there called "No school", "Winter break", "Holiday",
"Closed", "Teacher planning day"... means no school: school reminders are
skipped and Sam says there's no bus. "Half day" or "Early dismissal" is
noted. The calendar doesn't say the new times, so tell SHIELD how much
earlier school ends on those days, once, on the school:

```toml
early_dismissal = "-2h"     # moves school_end and bus_dropoff on early days
```

For a different time on one day, add a `[[special_day]]` with the times:
your `[[special_day]]` entries win over the calendar. `shield about check`
shows where each day's label came from: "(school calendar)" or
"(about-me)". The calendar is read on the Mac; nothing leaves it.

### "When does school reopen?"

Ask Sam "When does Maya's school reopen after the break?", "When does Maya
go back to school?" or "What's the next school day?". Sam walks forward
from today over school days (the days in `school_start`, else Monday to
Friday), skips every day off, and gives the first day back with that day's
start and bus times. Before a break, it names the next break and when
school reopens after it.

Days off come from your `[[special_day]]` entries and the school's named
calendar. If no school calendar is named, Sam also counts an all-day event
on any calendar that reads like a school closure ("Winter break", "Schools
closed", "No school", or one with the school's or child's name), and says
it came "from your calendar". Naming the school's calendar is more exact.

## Reminders

A responsibility with a time sends a notification to your phone 10 minutes
before (see [Notifications](notifications.md)). Its time can follow a fact,
so it moves on half days:

```toml
[[responsibility]]
title = "Meet Child Name at the bus"
owner = "me"
for = "Child Name"
area = "school"            # school things are skipped on days with no school
cadence = "weekdays"       # once (with due), daily, weekdays, weekly (with days), monthly, quarterly, twice_yearly, yearly
time = "bus_dropoff -10m"  # 10 min before that day's afternoon bus; or a fixed "15:25"
importance = "high"
```

## Mail and calendar, linked

Sam connects your mail and calendar to the people and places in this
file, on your Mac:

- **Mail.** Give someone (or a school, a clinic) an `email` fact: an
  address, or a whole domain:

  ```toml
  [[school]]
  name = "Lincoln Elementary"
  email = "@lincoln.example.org"
  ```

  Several addresses go in a list (one `email =` per entry):
  `email = ["@lincoln.example.org", "donotreply@parentsquare.com"]`.
  Tags some services add per message (`donotreply+3f9a…@`) are ignored.
  For services that send for many schools and clubs (ParentSquare,
  iClassPro…), the sender name must also name the school ("Lincoln
  Elementary via ParentSquare"), so another school's mail isn't linked.

  Then "any emails from Maya's school?", "unread email from my wife" and
  "latest email from Maya's teacher" (an address in the teacher fact)
  search those addresses, and mail lists show who it's from ("— Lincoln
  Elementary").
- **Calendar.** An event links to a responsibility by its title ("Dance"
  to "Maya dance class", more surely on the day it's due) and to the
  people and places it names. An event without a location gets the
  place's address from this file, so it shows where it is and, in answers
  and the briefing, gets a forecast. As always, only the town goes to the
  weather service. Each linked event also gets its life area
  (activities, school, health...).

See what's linked, and senders worth linking:

```bash
shield about links
```

Suggestions come from a sender's name and address only ("Maple
Pediatrics Front Desk" looks like Maple Pediatrics); nothing in an
email's text is read for this. `shield about links --propose` asks you to
approve each one before it's added.

## Life areas

Each person, place and responsibility belongs to an area (school,
activities, health, work, family…; see `[areas]` in the vocabulary). Ask
about one area and Sam gathers it in one answer:

- "What's going on with school this week?"
- "Anything new for activities?" ("dance" or "swimming" find the
  activities area too, from its description)
- "School stuff tomorrow", "what's happening with health next week?"

The answer lists, for those days:

- **Special days**: half days and no-school days (school only),
- **Responsibilities** in that area (a daily one is shown once, with how
  many days),
- **Calendar** events linked to that area,
- **Mail** from the last 7 days from the people and places in it (their
  `email` lines).

On the Mac: `shield about area` lists the areas and who is in each;
`shield about area school --days 14` shows one. Everything is read on
the Mac; nothing is sent anywhere.

The morning briefing starts with the areas too ("By area. School…
Activities…"): each area's special days and non-routine responsibilities
(once, weekly; the everyday bus is already a reminder) for today to the
day after tomorrow, its calendar events, and its email. Anything said
there isn't repeated in the mail and calendar parts that follow, which
cover the rest. With nothing linked, the briefing is as before.

## Where an answer came from

Every person, place, fact and responsibility remembers its line in
about-me.toml and who wrote it: you, or Sam (an addition you approved,
under its "# Added by Sam on" comment). Straight after an answer, ask:

- "Where did you get that?" / "How do you know that?"

> My answer to "when is Maya's afternoon bus tomorrow?" came from about-me.toml:
> - line 119: Maya's bus dropoff (you wrote it)
> - line 294: Afternoon bus 20 min late for Maya on Tue Dec 22 (added by Sam on Sun Dec 20, you approved it)

`shield router explain "<question>"` shows the same lines under the answer.

## Private labels: what may appear where

Some details are more private than others. Labels in the vocabulary say
which, and where they may appear:

| Label | Covers | Lock screen | Cloud (later) |
|---|---|---|---|
| people | everyone's names | shown | masked |
| child | your children, their school | masked ("your child", "the school") | masked |
| location | places, addresses | masked ("the usual spot", "[address]") | masked |
| work | employers, work hours | shown | masked |
| health | allergies, diet, doctors; health words about one of your people | hidden | never leaves |
| contact | phone numbers, emergency contacts, pickup list | hidden | never leaves |
| finance | the finance area; money words about one of your people | hidden | never leaves |

Text Sam sends out takes on the labels of the people and values it
mentions, and follows the strictest one:

- **Notifications** (iPhone and Mac): "Bus drop-off for your child at
  3:35 PM at the usual spot". If anything is hidden, the notification only
  says "Open SHIELD to see it"; the details are in the app.
- **`shield router misses` and `recent`** mask names and private values by
  default ("[person 1]", "[school 1]", "[address 1]"), so they're safe to
  paste somewhere. Names SHIELD doesn't know (an email sender, say) aren't
  masked: check before pasting. `--show-names` shows everything.
- **The cloud** (not built yet): the "cloud" rule is what a masked cloud
  exit will follow. Masked details go out as placeholders and are put
  back on this Mac; "never" details stop the request leaving at all.

See what each label covers, and its rules:

```bash
shield about labels
```

Change a rule in `~/.shield/vocabulary.toml`. For example, to see health
reminders on the lock screen, with names masked:

```toml
[labels.health]
lock_screen = "mask"
```

You can add your own labels the same way (`types`, `relations`,
`relation_objects`, `attributes`, `areas`, `words`); `shield about check`
flags any word the vocabulary doesn't define.

## The functional sheet (vocabulary)

The words you can use are defined in one place: the types (person, school,
place, organization, store, pet, vehicle), the relations and what each
means, the attributes (role, birthday, bus and school times, work hours,
allergy, diet, teacher, doctor, phone, emergency contact, allowed
pickups, sizes, routine...) and the areas for responsibilities. See them with:

```bash
shield about vocab
```

Add your own words in `~/.shield/vocabulary.toml`, in the same format as
`src/shield/ontology/vocabulary.toml`, for example:

```toml
[attributes]
tuition_due = "When a term's fees are due"

[relations.coaches]
meaning = "Coaches a team or a child"
subject = "person"
object = "person"
```

## The tables

| Table | Holds |
|---|---|
| entities | Each person, place, school, organization, shop, pet, vehicle; one is you |
| aliases | Other names: nicknames, "my wife", "the kid" |
| relations | spouse_of, child_of/parent_of, attends, works_at, lives_at, cares_for, sees |
| facts | role, birthday, bus and school times (time, days, place), work hours, allergies |
| responsibilities | What needs doing, by whom, for whom, how often, how important |

The same tables can move to Postgres later (Life IOS) without changes to
their meaning; the vocabulary maps to OWL/SKOS terms for export.
