---
title: SHIELD system architecture
description: How SHIELD's parts fit together on your Mac, and which are built and tested
---

# SHIELD system architecture

**SHIELD = Smart Hub for Intelligence, Execution, Logistics, and Daily-digest.**
Everything below runs on one Mac (a 2019 Intel MacBook Pro, 16 GB,
CPU-only Ollama). The server listens on `127.0.0.1` only and your phone
reaches it over Tailscale. The only traffic that leaves the Mac goes through
one network gate: a town name for weather, encrypted push notifications,
and read-only requests to official government sites (eCFR, USCIS, Federal
Register, IRCC) that carry nothing about you.

## The diagram

Labels on each box:

- **code built and tested by avinash**: built, covered by tests, and checked
  in to the `lifeios` branch (which is kept identical to `main`).
- **planned**: designed, not built yet.
- **framework base**: inherited from the open-source framework SHIELD is
  built on (Apache-2.0, see NOTICE), used as is.

```mermaid
flowchart TB
  classDef built fill:#e6f4ea,stroke:#1e8e3e,color:#0d3b1e
  classDef planned fill:#f5f5f5,stroke:#9e9e9e,stroke-dasharray:5 4,color:#555
  classDef base fill:#e8eefc,stroke:#4a6fd8,color:#1b2c5c

  subgraph Devices["Your devices"]
    phone["iPhone / iPad home-screen app<br/>chat, talk mode, Lists, Actions, Memory<br/><i>code built and tested by avinash</i>"]:::built
    siri["Siri Shortcut quick-add<br/><i>code built and tested by avinash</i>"]:::built
    areaspage["Areas page in the app<br/><i>code built and tested by avinash</i>"]:::built
    gcpage["Green card page in the app<br/>I-140 standing, cutoff history, I-485 checklist ticks<br/><i>code built and tested by avinash</i>"]:::built
  end

  subgraph Mac["Your Mac · 127.0.0.1 · reached over Tailscale"]
    api["Server + API key<br/>loopback only, Tailscale host check<br/><i>code built and tested by avinash</i>"]:::built
    router["Request router<br/>taxonomy, classify, trace, 200-request test set<br/><i>code built and tested by avinash</i>"]:::built
    fast["Fast paths (no model)<br/>calendar, mail, lists, notes, maths, weather, about-me, areas, records<br/><i>code built and tested by avinash</i>"]:::built
    queue["Priority queue + heat governor<br/>your requests first, cool Mac<br/><i>code built and tested by avinash</i>"]:::built
    agent["Sam: tool-using agent<br/><i>code built and tested by avinash</i>"]:::built
    narrow["Narrow model calls from router misses<br/><i>planned</i>"]:::planned
    latch["Local-only latch<br/>no cloud engine can load<br/><i>code built and tested by avinash</i>"]:::built
    ollama["Ollama engine, local model<br/><i>framework base</i>"]:::base

    subgraph Data["Your data, read on the Mac"]
      mail["Apple Mail reader<br/>accounts, sent mail, sender names<br/><i>code built and tested by avinash</i>"]:::built
      cal["Calendar via EventKit<br/>forecast at each event<br/><i>code built and tested by avinash</i>"]:::built
      lists["Shopping lists, live sync<br/><i>code built and tested by avinash</i>"]:::built
      notes["Notes + reminders<br/><i>code built and tested by avinash</i>"]:::built
      memory["Personal memory you control<br/><i>code built and tested by avinash</i>"]:::built
    end

    subgraph Ontology["About me (ontology)"]
      aboutme["about-me.toml (encrypted or plain) → SQLite<br/>people, places, facts, responsibilities<br/><i>code built and tested by avinash</i>"]:::built
      days["Special days + reminders<br/>half days, breaks, school calendar<br/><i>code built and tested by avinash</i>"]:::built
      changes["Tell Sam what changed<br/>approve, undo, tidy<br/><i>code built and tested by avinash</i>"]:::built
      labels["Sensitivity labels + sources<br/><i>code built and tested by avinash</i>"]:::built
      links["Mail + calendar links<br/>senders, shared services, relatives<br/><i>code built and tested by avinash</i>"]:::built
      areas["Life areas<br/>one view per area<br/><i>code built and tested by avinash</i>"]:::built
    end

    actions["Actions you approve<br/>email, events, reminders; hash-chained log<br/><i>code built and tested by avinash</i>"]:::built
    briefing["Morning briefing by life area<br/>spoken + written report<br/><i>code built and tested by avinash</i>"]:::built
    lifeios["Life IOS local tier<br/>/api/lifeios/infer, protected window<br/><i>code built and tested by avinash</i>"]:::built
    masking["Reversible PII masking<br/>/api/lifeios/mask, unmask; token map stays on the Mac<br/><i>code built and tested by avinash</i>"]:::built
    records["Records database (Layer 3)<br/>documents, encrypted numbers, renewals, trip checks;<br/>I-140 priority date + category; US citizens skip visa checks<br/><i>code built and tested by avinash</i>"]:::built
    loop["Background loop<br/>reminders every 30 s · Visa Bulletin every 6 h · sources daily<br/><i>code built and tested by avinash</i>"]:::built
    subgraph Chief["Chief of Staff (immigration)"]
      chief["Chief of Staff agent<br/>checked rules lead, records answer exactly,<br/>local model cites official passages<br/><i>code built and tested by avinash</i>"]:::built
      i485["I-485 readiness + Visa Bulletin<br/>priority date vs designated chart + Final Action Dates, checklist, timeline, alerts,<br/>I-765 (c)(9) + advance parole rules<br/><i>code built and tested by avinash</i>"]:::built
      chiefmem["Chief memory<br/>passages + vectors + topic graph +<br/>dated facts (temporal graph)<br/><i>code built and tested by avinash</i>"]:::built
    end
    keys["Master key, recovery code, encrypted backup<br/>about-me encrypted at rest<br/><i>code built and tested by avinash</i>"]:::built
    gate["Network gate<br/>one exit, allowlist, log<br/><i>code built and tested by avinash</i>"]:::built
    cloudmask["Masked cloud exit<br/>one route: mask → cloud → unmask<br/><i>planned</i>"]:::planned
  end

  subgraph Out["Leaves the Mac (only through the gate)"]
    weather["Open-Meteo<br/>town name only"]
    official["Official sources (read only)<br/>eCFR, USCIS, Federal Register, IRCC; nothing about you sent"]
    push["Web Push, encrypted<br/>lock screen follows labels<br/><i>code built and tested by avinash</i>"]:::built
  end

  phone --> api
  siri --> api
  areaspage --> api
  api --> router
  router --> fast
  router --> queue --> agent
  router -.-> narrow
  agent --> latch --> ollama
  lifeios --> latch
  lifeios --> masking
  labels --> masking
  masking -.-> cloudmask
  records -->|"numbers to mask"| masking
  keys --> records
  keys -->|"encrypted at rest"| aboutme
  lifeios --> records
  fast --> Data
  fast --> Ontology
  fast -->|"dates, never numbers"| records
  agent --> Data
  agent --> actions
  links --> mail
  links --> cal
  areas --> links
  briefing --> areas
  briefing --> Data
  labels --> push
  actions --> push
  gate --> weather
  gate --> official
  chief --> gate
  chief --> chiefmem
  i485 --> chiefmem
  records -->|"trip dates, I-140 dates"| chief
  records -->|"priority date, category"| i485
  loop --> i485
  loop --> chief
  i485 -->|"alert, no detail on lock screen"| push
  gcpage -->|"read; checklist ticks"| i485
  gate --> push
  gate -.-> cloudmask
```

## Components

| Component | What it does | Code | Tests | Status |
|---|---|---|---|---|
| Server and API | FastAPI on `127.0.0.1`, API key, Tailscale host check | `src/shield/server` | `tests/server` | code built and tested by avinash |
| Request router | Matches each request to a known kind; plain code first | `src/shield/router` | `tests/router` (incl. 200+ request cases) | code built and tested by avinash |
| Fast paths | Answers common questions from your data in about a second | `src/shield/agents/fast_path.py` | `tests/agents/test_fast_path.py` | code built and tested by avinash |
| Priority queue, heat governor | Background model work waits for you, heat and battery | `src/shield/core/workload.py` | `tests/core/test_workload.py` | code built and tested by avinash |
| Local-only latch | Refuses any engine not on this Mac | `src/shield/security/local_only.py` | `tests/security/test_local_only.py` | code built and tested by avinash |
| Network gate | One exit, allowlist, log | `src/shield/security/egress.py` | `tests/security/test_egress.py` | code built and tested by avinash |
| Apple Mail reader | Accounts, sent mail, sender names, scope | `src/shield/connectors/apple_mail*.py` | `tests/connectors/test_apple_mail*.py` | code built and tested by avinash |
| Calendar | EventKit on macOS 14+, forecast at each event | `src/shield/connectors/apple_calendar*.py`, `src/shield/agents/event_weather.py` | `tests/connectors/test_apple_calendar*.py`, `tests/agents/test_event_weather.py` | code built and tested by avinash |
| Actions | Propose, approve once, fingerprint, expiry, audit chain | `src/shield/actions` | `tests/actions` | code built and tested by avinash |
| Lists | Per-shop lists, live sync, quick-add, list-only logins; offline on the phone (saved copy, ticks queued and sent when back, opens straight to Lists with no connection) | `src/shield/lists`, `frontend/src/lib/lists.ts` | `tests/lists`, `frontend/src/lib/lists-offline.test.tsx` | code built and tested by avinash |
| Personal memory | Active vs suggestion, provenance, never from email | `src/shield/personal_memory` | `tests/personal_memory` | code built and tested by avinash |
| About me | People, places, facts, responsibilities in SQLite | `src/shield/ontology` | `tests/ontology` | code built and tested by avinash |
| Special days, reminders | Half days and breaks move the bus times and reminders | `src/shield/ontology/school_days.py` | `tests/ontology` | code built and tested by avinash |
| Tell Sam what changed | Approved edits to about-me, undo, tidy | `src/shield/ontology/changes.py` | `tests/ontology/test_changes.py` | code built and tested by avinash |
| Labels and sources | What may appear where; "where did you get that?" | `src/shield/ontology/labels.py`, `sources.py` | `tests/ontology/test_labels_sources.py` | code built and tested by avinash |
| Mail and calendar links | Senders (incl. shared services like ParentSquare), events, relatives | `src/shield/ontology/links.py` | `tests/ontology/test_links.py` | code built and tested by avinash |
| Life areas | One view of an area: special days, duties, events, mail | `src/shield/ontology/areas.py` | `tests/ontology/test_areas.py` | code built and tested by avinash |
| Morning briefing | Spoken briefing, by life area first | `src/shield/agents/briefing_builder.py`, `src/shield/tools/digest_collect.py` | `tests/agents/test_briefing_*.py` | code built and tested by avinash |
| Push notifications | Encrypted Web Push; lock screen follows labels | `src/shield/push` | `tests/push` | code built and tested by avinash |
| Voice | Talk mode, streaming speech, Mac voices | `src/shield/speech` | `tests/speech` | code built and tested by avinash |
| Phone app | Home-screen web app: chat, Lists, Actions, Memory | `frontend/src` | `frontend` (`npm test`) | code built and tested by avinash |
| Life IOS local tier | `POST /api/lifeios/infer`, protected window | `src/shield/lifeios` | `tests/lifeios` | code built and tested by avinash |
| Master key and backup | One key for everything encrypted at rest (macOS Keychain / system keyring / file), recovery code, `shield backup`/`restore` (encrypted, cross-platform), `shield about encrypt`/`edit` (about-me and its database off disk) | `src/shield/security/master_key.py`, `src/shield/security/backup.py`, `src/shield/ontology/aboutfile.py`, `src/shield/cli/keys_cmd.py` | `tests/security/test_master_key_backup.py`, `tests/ontology/test_about_encrypted.py` | code built and tested by avinash |
| Records database (Layer 3) | Passports, visas, I-94, licenses, OCI, I-140 (priority date, category), I-485: numbers and notes AES-GCM encrypted (key in the macOS Keychain); renewal reminders; trip checks; travel windows (a US passport skips visa, I-94 and Canada visa checks); I-485 checklist status; API without numbers (read-only apart from checklist ticks) | `src/shield/records/`, `src/shield/cli/records_cmd.py`, `src/shield/server/records_routes.py` | `tests/records` | code built and tested by avinash |
| Chief of Staff agent | Answers immigration questions: checked rules first, then records, then a local memory of official pages and the local model, with citations; looks up USCIS (site map matched on the Mac), Federal Register and eCFR with queries built only from vocabulary topics and checked by masking, all logged; official news learned daily | `src/shield/chief/agent.py`, `search.py`, `outbound.py`, `src/shield/cli/chief_cmd.py` | `tests/chief/test_agent.py` | code built and tested by avinash |
| Checked rules | Visa revalidation, H-4 EAD, H-1B grace period, H-1B portability, AC21 (Supplement J), when to file the I-485, the I-485 checklist, Canada entry; anchors re-verified daily | `src/shield/chief/rules.py`, `src/shield/chief/rules/*.toml` | `tests/chief/test_chief.py`, `tests/chief/test_i485.py` | code built and tested by avinash |
| Chief memory | Passages (FTS5 + local vectors), topic graph, and dated facts (validity windows, superseded history, episodes) | `src/shield/chief/memory.py`, `src/shield/chief/facts.py` | `tests/chief/test_agent.py`, `tests/chief/test_facts.py` | code built and tested by avinash |
| Visa Bulletin and I-485 | Designated chart per month from USCIS, 36 months of history, 6-hourly check, movement and "current" alerts, timeline with pace, I-485 checklist per family member (US citizens left out) | `src/shield/chief/bulletin.py`, `src/shield/chief/i485.py`, `src/shield/chief/refresh.py` | `tests/chief/test_i485.py`, `tests/chief/test_facts.py` | code built and tested by avinash |
| Reversible PII masking | Names, labelled values and fixed patterns (emails, phones, cards, SSNs, IBANs, accounts) to placeholders; token map on the Mac; names back in the reply | `src/shield/lifeios/masking.py` | `tests/lifeios/test_masking.py` | code built and tested by avinash |
| Areas page | One card per life area in the app | `frontend/src/pages/AreasPage.tsx`, `src/shield/server/areas_routes.py` | `frontend` (`npm test`), `tests/ontology/test_areas.py` | code built and tested by avinash |
| Ollama engine, agent base | Inference runtime and agent classes | `src/shield/engine`, `src/shield/agents` | `tests/engine`, `tests/agents` | framework base |
| Narrow model calls | Small model prompts for the router's misses | | | planned |
| Green card page in the app | Each I-140's standing in the chart USCIS designates (this month and next), cutoff history and pace, the I-485 checklist per person with ticks; no receipt numbers | `frontend/src/pages/GreenCardPage.tsx`, `/api/records/green-card` in `src/shield/server/records_routes.py`, `overview()` in `src/shield/chief/i485.py` | `tests/chief/test_facts.py`, `frontend/src/pages/GreenCardPage.test.tsx` | code built and tested by avinash |
| Family planning: breaks, wishlist, flight prices | School breaks of 3+ days from the school calendar (summer from last to first day); home airports, preferred airlines and a travel wishlist in about-me; a plan per break with trip dates and document checks for trips abroad; Sam's answers (next break, ideas, deals, when to book, wishlist); the Plans page in the app (breaks, verdicts, booking window, wishlist add/remove); Ready to book cards; flexible dates ("Try other dates" inside the break); trips on your own dates (wishlist `dates`/`flex`, the `[trip]` booking rule); "Check price now" / "Check all prices now"; "Pay with miles?" for United and American (award search links, miles you note, cents per mile; no award API, no scraping); a morning briefing line for a price drop or a trip entering its best time to book; booked trips read from airline confirmation emails without a model (check-in and leave-by reminders, destination forecast, calendar entries for approval); flight-price watches within a monthly budget (weekly, every 3 days in the booking window, daily after), dated price history, "best time to book" advice per break kind, one alert per good price | `src/shield/planning/` (breaks, fares, ready, trips, miles), `src/shield/cli/plan_cmd.py`, `src/shield/cli/trip_cmd.py`, `src/shield/server/plans_routes.py`, `frontend/src/pages/PlansPage.tsx` | `tests/planning/test_planning.py`, `tests/planning/test_trips.py`, `frontend/src/pages/PlansPage.test.tsx` | code built and tested by avinash |
| Final Action Dates chart | When approval can happen: from USCIS in Final Action months, else the State Department's bulletin (travel.state.gov, once per month, never guessed if unreadable); separate dated facts, timeline and pace, alert, a line per month on the Green card page | `src/shield/chief/bulletin.py`, `i485.py`, `frontend/src/pages/GreenCardPage.tsx` | `tests/chief/test_facts.py` | code built and tested by avinash |
| I-765 / I-131 with the I-485 | Checked rules for the (c)(9) work permit and advance parole (8 CFR 274a.12(c)(9), 245.2(a)(4)(ii)); optional checklist items; trip checks flag travel with a pending I-485 and no advance parole | `src/shield/chief/rules/us_i485_ead.toml`, `us_i485_travel.toml`, `src/shield/records/rules.py` | `tests/chief/test_i485.py` | code built and tested by avinash |
| Masked cloud exit | One SHIELD route that masks, calls the cloud model through the gate and unmasks. Today `life-ios-core`'s `_llm.call()` does those three steps itself through `/mask` and `/unmask` | | | planned |

## Status: completed and pending

### Completed (code built and tested by avinash)

| Area | What's done |
|---|---|
| Access and safety | Loopback server, API key, Tailscale; local-only latch; network gate (one exit, allowlist, log); actions only after your approval, hash-chained log |
| Everyday answers | Router with a 200+ request test set; fast paths (calendar, mail, lists, notes, maths, weather, about-me, areas, records); priority queue and heat governor; Sam as Samantha too |
| Your data | Apple Mail (accounts, sent mail), Calendar via EventKit with forecasts, shopping lists with live sync and list-only logins, notes, reminders, personal memory |
| About me | People, places, facts, responsibilities; special school days; labels and sources; mail and calendar links; life areas and the Areas page |
| Daily digest and alerts | Spoken morning briefing by life area; encrypted Web Push with label-aware lock screens |
| Keys and privacy | Master key with recovery code, encrypted backup and restore, about-me encrypted at rest; reversible PII masking for Life IOS |
| Records | Passports, visas, I-94, licenses, OCI, I-140 (priority date, category), I-485; encrypted numbers; renewals; trip checks with visa revalidation; US citizens skip visa checks |
| Chief of Staff | Official sources, daily rule checks (9 checked rules), news, graph + vector memory, private lookups; I-485 readiness and checklist; Visa Bulletin every 6 hours with 36 months of history, timeline, pace and alerts; dated facts (temporal graph); the Green card page in the app; I-765 (c)(9) and advance parole rules, checklist items and trip checks; Final Action Dates (when approval can happen) |
| Docs | This page, the overview picture, the Chief of Staff and Records pages |

### Pending

| Item | Kind | Why it matters |
|---|---|---|
| Narrow model calls for the router's misses | Planned | Faster answers for "summarise this email" without the full agent |
| Masked cloud exit | Planned | One SHIELD route (mask, call, unmask) instead of Life IOS doing it itself |
| Family planning, next steps: briefing line, approved actions (hold dates, booking reminder, packing list), days off from work calendars ([design](family-planning.md)) | Planned | Breaks, wishlist, flight-price watch, Sam's answers and the Plans page are built |
| Final Action Dates for Dates-for-Filing months: import the saved bulletin once a month (`shield chief final-action`) | Your step | travel.state.gov answers SHIELD with a bot block (HTTP 403) on the Mac too; SHIELD doesn't get around it. The reader was tested with a layout fixture; the first real saved page confirms it |
| Verify on the Mac: the Chief of Staff with qwen3.5:4b, and `nomic-embed-text` embeddings | Check | Built and tested here with placeholders; not yet run on your Mac with the real model |
| Verify on the Mac: Visa Bulletin alerts reach the phone | Check | The push path is tested; the first real alert comes with the next bulletin |
| External drive backup: encrypted Time Machine, `shield backup` + `--verify`, weekly reminder, optional offsite drive | Your step | When the drive arrives |
| Inherited framework tests that fail in the cloud test environment (a missing optional `shield_rust` module, network-dependent tests, 10 server tests) and lint in inherited files | Tech debt | Unchanged by SHIELD's work; worth a clean-up pass |

## Chief of Staff in detail

```mermaid
flowchart LR
  classDef built fill:#e6f4ea,stroke:#1e8e3e,color:#0d3b1e

  subgraph Official["Official sites, read through the gate"]
    ecfr["eCFR regulations"]
    uscis["USCIS pages, news,<br/>monthly filing charts"]
    fr["Federal Register"]
    ircc["IRCC (Canada)"]
  end

  subgraph Mac["On the Mac"]
    refresh["Refresh<br/>daily: rules + news + articles<br/>every 6 h: filing charts"]:::built
    rules["Checked rules<br/>word-for-word anchors, re-verified daily"]:::built
    parse["Deterministic extraction<br/>chart parser, rule state"]:::built
    subgraph Mem["memory.db"]
      passages["Passages<br/>FTS5 keywords + local vectors"]:::built
      topics["Topic graph<br/>forms, classes, agencies, concepts"]:::built
      facts["Dated facts<br/>validity window, record time,<br/>superseded not deleted, episode"]:::built
    end
    recs["Records<br/>dates only to the agent"]:::built
    agent["Chief of Staff answer<br/>rules → records → memory → local model"]:::built
    i485["I-485 readiness<br/>designated chart, timeline, checklist"]:::built
    alerts["Alerts<br/>cutoff moved · date current"]:::built
  end

  Official --> refresh
  refresh --> rules
  refresh --> parse --> facts
  refresh -->|"pages learned"| passages
  passages --- topics --- facts
  rules --> agent
  recs --> agent
  passages --> agent
  facts --> agent
  facts --> i485
  recs --> i485
  i485 --> alerts
```

*code built and tested by avinash*

- **Checked rules** (visa revalidation, H-4 EAD, H-1B grace period, H-1B and
  AC21 portability, when to file the I-485, the I-485 checklist, Canada
  entry) are quoted word for word and re-verified against the regulation
  every day; a change marks the rule for review.
- **Memory** has three layers in one SQLite file: passages (keyword +
  vector search), the topic graph, and **dated facts**: subject, predicate,
  object with a validity window and record time, invalidated instead of
  overwritten, each traced to the official page it was read from (the
  temporal-graph design of Graphiti, built without a graph server or cloud
  model). The Visa Bulletin's monthly cutoffs (three years) live here.
- **Lookups** for questions memory doesn't cover send only a query built
  from immigration vocabulary, checked by masking, and logged.
- **Records** supply exact answers (travel windows, trip checks, priority
  date); the model sees kinds and dates, never names or numbers.

Details: [Chief of Staff](../personal/chief-of-staff.md).

## What runs when

| When | What | Leaves the Mac |
|---|---|---|
| Every 30 seconds | Reminders and special days | Push, if due |
| Every 6 hours, with an I-140 on file | USCIS filing charts: the charts page and the two designated months; dated facts; alerts | 3 requests to uscis.gov |
| Daily | Renewal reminders; official sources (rules, news, articles) re-read; about-me tidy | Requests to official sites, all logged (`shield chief outbound`) |
| First refresh | Visa Bulletin history (last 36 months), once | Up to 36 requests to uscis.gov |
| Morning | Briefing | Weather (town name) |

## How a request flows

1. The phone or Siri sends the request to the server over Tailscale.
2. The router names its kind. Most kinds are answered by a fast path from
   your data, with no model call.
3. The rest wait in the priority queue, then go to Sam (the local model,
   through the local-only latch). Sam can read your data and *propose*
   actions; nothing is sent or changed until you approve it.
4. Anything that leaves the Mac goes through the network gate. Today that
   is a town name for weather, encrypted notifications, and read-only
   requests to official sites; private details on the lock screen are
   masked by their labels.

More detail: [How SHIELD routes a request](../personal/router.md),
[About me](../personal/about-me.md),
[What leaves your Mac](../personal/network.md),
[Morning briefing](../personal/morning-briefing.md),
[Records](../personal/records.md),
[Chief of Staff](../personal/chief-of-staff.md).
