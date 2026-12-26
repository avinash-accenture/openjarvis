# Chief of Staff: official sources, checked rules, news

*code built and tested by avinash*

SHIELD's Chief of Staff keeps Sam's travel and immigration answers tied to
**official text**, and tells you when official news may affect the documents
in [Records](records.md).

## What it answers

| You ask | Sam answers from |
|---|---|
| "When can we travel to Canada?" | Records dates + the automatic visa revalidation rule |
| "Can we go to Mexico over spring break?" | Trip check, as a trip of up to 30 days in that window |
| "Until when can we travel abroad?" | Records; points to Canada/Mexico if revalidation may help |
| "Any immigration news?" | Official updates collected on this Mac that match your documents |

Example (placeholders): both US visa stamps expired, I-94s valid to Sep 30,
2027, Canada visitor visas valid:

> You can visit Canada (trips of 30 days or less) until about Sep 30, 2027,
> limited by the I-94. Your US visa stamp has expired, but automatic visa
> revalidation lets you come back on it. … Checked against the official text
> (U.S. Department of State (eCFR)) on 2026-12-26.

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
| IRCC entry requirements (canada.ca) | Visitor visa or eTA for Canada |
| USCIS news (RSS) | News |
| Federal Register (DHS, USCIS, CBP, State) | Rules and notices |

They are read through the network gate as the destination **official
sources**; only public pages are fetched, with no cookies and nothing about
you. Which news matches is decided on the Mac, from the kinds of documents on
file (H-1B, I-94, EAD…). Court and enforcement stories are skipped.

## Commands

```bash
uv run shield chief refresh   # read the sources now, check rules, collect news
uv run shield chief rules     # each rule, its sources, and its status
uv run shield chief sources   # when each source was last read
uv run shield chief news      # updates matching your documents (--all for everything)
```

The daily refresh runs from SHIELD's background loop when records exist,
and sends one lock-screen-safe notification when new matching news arrives.
Turn it off with `SHIELD_CHIEF_REFRESH=0`.

Data: `~/.shield/chief/chief.db` (folder 700, file 600): page snapshots,
rule checks, news.
