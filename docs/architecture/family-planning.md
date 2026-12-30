# Family planning: school breaks become trip ideas (design)

*Status: steps 1 and 3, and flight-price watching with booking advice, are
built ([how to use them](../personal/planning.md)); the rest is design.
Code built and tested by avinash.*

SHIELD already knows the family's calendar: who goes to which school, the
school's own calendar (no-school days, half days, breaks), work calendars,
birthdays, and each person's travel documents in records. This design adds
**plans**: when a break of three days or more is coming, the Chief of Staff
starts thinking ahead, and a new **travel agent** prepares a few trip
options that fit the break, not always the whole break, for you to choose
from.

Everything in this design runs on the Mac. No family detail (names, dates,
school, documents, home town) leaves it. Examples below use placeholders
(Maya, Lincoln Elementary).

## What you'd see

> **Spring break in 11 weeks** (Fri Apr 9 to Sun Apr 18 for Maya). Three
> ideas, from a long weekend to the full break:
>
> 1. **Long weekend, Fri to Mon, 4 days.** A beach town 3 h 20 m by car.
>    0 days off work for you (Fri is a company holiday), 1 for Jordan.
>    Weather there in mid-April: usually 58 to 68 °F.
> 2. **Five days, Sat to Wed.** A national park, 1 h 50 m flight. 3 days off
>    for each of you. Everyone's documents allow it.
> 3. **The full week, abroad.** Not suggested this time: your I-485 is
>    pending and there's no advance parole document in records, so leaving
>    the US would abandon the application. *(8 CFR 245.2(a)(4)(ii))*
>
> Hold dates on your calendar · Remind me to book by Feb 15 · Not this break

On the phone app this is a card on a new **Plans** page and in the morning
briefing; Sam answers "what should we do for spring break?", "when is the
next long weekend?" and "plan a 3-day trip in April".

## How it works

```mermaid
flowchart TD
  subgraph mac["Your Mac"]
    school["School calendar + about-me<br/>special days (existing)"] --> breaks
    work["Work calendars: holidays, busy days<br/>(existing)"] --> breaks
    breaks["Break finder<br/>no-school runs joined to weekends, 3+ days"] --> trigger
    trigger["Chief of Staff: lead time reached?<br/>a long weekend 6 weeks ahead, a week-long break 12 weeks"] --> agent
    family["Family context<br/>who travels, ages, home, past trips,<br/>likes and dislikes (dated facts)"] --> agent
    places["Places catalogue on this Mac<br/>your wishlist + drive and flight times<br/>+ monthly weather normals"] --> agent
    records["Records + checked rules<br/>passports, visas, I-485, advance parole,<br/>trip checks (existing)"] --> check
    agent["Travel agent<br/>windows that fit the break, then places<br/>that fit each window; deterministic scoring"] --> check
    check["Document check per option<br/>international only if everyone may travel"] --> card
    card["Plan card: Plans page, briefing, Sam,<br/>one lock-screen-safe push"] --> you((You))
    you -->|"approve"| actions["Hold dates, booking reminder,<br/>packing list (approved actions)"]
    you -->|"too far, loved it, ..."| family
  end
  card -.->|"links you open yourself"| web((travel sites))
```

### 1. Break finder (`shield/planning/breaks.py`)

- For each school child, read `school_days.day_info` for the next 180 days
  (the school calendar plus your `[[special_day]]` entries; that already
  works for the bus reminders).
- A **break** is a run of no-school days joined to the weekend on either
  side. Breaks of **3 days or more** count: a Monday holiday makes a 3-day
  weekend; spring break with both weekends is 9 to 10 days.
- Two children at different schools: the break is the days *both* are off,
  and each child's own break is kept too.
- For each parent, weekdays in the break are checked against the work
  calendar: company holidays are free; others are counted as **days off
  needed**.

### 2. Trigger (Chief of Staff)

- A plan opens when the break is within its lead time: **6 weeks** for a
  3 to 4 day break, **12 weeks** for 5 days or more (settings).
- One plan per break, kept until the break ends. One push when it opens,
  with no detail on the lock screen; then it appears in the briefing until
  you act on it or say "not this break".
- Runs in the existing 6-hourly refresh; no model needed.

### 3. Travel agent (`shield/planning/travel_agent.py`)

Deterministic first, model only for wording:

1. **Windows, not just the whole break.** For each break: a long weekend
   (3 to 4 days around a weekend, fewest days off), a middle option (5 to 6
   days), and the full break. Windows that start the day school ends or end
   the day before it reopens get a "travel day" note.
2. **Places that fit each window**, from the places catalogue on the Mac:
   - **reach:** drive up to about 4 hours for 3 to 4 days; flights for 5
     days or more; door-to-door travel time at most a quarter of the trip;
   - **season:** monthly weather normals stored with the catalogue (no
     lookup needed); the live forecast is added in the last 7 days through
     the existing weather call, which only sends a town name;
   - **family fit:** the youngest traveller's age, things the family liked
     or disliked before, places visited recently (fewer repeats);
   - **budget band** if you set one.
3. **Score and keep three**: one per window length where possible, each
   with a one-line reason.
4. **Document check** per option, using the existing records and checked
   rules: passports valid for the trip (plus 6 months where required),
   visa stamps (with automatic revalidation for Canada and Mexico), **a
   pending I-485 needs advance parole before leaving the US**, and each
   traveller's entry documents for the destination country. An option that fails is shown with the reason and citation,
   never silently dropped.

### 4. Family context (memory)

Plans use what SHIELD already holds plus a few new dated facts in the
existing temporal graph (`chief/facts.py`):

| Fact | From |
|---|---|
| Who travels, ages, school | about-me (existing) |
| Home and nearest airports | about-me: `home_airports = [...]` (new key) |
| Past trips | calendar history (multi-day events away from home) and your answers |
| Likes and dislikes | your feedback on plan cards: "too far", "loved the beach" |
| Budget band, max drive hours | settings, optional |

Each fact keeps its source line and date, so "why did you suggest this?"
always has an answer.

### 5. Acting on a plan

Nothing is booked by SHIELD. From a plan card you can approve:

- **hold dates**: a tentative all-day event on the family calendar;
- **booking reminder**: a reminder a set time before the break (flights
  are cheaper well ahead);
- **packing list**: a list in Lists, from a template for the trip type.

These go through the existing approval flow (fingerprinted, expiring,
audit-logged). Links to flight and hotel search sites are built on the Mac
and opened **by you** in Safari: SHIELD itself never sends your dates or
destination to a travel site.

## Privacy

- Break finding, scoring, document checks and memory: all on the Mac.
- The places catalogue is a file on the Mac (`~/.shield/places.toml`): a
  starter list you can edit, plus your own wishlist.
- The only network use is the existing weather call (a town name) in the
  last week before a trip.
- **Live prices** are not in this design. They'd need a travel site's API,
  which means sending dates and a destination out. That would wait for the
  masked cloud exit (pending), with an allowlisted host and your approval.

## Build order

| Step | What | Test |
|---|---|---|
| 1 | Break finder; Sam answers "when is the next long weekend / school break?" | placeholder school calendar: Monday holiday, a 9-day spring break, two schools |
| 2 | Plans store and trigger in the refresh; one push; briefing line | lead times, one plan per break, "not this break" |
| 3 | Places catalogue and travel agent: windows, reach, season, scoring | three options per break, reasons, travel-day notes |
| 4 | Document check per option, from records and checked rules | pending I-485 without advance parole blocks international; AVR case |
| 5 | Plans page in the app; approved actions (hold dates, reminder, packing list) | approval flow, phone screenshot |
| 6 | Feedback into family facts; repeats avoided | "too far" lowers reach next time |

## Open questions for you

1. **Home airports and how far you'd drive** for a long weekend (entered on
   the Mac, in about-me, not here).
2. **Lead times**: 6 weeks for long weekends and 12 for longer breaks, or
   different?
3. **Live prices**: leave them out (links only) until the masked cloud exit
   exists?
