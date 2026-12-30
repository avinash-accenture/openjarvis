# Chief of Staff: official sources, checked rules, news

*code built and tested by avinash*

SHIELD's Chief of Staff is an agent that answers your immigration and travel
questions from **official text**, keeps itself up to date, and tells you when
official news may affect the documents in [Records](records.md). Ask Sam any
immigration question ("can an H-4 spouse get an EAD?") or use
`shield chief ask`.

## How it answers

```mermaid
flowchart LR
  q["Your question"] --> rules["Checked rules<br/>verified word for word"]
  q --> rec["Records (exact dates,<br/>trip checks, priority date)"]
  q --> mem["Memory: keywords + meaning (vectors)<br/>+ topic graph + dated facts"]
  mem -->|"not covered"| guard["Privacy guard<br/>query built from topics only,<br/>masking check, logged"]
  guard --> gate["Network gate<br/>official hosts only"]
  gate --> web["USCIS · Federal Register · eCFR"]
  web -->|"pages learned"| mem
  rules --> llm["Local model (Ollama)<br/>names masked, cites [1] [2]"]
  rec --> llm
  mem --> llm
  llm --> a["Answer + sources"]
  charts["USCIS filing charts<br/>every 6 hours"] -->|"dated facts"| mem
```

*code built and tested by avinash*

0. **Checked rules** come first, word for word, when the question is about
   one (see the list below); the model is told never to contradict them.
1. **Your records** answer exactly when they can (travel windows, trip
   checks with automatic visa revalidation).
2. **Memory** is searched three ways and the rankings are fused:
   keywords (SQLite FTS5), meaning (vectors from the local
   `nomic-embed-text` model), and the **topic graph** (passages about the
   question's forms, visa classes, agencies, countries, regulations and
   concepts, and the topics most often mentioned with them).
3. If memory doesn't cover the question, it **looks it up** on official
   sites and learns the pages it finds.
4. The **local model** writes a short answer from the numbered passages,
   citing them, with your documents shown to it only as kinds and dates
   ("You: US visa stamp (H-1B) expired …", "Family member 1: …"); names are
   masked and numbers are never included. Without a model, the passages are
   quoted.

## Privacy: what leaves the Mac

By architecture, not by intention:

- **Built, never copied.** A search query is made only from vocabulary
  topics found in your question ("H-1B automatic visa revalidation
  Canada"). Your words, names, dates and numbers can't be in it, because
  nothing else is put in.
- **Checked.** The query then goes through SHIELD's masking check
  (about-me names and aliases, record numbers, emails, phones, card
  numbers). If anything personal is found, it isn't sent.
- **USCIS pages are matched on the Mac.** The public USCIS site map is
  downloaded weekly and matched to your question here; only the chosen
  page addresses are requested.
- **Official hosts only**, through the network gate (destination
  "official sources"), and **every query and page address is logged**:
  `shield chief outbound` shows exactly what was sent.
- The memory holds public text only. Turn lookups off with
  `SHIELD_CHIEF_ONLINE=0` (memory only), or the agent with `SHIELD_CHIEF=0`.

## Keeping itself up to date

It runs inside `shield serve` (kept running by launchd), so it is on
whenever the Mac is awake; after sleep it catches up on the next check.

- **Every day:** re-reads the official sources, re-checks each rule word
  for word, collects USCIS and Federal Register news, and **learns the new
  immigration articles** into memory (court and enforcement stories
  skipped; the ones matching your documents first).
- **Every 6 hours, with an I-140 on file:** re-reads USCIS's filing charts.
  A new Visa Bulletin month is picked up within hours of USCIS posting it,
  stored as dated facts, and you get one notification if your category's
  cutoff moved (forward or back), and one when your date becomes current.
  The first run reads three years of history and stays silent.

## Memory: passages, a topic graph, vectors and dated facts

Three layers, one SQLite file on the Mac (`~/.shield/chief/memory.db`):

| Layer | What it holds | How it's searched |
|---|---|---|
| Passages | Official pages split into passages | Keywords (FTS5) and meaning (local `nomic-embed-text` vectors) |
| Topic graph | Forms, visa classes, agencies, regulations, concepts; which appear together | The question's topics and their neighbours |
| **Dated facts** | Subject, predicate, object with a validity window, e.g. "EB-2 India · filing cutoff · 15 Jan 2015 · January 2027" | By topic (graph) and by date: what was true when |

The dated facts follow [Graphiti](https://github.com/getzep/graphiti)'s
temporal context graph: each fact has a **validity window** and a **record
time**; when a source later says otherwise the old fact is **invalidated,
not deleted** (`superseded_by`), so the history stays; every fact points at
its **episode** (the official page and the reading it came from); facts hang
off topic nodes so graph search finds them. Like
[GBrain](https://github.com/garrytan/gbrain), retrieval is hybrid (keyword +
vector + typed graph) and works with no model at all.

What's different, on purpose: both need a database server or an embedding /
chat API key for their full features and send anonymous usage counts by
default. SHIELD extracts facts **deterministically** (parsers for USCIS's
charts and the rule checks), so a 4B model on a CPU isn't asked to produce
JSON, nothing leaves the Mac, and every source is an official government page.

```
shield chief facts                  # how many facts, superseded, readings
shield chief facts "EB-2 India"     # one subject's history, superseded values included
shield chief facts --changes        # where an official source corrected itself
shield chief timeline               # the cutoff month by month for your I-140 (or: EB-3 China); --final for Final Action Dates
```

## What it answers

| You ask | Sam answers from |
|---|---|
| "When can we travel to Canada?" | Records dates + the automatic visa revalidation rule |
| "Can we go to Mexico over spring break?" | Trip check, as a trip of up to 30 days in that window |
| "Until when can we travel abroad?" | Records; points to Canada/Mexico if revalidation may help |
| "Any immigration news?" | Official updates collected on this Mac that match your documents |
| "Is my priority date current?" / "When can I file my I-485?" | Your I-140 in records + the chart USCIS designates this month and next |
| "How has EB-2 India moved over the last year?" | Dated facts: the cutoff month by month, and the pace |
| "What documents do I need for the I-485?" | The USCIS checklist for you and each family member, ticked from records |

Example (placeholders): both US visa stamps expired, I-94s valid to Sep 30,
2027, Canada visitor visas valid:

> You can visit Canada (trips of 30 days or less) until about Sep 30, 2027,
> limited by the I-94. Your US visa stamp has expired, but automatic visa
> revalidation lets you come back on it. … Checked against the official text
> (U.S. Department of State (eCFR)) on 2026-12-26.

## Checked rules

| Rule | Regulation | Asked as |
|---|---|---|
| Automatic visa revalidation | 22 CFR 41.112(d) | "does revalidation apply…", visa stamp + Canada/Mexico |
| H-4 spouse EAD, category (c)(26) | 8 CFR 274a.12(c)(26), 214.2(h)(9)(iv) | H-4 + EAD / work permit |
| Visiting Canada: visitor visa or eTA | IRCC entry requirements | Canada + visitor visa / eTA |
| H-1B grace period (up to 60 days) | 8 CFR 214.1(l)(2) | grace period, laid off / lost my job |
| H-1B portability (changing employers) | 8 CFR 214.2(h)(2)(i)(H) | H-1B + change jobs / transfer / portability |
| Green card job portability (AC21, Supplement J) | 8 CFR 245.25 | I-485 + change jobs / portability, Supplement J |
| When you can file the I-485 | 8 CFR 245.1(g), USCIS filing charts page | priority date, Visa Bulletin, dates for filing |
| Work permit with a pending I-485, category (c)(9) | 8 CFR 274a.12(c)(9), USCIS I-765 and I-485 pages | I-765 / EAD / work permit + I-485 or green card |
| Travel with a pending I-485 (advance parole) | 8 CFR 245.2(a)(4)(ii), USCIS I-485 page | advance parole, I-131, travel + I-485 or green card |
| I-485 initial evidence | USCIS I-485 checklist page, USCIS I-485 page | used by `shield chief i485` |

H-4 EAD: H-4 status alone doesn't allow work. The H-4 spouse of an H-1B
worker may get an EAD only if the H-1B spouse has an approved I-140, or H-1B
time extended under AC21 sections 106(a) and (b); both must currently be in
H-1B and H-4 status; apply on Form I-765 under (c)(26).

## Automatic visa revalidation (22 CFR 41.112(d))

An expired US visa stamp is treated as valid for coming back after a trip of
**30 days or less** only in Canada or Mexico (F and J: adjacent islands
too), when:

- the I-94 is unexpired and you return within the stay it authorizes;
- you have kept, and will resume, your status;
- your passport is valid;
- you don't apply for a new US visa while away;
- you aren't a national of a state sponsor of terrorism.

Records checks the trip length, the I-94 date and the passport date. The
rest are listed in the answer. Always confirm with your attorney before
booking.

## How a rule stays accurate

- Rules live in `src/shield/chief/rules/*.toml`, written by hand from the
  official page. A model never writes or changes a rule.
- Each rule cites its source and copies **exact phrases** from it
  ("after an absence not exceeding 30 days solely in contiguous territory").
- Every day (and on `shield chief refresh`) SHIELD reads the page again. If
  every phrase is still there the rule is **verified**; if one is gone it is
  **changed**, and every answer that uses it warns that it may be out of date.
- If a site can't be reached, the last good copy is used and the failure is
  shown in `shield chief sources`.
- Forums and blogs are not sources: they can be wrong or out of date.

## Sources

| Source | What for |
|---|---|
| eCFR, 22 CFR 41.112 | Automatic visa revalidation (the regulation itself) |
| eCFR, 8 CFR 274a.12 and 214.2 | H-4 EAD (long sections are learned around the cited wording) |
| IRCC entry requirements (canada.ca) | Visitor visa or eTA for Canada |
| eCFR, 8 CFR 214.1, 245.1, 245.25 | Grace period, visa availability, green card job portability |
| USCIS I-485 checklist | The document list for `shield chief i485` |
| USCIS "Adjustment of Status Filing Charts" and its monthly chart pages | Which chart applies, and the employment-based cutoffs |
| USCIS news (RSS) | News |
| Federal Register (DHS, USCIS, CBP, State) | Rules and notices |

They are read through the network gate as the destination **official
sources**; only public pages are fetched, with no cookies and nothing about
you. Which news matches is decided on the Mac, from the kinds of documents on
file (H-1B, I-94, EAD…). Court and enforcement stories are skipped.

## Green card filing (I-485)

Your I-140 lives in records like any other document, with two extra
fields: the **priority date** and the **category** (EB-1/2/3). The country
of chargeability (usually your country of birth) goes in `--country`; the
receipt number is asked for hidden and encrypted.

```
shield records add i140 --whose me --category EB-2 --priority-date 2014-06-01 --country India --issued 2016-02-01
```

Every daily refresh reads USCIS's filing charts page: for this month and
next, which chart employment-based applicants must use (Dates for Filing or
Final Action Dates), then USCIS's copy of that chart. Your priority date must
be **earlier** than the cutoff for your category and country ("C" means
current). The first time it is, one notification says a filing window may be
open, without any detail on the lock screen.

**Final Action Dates: when approval can happen.** Filing is one chart; an
approval needs a visa number, which follows the **Final Action Dates** chart.
SHIELD keeps both, as separate dated facts:

- in months when USCIS designates the Final Action chart, USCIS's own page
  carries it;
- otherwise it tries the State Department's Visa Bulletin for that month on
  travel.state.gov (the Final Action table for employment-based cases); a
  month already read isn't asked again, and a page that refused is retried
  once a day at most;
- if that page can't be read (blocked, changed, or not posted yet), the month
  shows "not reachable" or "unreadable" with the link: nothing is guessed.

**travel.state.gov turns away automated requests** (a Cloudflare bot check
answers HTTP 403, from a Mac as well as from a server). SHIELD doesn't
disguise itself as a browser to get past it. Instead, once a month:

1. Open the month's bulletin in Safari (the link is in `shield chief i485`).
2. File > Save As, format **Page Source** or **Web Archive**.
3. Import it; it's read on this Mac and nothing is sent:

```
shield chief final-action ~/Downloads/visa-bulletin-for-january-2027.html
```

The file must be that month's bulletin with the employment-based Final
Action Dates table, or it's refused with the reason. An imported month is
kept: the 6-hourly check won't ask the site for it again.

History already on your Mac from Final Action months is reused, so the
  Final Action timeline starts with months of data on the first run.

The first time the Final Action Dates allow an approval for your date, one
lock-screen-safe notification says so.

```
shield chief timeline --final       # Final Action Dates by month, with the pace
```

Gaps in that history (months when only the filing chart was published, or a
page that couldn't be read) are marked "since <month>", so a jump across
them isn't read as one month's movement.

`shield chief i485` shows both: where your date stands, and the USCIS
initial-evidence checklist for you and each family member in records. Items
are ticked from records (passport, I-94, I-140) or by you:

```
shield chief i485 ready medical
shield chief i485 ready birth_certificate --whose "Jordan Example"
shield chief i485 skip prior_marriage --whose "Jordan Example"
```

**US citizens** (anyone whose passport on file is a US passport,
`--country USA`) never appear here: they don't file an I-485. Trip checks
skip US visas, I-94s and Canada visas for them too (a US citizen visits
Canada on the passport), and an OCI card counts as their visa for India.
To leave anyone else out: `shield chief i485 not-filing --whose NAME`.

The checklist wording is checked against uscis.gov like any rule. The I-693
medical must be filed with the I-485, so it is the item to start first.

**Work permit and travel (I-765, I-131).** The checklist has two optional
items for everyone filing: Form I-765 under category (c)(9), to work while
the I-485 is pending, and Form I-131 for advance parole, to travel abroad.
Both can go in the same package; for an I-485 filed on or after April 1,
2024 each has its own fee. On the I-131, select only item 5.A in Part 1.
Mark either "Not needed" if you won't use it.

Leaving the US with the I-485 pending abandons it unless advance parole was
granted first, or you're in H-1/L-1 status returning to the same employer
with a valid H or L visa (H-4/L-2 dependents with theirs). Trip checks
apply this once an `i485` is in records (see the records page).

### In the app: the Green card page

The phone app's **Green card** page (in the menu, under Areas) shows the
same thing without the command line:

- **Where you stand:** each I-140 with its category, priority date and
  chargeability, then this month's and next month's chart that USCIS
  designates, with the cutoff and "You can file", "Not yet" or "Unavailable".
- **Pace:** how far your date is past the latest cutoff and, from all stored
  history on that chart, roughly how many months away at the average pace
  (an extrapolation, not a forecast).
- **Approval:** under each month, the Final Action Dates cutoff and
  "Approval possible", "Not yet", "Unavailable" or "Not read" (with why).
- **Filing cutoff by month:** the last six bulletins, with earlier months
  a tap away; switch to **Final action** for the Final Action Dates history
  and its pace.
- **I-485 checklist:** one card per person who would file, with progress.
  Tap a box to mark an item ready (or untick it); optional items can be
  marked "Not needed". Items already in records (passport, I-94, I-140)
  are ticked for you. US citizens are listed as not filing.

It reads `/api/records/green-card` with your owner key. The answer never
holds a receipt or document number, and the lists-only key can't open it.
The one write is a checklist tick (`POST /api/records/green-card/checklist`),
which holds no document data.

## Commands

```bash
uv run shield chief ask "can an H-4 spouse get an EAD?"   # ask (add --offline or --no-model)
uv run shield chief memory    # pages, passages, topics and links learned (--pages to list)
uv run shield chief outbound  # exactly what was sent out
uv run shield chief learn https://www.uscis.gov/...   # add an official page
uv run shield chief refresh   # read the sources now, check rules, collect news
uv run shield chief rules     # each rule, its sources, and its status
uv run shield chief sources   # when each source was last read
uv run shield chief news      # updates matching your documents (--all for everything)
uv run shield chief i485      # green card filing: priority date vs the chart, and the document checklist
uv run shield chief timeline  # Visa Bulletin history for your category, with the pace
uv run shield chief facts     # the dated facts (temporal graph)
```

The daily refresh runs from SHIELD's background loop when records exist,
and sends one lock-screen-safe notification when new matching news arrives.
Turn it off with `SHIELD_CHIEF_REFRESH=0`.

For search by meaning, install the embedding model once (about 270 MB):
`ollama pull nomic-embed-text`. Without it, keywords and the graph still work.

Data: `~/.shield/chief/chief.db` (page snapshots, rule checks, news, the
outbound log) and `~/.shield/chief/memory.db` (passages, vectors, the topic
graph); folder 700, files 600.

**Limits.** Answers are only as good as the official pages it has learned and
the small local model; they always cite sources and say "not legal advice".
Forums and blogs aren't used.
