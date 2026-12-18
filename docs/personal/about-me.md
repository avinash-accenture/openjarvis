# About me: your people, places and responsibilities

SHIELD can know who's who in your life: your partner, your children, their
school and bus times, what each of you does, and what you're responsible
for. Sam then answers questions like these at once, without the model:

- "What time is Maya's bus?" / "When is my kid's bus coming home?"
- "Where does my daughter go to school?" / "When does school end?"
- "What does my wife do?" / "What's my wife's work schedule?"
- "Who's the decision maker?" / "Who is the primary contact for school?"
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

Then load it. It is checked first; if anything is wrong nothing changes and
you're told what to fix:

```bash
shield about import
```

See what SHIELD now knows, or ask it something:

```bash
shield about show
```

```bash
shield about ask "when is the bus?"
```

Edit the file and import again whenever something changes (a new school
year, a new bus time). The import replaces what the previous one added.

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
cadence = "weekdays"                  # once, daily, weekdays, weekly, monthly, yearly
time = "07:35"
importance = "high"                   # critical, high, normal, low
```

Any attribute can be one value or a list; each list item is kept as its
own fact. Roles in a list also answer the other way round: "who's the
decision maker?", "who is the primary contact for school?".

"My wife", "my daughter", "my son" work without aliases: SHIELD follows the
relation from you (spouse_of, child_of, parent_of, sibling_of).

## The functional sheet (vocabulary)

The words you can use are defined in one place: the types (person, school,
place, organization, store, pet, vehicle), the relations and what each
means, the attributes (role, birthday, bus and school times, work hours,
allergy, routine...) and the areas for responsibilities. See them with:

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
