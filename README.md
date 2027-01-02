<div align="center">
  <img alt="SHIELD" src="assets/Shield_Horizontal_Logo.png" width="400">

  <p><b>Smart Hub for Intelligence, Execution, Logistics, and Daily-digest</b></p>
  <p><i>A private personal assistant that lives on your Mac.</i></p>
</div>

---

**SHIELD** stands for **S**mart **H**ub for **I**ntelligence, **E**xecution,
**L**ogistics, and **D**aily-digest:

| | |
|---|---|
| **Smart Hub** | One private place on your Mac for your mail, calendar, notes, shopping lists, reminders and memory, reachable from your iPhone and shared live with your family. |
| **Intelligence** | A local model answers questions about your day and the world; common questions are answered instantly from your data. |
| **Execution** | SHIELD prepares emails, events and reminders; nothing is sent or changed until you approve it. |
| **Logistics** | Schedules, birthdays, weather against your plans, shopping lists, reminders; school-break trip planning with flight prices and booked-trip reminders; documents and the green card process: the day-to-day organising. |
| **Daily-digest** | A spoken morning briefing of your calendar and important mail. |

Your assistant inside SHIELD is called Sam (or Samantha).

SHIELD reads your Apple Mail and Calendar, briefs you every morning at 9:10,
answers questions by text or voice, and is reachable from your iPhone. All of
it runs on your own Mac with a local model. Privacy is enforced by the
architecture, not by good intentions:

- **Only town names go out for weather.** Forecasts (Open-Meteo, no account)
  are fetched by town name and coordinates only, and only once you set your
  town; event titles, venues, streets and your questions never leave the Mac.
- **Notifications are encrypted for your device.** Only once you turn them
  on: approvals and the briefing go through your phone's push service
  (Apple's), which can't read them. On the lock screen, private details
  are masked or hidden by their labels.
- **Local inference only.** A process-wide latch refuses any engine that is
  not on this machine. Cloud model providers cannot be enabled by accident.
- **You approve every action.** An allowlist decides which tools can run at
  all. Mail and calendar tools only read; SHIELD can *propose* an email,
  event or reminder, but only you can approve it, outside the chat.
- **No public exposure.** The server binds to `127.0.0.1` only, needs an API
  key, and is reached from your devices over Tailscale (WireGuard). Funnel and
  public tunnels are refused.
- **Email is untrusted.** Message bodies are marked as data, never
  instructions, and answers cite their sources (`[m1234]`, `[e1a2b3c4]`).
  Airline confirmations are read without a model: only flight facts are
  kept, and nothing written in the email is followed.
- **Flight prices send only the trip.** With a flight-price key (yours, kept
  in the Keychain), SHIELD asks SerpApi for airports, dates and how many
  adults and children: no names, no wishlist, nothing else. Without a key,
  nothing is sent.
- **Official sites, read only.** The Visa Bulletin and USCIS pages are read
  from their official hosts; records (passports, I-140) never leave the Mac.

## Architecture

```mermaid
flowchart LR
  classDef built fill:#e6f4ea,stroke:#1e8e3e,color:#0d3b1e
  classDef planned fill:#f5f5f5,stroke:#9e9e9e,stroke-dasharray:5 4,color:#555
  classDef base fill:#e8eefc,stroke:#4a6fd8,color:#1b2c5c
  phone["iPhone app + Siri<br/><i>code built and tested by avinash</i>"]:::built
  router["Router + fast paths<br/><i>code built and tested by avinash</i>"]:::built
  sam["Sam (local model, approvals)<br/><i>code built and tested by avinash</i>"]:::built
  ollama["Ollama<br/><i>framework base</i>"]:::base
  data["Mail, Calendar, Lists, Notes, Memory<br/><i>code built and tested by avinash</i>"]:::built
  about["About me: links, labels, life areas<br/><i>code built and tested by avinash</i>"]:::built
  brief["Morning briefing by area<br/><i>code built and tested by avinash</i>"]:::built
  gate["Network gate<br/><i>code built and tested by avinash</i>"]:::built
  areas["Areas page<br/><i>code built and tested by avinash</i>"]:::built
  mask["PII masking for Life IOS<br/><i>code built and tested by avinash</i>"]:::built
  records["Records: documents, I-140, renewals<br/><i>code built and tested by avinash</i>"]:::built
  chief["Chief of Staff: checked rules, I-485,<br/>Visa Bulletin, dated facts<br/><i>code built and tested by avinash</i>"]:::built
  narrow["Narrow model calls<br/><i>planned</i>"]:::planned
  cloud["Masked cloud exit<br/><i>planned</i>"]:::planned
  gcpage["Green card page in the app<br/><i>code built and tested by avinash</i>"]:::built
  plans["Plans: school breaks, wishlist,<br/>flight prices, Ready to book<br/><i>code built and tested by avinash</i>"]:::built
  trips["Trips from airline emails,<br/>check-in and leave-by reminders<br/><i>code built and tested by avinash</i>"]:::built
  phone -->|Tailscale| router
  router --> data
  router --> about
  router --> sam --> ollama
  brief --> about
  brief --> data
  gate -->|"town name, encrypted push,<br/>official sites read-only"| out((outside))
  router --> records
  records --> chief
  chief --> gate
  router -.-> narrow
  mask -.-> cloud
  phone --> gcpage --> chief
  phone --> plans
  plans --> about
  plans -->|"airports, dates, traveller counts"| gate
  trips --> data
  trips --> plans
  areas --> router
  mask -.->|before any cloud call| gate
```

"code built and tested by avinash" marks parts that are built, covered by
tests and checked in to the `lifeios` branch. The full diagram, with every
component, its code and its tests, plus what's completed and what's pending:
[SHIELD system architecture](docs/architecture/shield-system.md#status-completed-and-pending).

## What it does

| | |
|---|---|
| **Morning briefing** | At 9:10, spoken in a British English female voice (Serena): first each life area (school, activities, family…), then your other mail and calendar. Built from your data, not invented by the model. |
| **Life areas** | "What's going on with school this week?" Special days, responsibilities, linked events and recent mail for one area, in one answer. |
| **Ask Sam anything** | "Hey Sam, what are my events this Sunday?", "When is Priya's birthday?", "What's 15% of 80?". Common questions (calendar, mail, notes, reminders, maths, weather) are answered straight from your data in about a second; the rest go to the local model. |
| **Green card** | The Green card page: your I-140 priority date against the Visa Bulletin chart USCIS designates for filing, the Final Action Dates chart (when an approval can happen), the cutoff history and pace, and an I-485 checklist for each person filing, including the I-765 work permit and I-131 travel document. Read from your records and USCIS's official pages. |
| **Records** | Passports, visas, I-797s, I-140s and other documents, kept encrypted on your Mac. Renewal reminders 6, 3 and 1 months ahead, and a document check for trips abroad. `shield records`. |
| **Plans for school breaks** | The Plans page: every school break of 3 days or more from the school calendar, the places on your travel wishlist that suit it, and one clear verdict per trip (Good time to book, Book soon, Keep watching). Flight prices for everyone travelling, nonstop first (a connection only if it's cheaper), with a line for each of your preferred airlines, flight times and layovers, and the best time to book. "Try other dates" prices other dates inside the break. A trip on your own dates (e.g. Las Vegas, not tied to a school break) is watched the same way. "Check price now" on a trip, or "Check all prices now", gets fresh prices from your phone. "Pay with miles?" opens United and American award searches and, once you note the miles, says whether miles or cash is the better deal. Ask Sam "plan something for spring break" or "any flight deals?"; the morning briefing mentions a price drop or a trip entering its best time to book. |
| **Ready to book** | When a trip hits a good price or its booking window is closing, a card says what to book (the cheapest nonstop, or your airline's nonstop when it costs at most 10% more), why now, links to Google Flights and the airline, and a short checklist. "I booked it" stops the price checks. You book; SHIELD never pays. |
| **Your trips** | After you book, SHIELD reads the airline's confirmation email (no model) and shows the flights and confirmation code, reminds you when check-in opens and when to leave for the airport, shows the forecast at your destination, and prepares calendar entries for your approval. "When is our flight?" |
| **Calendar with forecasts** | "There is 1 upcoming event on Sun at 4:30p at Bass Pro Shops, Sayreville, NJ: Fishing. The forecast is 32°F with clear skies." Every event with an address gets the forecast for that town at that hour, in answers and in the briefing. |
| **Weather and your plans** | "What's the weather this Saturday, and will it affect my plans?" The forecast next to that day's events, flagging outdoor plans in rain and travel in snow. |
| **Your mail, read aloud** | "Read my last sent email from Avi Gmail account", "What was the last email I sent to Priya?", "Any unread email in my Work account?". Accounts by the names you gave them; received or sent. |
| **Actions you approve** | "Email Sam I'm late", "move my dentist to Thursday", "remind me at 6". SHIELD prepares it; you approve each one with a tap. |
| **Shopping lists, shared live** | "What do I need to buy from Costco?", "add ghee and toor dal to Patel Bros", "I bought the eggs". One list per shop (Costco, Trader Joe's, Patel Brothers), on the Lists page and your family's phones, updated within a second. A lists key or a list-only Tailscale login lets family use the lists and nothing else. Works in the shop with no signal: the phone keeps the last copy and sends your ticks when it's back online. |
| **Quick-add from Siri** | One Siri Shortcut ("Hey Siri, Shield") adds to lists, takes notes and answers list questions in about a second, without opening the app. |
| **Notifications** | Your iPhone buzzes when an email, event or reminder waits for your approval, and when the morning briefing is ready (or fails). Encrypted end to end. |
| **Notes** | "Note: call the plumber". Search them later by asking, or on the Notes page. |
| **Reminders** | "Remind me to call mum tomorrow at 6pm" goes to Apple Reminders once you approve it. |
| **Memory you control** | "Remember that Priya lives in Boston." Kept on your Mac, cited when used, editable and deletable on the Memory page. Never passwords or account numbers; never trusted from email. |
| **iPhone and iPad** | A home-screen web app over your tailnet, plus a Shortcut for Siri. |
| **Voice** | Talk mode: speak, pause, hear the answer in Serena's voice, keep going. Sam starts speaking while the answer is still being written. Optionally she answers only when you say "Sam". Transcribed on your Mac. `shield voice speed` finds the quickest voice edition for your Mac. |
| **Always on** | `shield autostart install` keeps Ollama, the server, Tailscale and the briefing running across restarts; `shield health` checks it all. |
| **Diagnostics** | `shield health`, `shield mail doctor`, `shield calendar doctor`, `shield bench personal` (which model suits this Mac). |

## Get started

See **[Setting up SHIELD on a new Mac](docs/personal/new-mac-setup.md)**. In
short:

```bash
git clone https://github.com/avinash-accenture/SHIELD.git && cd SHIELD
uv sync --extra server
uv run shield init
ollama pull qwen3.5:4b
uv run shield mail doctor && uv run shield calendar doctor
uv run shield remote install-server && uv run shield remote setup --apply
```

## Recent changes

- **Lists in the shop without internet**: the phone keeps the last copy
  of your lists, opens straight to them with no connection, and sends
  ticks made offline once it can reach the Mac. Only the lists are kept
  on the phone. [Lists](docs/personal/lists.md#in-the-shop-without-internet).
- **Trips on your own dates, miles, prices on demand**: a wishlist place
  can have its own dates (and a day or two either side); "Try other
  dates"; "Check price now" and "Check all prices now" in the app;
  "Pay with miles?" for United and American (award search links, the
  miles you note, cents per mile, miles or cash); a morning briefing
  line when a price drops or a trip enters its best time to book.
  [Planning](docs/personal/planning.md).

- **Plans: school breaks and trips**: the school calendar's breaks, a
  travel wishlist in about-me, flight-price watches within a monthly budget
  (nonstop first, each preferred airline, flight times and layovers),
  "Try other dates" inside the break, Ready to book cards, and booked trips
  read from airline confirmation emails with check-in and leave-by
  reminders, the destination forecast and calendar entries for approval.
  Sam answers "when is spring break?", "plan something for it", "should I
  book?" and "when is our flight?". [Planning](docs/personal/planning.md).
- **Green card page**: I-140 standing against the designated Visa Bulletin
  chart, Final Action Dates, cutoff history and pace, and the I-485
  checklist with the I-765 and I-131; the Visa Bulletin can be imported from
  a page saved in Safari when its site blocks automated reads.
  [Chief of Staff](docs/personal/chief-of-staff.md).
- **Duplicate calendar entries said once**: the same event on several
  calendars (a holiday on five shared calendars) is merged in answers and
  the briefing.

- **Keys, recovery and backup**: one master key (macOS Keychain, or the
  system keyring) with a recovery code; `shield backup` / `shield restore`
  make and restore one encrypted file of everything, on macOS, Windows or
  Linux; `shield about encrypt` keeps about-me encrypted on disk. See
  [Keys, recovery and backup](docs/personal/keys-and-backup.md).
- **Records (Layer 3)**: passports, visas, I-94, licenses… in an encrypted
  database on the Mac (`shield records`): renewal reminders 6, 3 and 1 months
  ahead, trip checks, and travel windows for planning. Numbers never leave
  the Mac. See [Records](docs/personal/records.md).
- **Chief of Staff agent**: answers immigration and travel questions from a
  local graph + vector memory of official pages, with citations, and keeps
  it up to date daily (USCIS, Federal Register, eCFR). Lookups send only a
  query built from immigration topics, checked by masking and logged
  (`shield chief ask`, `shield chief outbound`). Rules such as automatic
  visa revalidation, the H-1B grace period and AC21 portability are
  re-checked word for word every day. `shield chief i485` tracks your
  I-140 priority date against the chart USCIS designates each month and
  keeps the I-485 document checklist. Facts such as each month's Visa
  Bulletin cutoffs are kept as dated facts (a temporal graph: validity
  windows, history kept, every fact traced to its official page); the
  charts are re-read every 6 hours. See
  [Chief of Staff](docs/personal/chief-of-staff.md).
- **Areas page**: one card per life area in the app (school, activities,
  family…): special days, what you're handling, linked events and recent
  mail, for the next 7, 14 or 30 days.
- **PII masking for Life IOS**: `/api/lifeios/mask` swaps names, card,
  account and phone numbers, emails and other private details for
  placeholders before a cloud call; `/unmask` puts them back in the reply.
  The token map stays on the Mac. See [Life IOS setup](docs/lifeios/setup.md#masking-before-a-cloud-call).
- **Life areas**: ask "what's going on with school this week?" or
  "anything new for activities?" for that area's special days,
  responsibilities, linked events and mail (`shield about area`). The
  morning briefing now starts with each area. See
  [About me](docs/personal/about-me.md#life-areas).
- **Better linking**: services that send for many schools and clubs
  (ParentSquare, iClassPro) link only when the sender name names yours;
  per-message `+tag` addresses match; "Partner Dad's birthday" goes under
  family, not your partner; "swimming" matches "swim"; `shield about links`
  says when about-me.toml didn't load.

- **Mail and calendar, linked**: add an `email` to someone in about-me (or
  a domain for a school) and "any emails from Maya's school?" just works;
  calendar events link to your responsibilities and places, so "Dance"
  shows the studio's address and its forecast. `shield about links` shows
  what's linked and suggests senders (you approve each). See
  [About me](docs/personal/about-me.md#mail-and-calendar-linked).

- **Private labels and sources**: details are labelled (child, health,
  location, contact, finance...) and notifications follow the labels
  ("your child" on the lock screen; health details only in the app).
  `shield router misses` masks names by default. Ask "where did you get
  that?" after an answer: Sam gives the lines in about-me.toml and who
  wrote them. See [About me](docs/personal/about-me.md#private-labels-what-may-appear-where).

- **Tell Sam what changed**: "no school on Friday", "Wednesday is a half
  day", "the afternoon bus is 20 minutes late all next week", "Maya's
  teacher is Ms. Lee". Sam prepares the addition to about-me.toml and
  writes it only when you approve (with a backup). "Cancel that", "undo
  that" or "the bus is on time after all" take it back; old special days
  Sam added are tidied away a week after they end. See
  [About me](docs/personal/about-me.md#tell-sam).
- **Faster routing**: the router's known gaps are closed ("got the milk",
  "tonight at 8", "what did I send to Priya", "18% tip on 64"...), and
  general questions no longer pull in your mail or calendar tools.
- **About me keeps up with you**: edit and save `~/.shield/about-me.toml`
  and SHIELD picks it up by itself (a broken save keeps the last good
  version and tells you). `shield about gaps` lists questions it couldn't
  answer yet. The template now covers a household's day to day.
- **Hands-free**: open the app, tap once, and just talk ("Sam…"); it stays
  on until "that's all". A looping Siri / Action Button Shortcut works
  without the app, and answers that take longer arrive as a notification.
  See [Voice](docs/personal/voice.md#3-talk-mode-hands-free-conversation).
- **Special school days and reminders**: half days, breaks and the school's
  own calendar change the bus times Sam gives and the reminders on your
  phone. `shield about check` explains your about-me file. See
  [About me](docs/personal/about-me.md#special-days-half-days-breaks-the-school-calendar).
- **Your requests first, a cool Mac**: the scheduled briefing and other
  background model work wait while you're talking to Sam, while the Mac is
  hot, or on battery. See [Your requests first](docs/personal/heat.md).
- **About me**: tell SHIELD who's who (your partner, children, their school
  and bus times, what you're each responsible for) in a file on your Mac;
  Sam answers "what time is the bus?" or "what am I handling today?" at once.
  See [About me](docs/personal/about-me.md).
- **Request router**: each request is matched to a known kind first and
  answered by plain code when possible; `shield router stats` shows where
  time goes. See [How SHIELD routes a request](docs/personal/router.md).
- **Network gate**: nothing leaves the Mac except weather (a town name) and
  encrypted notifications; everything else is refused and logged. See
  [What leaves your Mac](docs/personal/network.md).
- **Events by voice**: "Hey Siri, Sam" then "add dentist on Friday at 3pm"
  prepares the event at once (no model wait); approve it from the
  notification. Sentences without a clear day and time still go to the app.
- **Notifications** for approvals and the morning briefing on your iPhone
  (Home Screen app) or any browser. See
  [Notifications](docs/personal/notifications.md).
- **List questions as Siri dictates them**: "Read my Costco list.",
  "What’s on my Costco list?", "what do I still need to buy at Costco
  today". When Sam doesn't understand, the Shortcut says what it heard.
- **Shopping lists** for Costco, Trader Joe's and Patel Brothers (and any
  list you name), shared live with your family and the iPhone Shortcut. Sam
  answers "What do I need to buy from Costco?" instantly. See
  [Lists](docs/personal/lists.md).
- **Actions waiting for approval** are now mentioned in the morning briefing,
  and `shield actions list` shows ones that expired unapproved in the last
  three days, so an event you asked for can't quietly go missing.
- **Sam.** The assistant answers to "Sam" or "Samantha" ("Hey Sam, …"); her
  name is taken off the question so quick answers stay quick. Talk mode can
  ignore speech that doesn't say her name; "Bye Sam" ends it.
- **Calendar answers in short form**: "There are 2 upcoming events on Sun:
  10a …, 4:30p …", read aloud as "Sunday at 4:30 PM".
- **Forecast at each event with an address**, in calendar answers, the
  morning briefing and its written report
  (`shield config set tools.weather.event_weather false` to turn off).
- **Weather questions**: "Will it rain tomorrow?", "Weather in London on
  Friday", "Will the weather affect my plans on Saturday?". Set your town once:
  `shield config set tools.weather.default_location "Your Town, NJ"` and
  `shield config set tools.weather.units imperial`.
- **Mail by account and sent mail**: "Read my last sent email from Avi Gmail
  account". "Read …" reads the whole message (without the quoted thread);
  "What did … say?" gives a summary.
- **Faster replies**: instant arithmetic; Sam's rules are kept at the start of
  the prompt so Ollama can reuse them; an optional smaller `agent.quick_model`
  for general questions.
- **Faster voice**: speaking starts on the first short phrase, the voice is
  loaded when the app opens, and each sentence takes one process instead of
  two. Source codes like [m1234] aren't read out.

## Documentation

- [SHIELD system architecture](docs/architecture/shield-system.md)
- [Security baseline](docs/personal/security-baseline.md)
- [Morning briefing](docs/personal/morning-briefing.md)
- [Remote access](docs/personal/remote-access.md)
- [Personal agent](docs/personal/personal-agent.md)
- [The three assistants: briefing, notes, reminders](docs/personal/assistants.md)
- [Actions you approve](docs/personal/actions.md)
- [Shopping lists, shared live, and Siri quick-add](docs/personal/lists.md)
- [Notifications](docs/personal/notifications.md)
- [What leaves your Mac: the network gate](docs/personal/network.md)
- [About me: people, places, responsibilities](docs/personal/about-me.md)
- [Records: documents, renewals, trip checks](docs/personal/records.md)
- [Chief of Staff and the green card](docs/personal/chief-of-staff.md)
- [Plans: school breaks, flight prices, trips](docs/personal/planning.md)
- [Keys, recovery and backup](docs/personal/keys-and-backup.md)
- [How SHIELD routes a request](docs/personal/router.md)
- [Your requests first, and a cool Mac](docs/personal/heat.md)
- [Memory](docs/personal/memory.md)
- [Voice and talk mode](docs/personal/voice.md)
- [The iPhone app](docs/personal/iphone.md)
- [Keeping it running](docs/personal/autostart.md)
- The framework's general documentation is in [docs/](docs/).

## Development

```bash
uv sync --extra dev --extra server
uv run pytest tests -q
uv run ruff check src tests
```

## License

Apache License 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
