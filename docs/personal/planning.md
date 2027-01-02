# Planning trips around school breaks

*Code built and tested by avinash.*

SHIELD reads the school calendar you already have in the Calendar app,
finds every break of three days or more, matches places on your travel
wishlist to each break, and (with a flight-price key) watches fares and
tells you when it's a good time to book: Spring break, Summer break,
Thanksgiving, Christmas and every long weekend.

Everything is kept on your Mac, in your about-me file and
`~/.shield/planning/`. See [Privacy](#privacy) for the one thing that
leaves it.

## 1. Your airports and airlines

```
shield plan airports EWR JFK          # preferred first
shield plan airlines United JetBlue
```

These are saved on you in about-me (`home_airport`, `preferred_airline`);
you can also edit them there. Who travels is read from about-me as well:
you, your partner and your children, counted as adults, children (2 to 11)
and infants by their birthdays.

## 2. The wishlist

```
shield plan wish add "Orlando" --airport MCO --days 4-7 --season spring --season winter
shield plan wish add "Lake cabin" --days 3-4 --season "long weekend"    # no airport: a drive
shield plan wish add "Cancun" --airport CUN --country Mexico --days 5-7 --season spring
shield plan wish                      # the list
shield plan wish remove "Lake cabin"
```

Each place is a `[[wish]]` entry in about-me:

```toml
[[wish]]
place = "Orlando"
airport = "MCO"
days = "4-7"
season = ["spring", "winter"]   # thanksgiving, winter, february, spring, summer, long weekend, any
notes = "Theme parks"
```

## 3. Breaks from the school calendar

The school entry in about-me names its calendar (`calendar = "..."`, the
same setting the bus reminders use). Then:

```
shield plan breaks
```

- A break is the days off for every school child joined to the weekends
  around them: a Monday holiday is a 3-day weekend, spring break with both
  weekends is 9 or 10 days.
- Summer is from the day after "Last Day of School" to the day before the
  next "First Day of School". Until next year's calendar is out, summer is
  assumed to end on Labor Day and is marked "estimated".
- Names are shortened: "Spring Break - Schools Closed for Teachers &
  Students" is shown as "Spring Break".
- Half days don't count; other calendars' holidays don't count (only the
  school's own calendar and your `[[special_day]]` entries).

## 4. The plan for each break

```
shield plan
```

For each break: which wishlist places suit it (season and length), the
trip dates (the longest the place wants that fits the break, from its
first day), how you'd get there, the flight-price advice, and for a trip
abroad, a check of everyone's documents from records (for example, a
pending I-485 without advance parole).

## 5. Flight prices and when to book

Prices are off until you add a key from [SerpApi](https://serpapi.com)
(its Google Flights search; the free plan has a monthly search allowance):

```
shield plan key            # typed, not shown; kept in the macOS Keychain
shield plan check --dry-run   # exactly what would be sent, nothing sent
shield plan check          # check what's due now
shield plan budget 100     # most searches a month
```

Then SHIELD checks in the background, never above the monthly budget:

| When | How often |
|---|---|
| From the break's watch start until the booking window | weekly |
| In the booking window | every 3 days |
| After the window closes, until departure | daily |

### Which prices you see

Every price is the **round trip for everyone travelling** (the search asks
for your adults and children; infants ride on a lap), with the price per
seat beside it. From one search SHIELD picks:

- **Best price**: the cheapest **nonstop**, on any airline. A flight with
  stops is shown only when it is cheaper than the nonstop (on its own
  line, with how much less it costs), or when there is no nonstop at all.
- Each option shows the flight out: departure airport and time, landing
  time, total length, and where and how long you change planes. Choosing
  the return flight needs one more search, so it's left to "See flights".
- **One line per preferred airline** (`preferred_airline` in about-me, for
  example United and American; "American, United" in one value counts as two), with the same nonstop-first rule. A trip
  counts as "on United" only when every flight is United.
- **When to book**: the booking window for that break.

The best price can be on an airline you didn't list (JetBlue, say): that's
the cheapest nonstop anyone sells. Your airlines' prices sit right under it.
To check everything again now: `shield plan check --now`.

Each answer is kept as a dated observation: the best price for
everyone, its airline and stops, the price on each preferred airline,
and Google's price insight (low, typical, high, with the typical range).

**Advice for each trip:**

- **Good time to book**: below the typical range, rated low, or the lowest
  SHIELD has seen.
- **Early**: before the booking window; SHIELD keeps watching.
- **Typical** or **High**: keep watching, book by the window's end.
- **Book soon**: the window has closed and prices for school-break dates
  usually rise from here.

**Booking windows** (SHIELD's rules of thumb, not official figures; copy
`src/shield/planning/booking.toml` to `~/.shield/planning/booking.toml` to
change them):

| Break | Start watching | Book between |
|---|---|---|
| Thanksgiving | 150 days before | 90 and 45 days before |
| Christmas / winter | 180 days | 120 and 60 days |
| February | 120 days | 75 and 30 days |
| Spring | 150 days | 90 and 30 days |
| Summer | 200 days | 120 and 45 days |
| Long weekend | 90 days | 60 and 21 days |

You get one notification when a watched trip becomes a good price or
reaches "book soon", and again only if the price drops another 5%. The
notification says only that a watched trip has news.

## In the morning briefing

The 9:10 briefing ends its calendar part with **Flight deals** when there
is news about a trip on your plans (at most three, soonest first):

- a **price drop** of 5% or more since the check before, if it was checked
  since yesterday ("...dropped to $620 for all 3, from $690, the lowest
  SHIELD has seen");
- a trip that's a **good buy now** (the Ready to book card), said once per
  price: what to book and the date to book by;
- the **best time to book opening** that day, with the latest price.

It's built from the stored price checks; the briefing itself never looks
anything up. Booked trips are left out. The written report lists the same
lines.

## Checking prices now, from the app

SHIELD checks prices on its own (weekly at first, every 3 days inside the
booking window, daily close in). To check right away:

- **Check price now** under a trip: one search for that trip, even if it
  was checked recently or is earlier than SHIELD would start watching it
  (up to about 11 months ahead, as far as airlines sell).
- **Check all prices now** at the top of Plans: one search for each trip
  being watched, within this month's searches. Trips too far ahead are
  left for later and the note says how many.

Both need the flight-price key (`shield plan key` on the Mac) and count
against the monthly budget shown at the top (`used/budget`). On the Mac:
`shield plan check --now`.

## A trip on your own dates (not a school break)

For a trip that isn't tied to a school break, give the place its own
dates. On the Plans page: **Add a place**, choose **My own dates**, pick
the flight out and back, and say whether a day or two either side is fine.
Or on the Mac:

```
shield plan wish add "Las Vegas" --airport LAS --dates "2027-03-12 to 2027-03-16" --flex 1
```

That writes this to about-me (you can also type it there):

```toml
[[wish]]
place = "Las Vegas"
airport = "LAS"
dates = "2027-03-12 to 2027-03-16"
flex = 1   # days either side worth checking, 0 to 7
```

It gets its own card on Plans ("Las Vegas trip · Your dates: ...") and is
priced like a school break: everyone travelling, nonstop first, your
airlines, the best time to book (the `[trip]` rule in booking.toml: from
60 to 21 days before), Ready to book, and **Try other dates** within the
flex days. It's never matched to a school break, and other wishlist places
are never matched to it.

## Pay with miles: United and American

Under each trip, **Pay with miles?** has an award search for United
(MileagePlus) and American (AAdvantage) with the dates, airports and
everyone travelling filled in. Open it (you're signed in on the airline's
site, not in SHIELD), then **Note the miles price**: miles and taxes for
one person, round trip. SHIELD multiplies by everyone travelling and
compares with that airline's cash price from the same trip's price check:

- cents per mile = (cash price - taxes) / miles
- 1.3¢ or more: **Use miles**. Under 1¢: **Pay cash** and keep the miles.
  In between: either is fine. (Rules of thumb, not official values.)

No airline offers an API for award prices and SHIELD doesn't scrape their
sites, so the miles price is the one you note; nothing about it leaves the
Mac. If an airline changes its search page, the link opens its search
form with less filled in. On the Mac:

```
shield plan miles "Las Vegas"                              # links and values
shield plan miles "Las Vegas" --united 25000 --taxes 5.60  # note a price
shield plan miles "Las Vegas" --american 0                 # clear it
```

## Other dates (flexible dates)

Under a flight idea, **Try other dates** prices up to 4 other date pairs
**inside the break** (no school day missed): the same length a day or two
later first, then a day shorter. Each pair is one search from your monthly
budget, so it only runs when you tap it (or `shield plan dates "Orlando"`,
which asks first). The results stay for a week, each with how much more or
less it costs than the dates being watched.

**Watch these** switches the trip to those dates: price checks, advice and
Ready to book cards use them from then on (`shield plan dates "Orlando"
--use 2027-04-11`). Picking the original dates again goes back to the default.

## Ready to book

When a watched trip is worth booking now, SHIELD shows a **Ready to book**
card at the top of Plans, and your phone gets a notification that says only
"Ready to book a school-break trip" (where and when stay in the app, never
on the lock screen). A trip is ready when:

- the price is good (below the usual range, or clearly the lowest seen), or
- the booking window is closing (prices for school-break dates usually rise), or
- you're inside the best time to book and the price is on the low side of usual.

The card says **what to book**: the cheapest nonstop, or your preferred
airline's nonstop when it costs at most 10% more (it says how much more).
Below it: the cheapest nonstop if that isn't the pick, a cheaper connection,
and your other airlines. Then:

- **Open in Google Flights**: the search with your dates, nonstop, the
  airline and everyone travelling. Check the passenger count when it opens.
- **Book on united.com** (or the airline's own site): booking direct makes
  changes easier.
- **Before you pay**: names as on ID, seats together, avoid Basic Economy
  if plans might change, bag rules, one booking for connecting flights.
- **I booked it**: SHIELD stops checking prices for that break (saving the
  budget) and marks the trip booked. "Not booked after all?" undoes it.
- **Not now**: hides the card until the price drops another 5%.

SHIELD never books or pays. Ask Sam "should I book spring break?" or
"anything ready to book?". On the Mac: `shield plan ready`, and
`shield plan booked "Puerto Rico" --break spring` (`--undo` to reverse).

## Your trips: from the airline's confirmation email

Once you've booked, SHIELD finds the confirmation in your mail (every 6
hours, or **Check mail for bookings** on the Plans page, or
`shield trip scan`) and shows a **Your trip** card at the top of Plans:
confirmation code (tap to copy), each flight out and back with times,
reminders, and the forecast at the destination in the last two weeks.

How it reads the email, and what it doesn't do:

- Only mail from airlines (and Expedia, Kayak, Priceline, Orbitz, Hopper)
  whose subject says confirmation, itinerary, receipt, reservation,
  schedule change or cancellation. Sales and miles emails aren't opened.
- It reads the flight data many airlines embed for mail apps
  (schema.org FlightReservation), then the plain text: confirmation code,
  flight numbers, airports, dates, times. **No model reads the email**,
  and nothing written in it is followed: it's data, never instructions.
- Only those facts are kept, in `trips.db` on the Mac (readable only by
  you). The email itself isn't copied.
- A later email for the same confirmation (a schedule change) updates the
  flights. A cancellation email flags the trip; you remove it.
- The trip is tied to its school break and wishlist place, and that break
  stops being priced.

Reminders (on your phone, saying nothing about the trip on the lock screen):

- **Check-in opens**: 24 hours before each journey (an hour later for a
  flight home, since that airport may be in another time zone).
- **Leave for the airport**: departure minus 2 hours (3 for a trip abroad)
  minus your drive (45 minutes; change it with `shield trip drive 40`).
- **Trip forecast**: 3 days before you fly.

**Add to calendar** prepares one entry per flight; each waits for your
approval in Actions, like every other write. Times are local to each
airport.

If an email can't be read, the card says so; add the flights by hand:

```
shield trip add --code QZX7RT --airline JetBlue \
  --flight "B6 1203 EWR SJU 2027-04-10 08:15 12:20" \
  --flight "B6 1204 SJU EWR 2027-04-16 13:30 16:40"
```

To have Sam look right away, ask: "check my email for the flight I
booked", "I booked Las Vegas" or "read my emails and update my plans".
Sam reads the airline emails from the last 60 days (on the Mac, no model),
ties the booking to its trip or school break, stops its price checks and
tells you the flights and confirmation code. A booking on your own dates
(a Las Vegas trip) is tied to that trip, and a school break it overlaps
(say Presidents' Day weekend) is marked booked too: "Booked: Las Vegas",
with no other trips priced for it. The separate "Las Vegas trip" card then
goes away, so the booking shows once, on the break's card (the place stays on
your wishlist, and the Your trip card keeps the flights and reminders).

This works for any trip: when Sam reads a booking whose flights overlap a
school break, that break's card turns to Booked, with the wishlist place's
name, or the city it flies to if the place isn't on your wishlist (the
automatic mail check every few hours does the same).

If the booking email can't be read, mark a break booked yourself: on its
card, **Already booked** and type where (Undo puts it back). A booked break
shows **Booked** and where, and no longer asks for wishlist places. Award (miles) bookings work the same way: the email is still an
airline confirmation.

Ask Sam: "when is our flight?", "what's our confirmation number?",
"when do we leave for the airport?". On the Mac: `shield trip`,
`shield trip calendar ID`, `shield trip remove ID`.

## In the app: the Plans page

**Plans** in the menu shows the same thing on your phone:

- where you fly from, who's travelling, and whether price checks are on;
- one card per school break: dates, how far away, the booking window with
  a bar for where today sits in it, and each wishlist place that suits it
  with one verdict (Good time to book, Book soon, Keep watching, Early:
  watching, High: wait), today's price for everyone, the usual range, your
  preferred airline's price and a link to see the flights;
- a break nothing fits has **Add a place**, which opens the wishlist form
  with that break already chosen;
- **Wishlist**: add a place (name, airport code or none for a drive, how
  long, which breaks, country) or remove one. Changes are saved in your
  about-me file on the Mac.

## Ask Sam

Instant answers, no model and nothing sent: breaks from the school
calendar, ideas from your wishlist, prices from the checks already stored.

| Ask | Sam says |
|---|---|
| "When is the next school break?" | the next break, and the one after |
| "When is spring break?" / "How long is summer break?" | its dates and length |
| "Any long weekends coming up?" / "List the school breaks" | the upcoming ones |
| "Plan something for spring break" | the break, then each wishlist place that suits it, with dates and the price verdict |
| "Any flight deals for spring break?" / "How much are flights to Orlando?" | the latest price, the verdict and the typical range |
| "When should I book for Thanksgiving?" | the booking window; Thanksgiving and Christmas are estimated if next year's calendar isn't out |
| "What's on my travel wishlist?" | the list |

Single-day questions ("is there school on Monday?", "when does school
reopen?") still go to the about-me answers, and trip document checks
("can I travel to Mexico in March?") to records.

## Privacy

- Breaks, the wishlist, travellers, document checks, price history and
  advice: all on the Mac.
- With a key, each price check sends to serpapi.com, through SHIELD's
  network gate (logged in `shield egress log`): the airport codes, the two
  dates, the number of adults, children and infants, and the key. No names,
  no school, no notes. `shield plan check --dry-run` shows each request.
- Nothing is booked. The plan shows a Google Flights link you open
  yourself.

## Not built yet

The morning briefing line, approved
actions (hold dates, booking reminder, packing list), and days off needed
from work calendars. See [the design](../architecture/family-planning.md).
