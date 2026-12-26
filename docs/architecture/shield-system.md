---
title: SHIELD system architecture
description: How SHIELD's parts fit together on your Mac, and which are built and tested
---

# SHIELD system architecture

**SHIELD = Smart Hub for Intelligence, Execution, Logistics, and Daily-digest.**
Everything below runs on one Mac (a 2019 Intel MacBook Pro, 16 GB,
CPU-only Ollama). The server listens on `127.0.0.1` only and your phone
reaches it over Tailscale. The only traffic that leaves the Mac goes through
one network gate: a town name for weather, and encrypted push notifications.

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
    records["Records database (Layer 3)<br/>documents, encrypted numbers, renewals, trip checks<br/><i>code built and tested by avinash</i>"]:::built
    chief["Chief of Staff agent<br/>graph + vector memory, checked rules, news;<br/>lookups send topics only<br/><i>code built and tested by avinash</i>"]:::built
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
  records -->|"trip dates"| chief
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
| Lists | Per-shop lists, live sync, quick-add, list-only logins | `src/shield/lists` | `tests/lists` | code built and tested by avinash |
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
| Records database (Layer 3) | Passports, visas, I-94, licenses: numbers and notes AES-GCM encrypted (key in the macOS Keychain); renewal reminders; trip checks; travel windows; read-only API without numbers | `src/shield/records/`, `src/shield/cli/records_cmd.py`, `src/shield/server/records_routes.py` | `tests/records` | code built and tested by avinash |
| Chief of Staff agent | Answers immigration questions from a local memory of official pages (keywords + vectors + topic graph) and the local model, with citations; looks up USCIS (site map matched on the Mac), Federal Register and eCFR with queries built only from vocabulary topics and checked by masking, all logged; rules re-checked daily word for word; official news learned daily | `src/shield/chief/`, `src/shield/cli/chief_cmd.py` | `tests/chief` | code built and tested by avinash |
| Reversible PII masking | Names, labelled values and fixed patterns (emails, phones, cards, SSNs, IBANs, accounts) to placeholders; token map on the Mac; names back in the reply | `src/shield/lifeios/masking.py` | `tests/lifeios/test_masking.py` | code built and tested by avinash |
| Areas page | One card per life area in the app | `frontend/src/pages/AreasPage.tsx`, `src/shield/server/areas_routes.py` | `frontend` (`npm test`), `tests/ontology/test_areas.py` | code built and tested by avinash |
| Ollama engine, agent base | Inference runtime and agent classes | `src/shield/engine`, `src/shield/agents` | `tests/engine`, `tests/agents` | framework base |
| Narrow model calls | Small model prompts for the router's misses | | | planned |
| Masked cloud exit | One SHIELD route that masks, calls the cloud model through the gate and unmasks. Today `life-ios-core`'s `_llm.call()` does those three steps itself through `/mask` and `/unmask` | | | planned |

## How a request flows

1. The phone or Siri sends the request to the server over Tailscale.
2. The router names its kind. Most kinds are answered by a fast path from
   your data, with no model call.
3. The rest wait in the priority queue, then go to Sam (the local model,
   through the local-only latch). Sam can read your data and *propose*
   actions; nothing is sent or changed until you approve it.
4. Anything that leaves the Mac goes through the network gate. Today that
   is a town name for weather and encrypted notifications; private details
   on the lock screen are masked by their labels.

More detail: [How SHIELD routes a request](../personal/router.md),
[About me](../personal/about-me.md),
[What leaves your Mac](../personal/network.md),
[Morning briefing](../personal/morning-briefing.md).
