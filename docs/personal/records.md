# Records: passports, visas and other documents (Layer 3)

`shield records` keeps the details you'd otherwise hunt for in a drawer:
passport, US visa stamp, I-94, I-797, EAD, green card, Canada visitor visa,
eTA/ESTA, driver's license, state ID, Global Entry, OCI. SHIELD uses the
dates to remind you to renew, to check a trip before you book it, and to
tell the Chief of Staff how far ahead you can plan travel.

It's the first part of the Layer-3 structured database; finance comes later
(see "What's next").

## Where it lives, and what protects it

- **One file on this Mac:** `~/.shield/records/records.db` (folder mode 700,
  file mode 600). It's outside the repository, so it's never committed.
- **Numbers and notes are encrypted** (AES-256-GCM) before they're written,
  with SHIELD's master key. On a Mac it's in your login Keychain as "SHIELD
  records" (this Mac only, not iCloud), not next to the file, so a copy of
  `records.db` can't be read. **Save its recovery code** (`shield keys
  recovery`) and make backups: see [Keys, recovery and
  backup](keys-and-backup.md).
- **Dates, kind and whose are plain**, so reminders and trip checks work
  without unlocking anything. They never leave the Mac either.
- **Nothing sends a number anywhere.** The API (`/api/records/...`, owner key
  only) returns kinds and dates, never numbers or notes. There are no write
  routes: you add documents on the Mac.
- **Masked if they slip out:** every document number is added to the PII
  masking list, so if one turns up in a note that goes through
  `/api/lifeios/mask` (Life IOS's Claude calls), it becomes
  `[document number 1]`.
- **Change log:** every add, change, removal and reveal is logged (what and
  when, never the values): `shield records status`.

Time Machine backs up `records.db` like any file; the numbers in it stay
encrypted. `shield backup` makes one encrypted file of all of SHIELD's data
that restores on any machine with your recovery code.

## Adding documents

```bash
shield records add passport --whose me --country India --issued 2019-04-02 --expires 2029-04-01
```

It asks whose document it is (a numbered list: you, then the people in
about-me.toml), then the number and any notes with hidden typing (so they
never land in your shell history).

```
Whose is it?
  1. me
  2. Jordan Example
  3. Maya Q Example
Number or name [1]:
```

`--whose` skips the question; a name or alias from about-me works
(`--whose Maya` is stored as "Maya Q Example"):

```bash
shield records add passport --whose Maya --expires 2031-01-01
```

It asks before adding a second document of the same kind for the same
person (usually you meant `edit`), and before using a name that isn't in
about-me. Fix one added under the wrong person with
`shield records edit 2 whose="Jordan Example"`.

```bash
shield records add us_visa --label "H-1B visa stamp" --expires 2027-10-01
```

```bash
shield records add i94 --expires 2028-09-30
```

```bash
shield records add canada_visa --expires 2027-08-01
```

```bash
shield records add drivers_license --country NJ --expires 2030-05-12
```

Kinds: `passport`, `us_visa`, `i94`, `i797`, `ead`, `advance_parole`,
`green_card`, `canada_visa`, `eta`, `drivers_license`, `state_id`,
`global_entry`, `oci`, `i140`, `i485`, `other` ("I-94", "driver's license",
"Canada visa", "advance parole", "I-512" work too).

Once the I-485 is filed, add it (`shield records add i485 --issued <filing
date>`) and, when it arrives, the advance parole document:

```bash
shield records add advance_parole --expires 2028-02-01
```

A combo card (an EAD that says "serves as I-512 advance parole") counts as
both: add it as an `ead` with a label that says so, e.g.
`--label "combo card, I-512 advance parole"`.

```bash
shield records list                      # everything, no numbers
shield records show 3 --reveal           # one document with its number (logged)
shield records edit 3 expires=2034-03-31 # after a renewal
shield records edit 3 number=            # asks for the new number, hidden
shield records remove 3
```

## Renewal reminders

Each document reminds you 6, 3 and 1 months before it expires, and once when
it has expired (`--remind 9,6,3` changes that). They come as push
notifications to your iPhone and Mac, checked once a day by the running
server. The lock screen shows only "A document on file expires in about 6
months"; which one is on the Mac:

```bash
shield records due              # expired or expiring in the next 6 months
shield records due --months 12
```

A document added late (say with 6 weeks left) gets one reminder, the 3-month
one, not three at once. Changing the expiry after a renewal starts its
reminders again.

## Checking a trip

```bash
shield records trip 2027-04-10 2027-04-18 --to Canada
shield records trip 2027-07-01 2027-07-21 --to India --who me --who "Maya Q Example"
shield records trip 2027-12-20 2027-12-27            # a US trip: valid ID
```

For each traveller it flags:

- **blocker:** no passport for travel abroad; passport, Canada visa or green
  card expiring before the trip ends;
- **warning:** under 6 months on the passport after the trip (many countries
  and airlines want 6); a US visa stamp, I-797 or EAD that ends before you're
  back (re-entry usually needs it); an I-94 that ends during the trip;
- **note:** no Canada visa on file for a Canada trip; a license expiring
  mid-trip.

**With an I-485 pending** (an `i485` on file and no green card yet), every
trip abroad also checks advance parole, because leaving without it abandons
the application (8 CFR 245.2(a)(4)(ii)):

- advance parole (or a combo card) valid through the trip: a note to carry it;
- advance parole that ends before you're back: blocker;
- none on file but a valid US visa stamp: warning, since the H-1/L-1
  exception (same employer, valid H or L visa; H-4/L-2 dependents with
  theirs) may apply; confirm with your attorney;
- none on file and no valid visa: blocker.

These compare the dates on file with common rules. They're not legal advice:
immigration questions still go to your attorney.

## Planning ahead: travel windows

```bash
shield records windows
```

```
  Alex Example: international travel OK until 2027-10-01 (limited by US visa stamp); Canada until 2027-08-01
```

That's the date the Chief of Staff plans against: the earliest of the
passport minus 6 months, the US visa stamp, I-797, EAD, green card and
I-94. A spring-break trip abroad after that date means renewing first.

## Ask Sam

Sam answers these from records straight away, on the Mac, without the
model (by voice or typed, in the app or with `shield ask`):

| Ask | Sam says |
|---|---|
| "When does my passport expire?" / "Is Maya's I-94 still valid?" / "When does my wife's visa expire?" | the date and how long is left; "time to start the renewal" within about 6 months (for an I-94 or I-797: talk to your attorney about an extension) |
| "What documents expire in the next 6 months?" / "Any of our papers need renewing this year?" | everything expired or expiring in that window, earliest first |
| "Can we travel to Canada in April?" / "Are our papers OK for summer 2027?" / "Can Maya travel to India from March 20 to March 28?" | blockers, things to check and notes per person (6-month passport rule, visas, I-94, Canada visa), and who's fine |
| "Until when can we travel abroad?" | each person's travel window and the family's together |
| "What documents do I have on file?" / "Show Maya's documents" | kinds and dates |
| "What's my passport number?" | never the number: how to see it on the Mac (`shield records show <id> --reveal`) |

- **People:** "my", "I" and "me" are you; "we", "our" and "family" are
  everyone on file; names, aliases and "my wife" / "my daughter" come from
  about-me.
- **When:** a month ("in April", "March 2027"), a season ("this summer",
  "spring break", "the winter holidays", "Thanksgiving"), a range ("from
  March 20 to March 28"), or a day (a week is assumed). With no date, Sam
  gives the travel windows instead. Seasons are approximate until the school
  calendar is in.
- **Where:** a country ("to Canada"), "abroad", or a US state or city
  (checked as a domestic trip: an ID that's valid, plus your I-94). Entry
  rules for other countries aren't in records; Sam says so.
- Questions that only mention a document ("remind me to renew my passport",
  "emails about the visa", "add passport photos to the Costco list") go
  where they did before.

## For Life IOS (the Chief of Staff)

The Life IOS copy of SHIELD reads the same database (its `lshield`
launcher sets `SHIELD_RECORDS_DIR=~/.shield/records`; re-run
`scripts/lifeios/setup-mac.sh` once to get that line). The CoS can ask:

| Route | Returns |
|---|---|
| `GET /api/records/windows` | per person: international travel OK until, limited by what |
| `GET /api/records/trip?start=…&end=…&to=Canada` | blockers, warnings and notes for a trip |
| `GET /api/records/due?months=6` | documents to renew |
| `GET /api/records/documents` | kinds, whose and dates (no numbers) |

Dates and kinds go to Claude only through `_llm.call()`, which masks names
first; numbers aren't in any of these answers.

## What's next

1. **School breaks as trip windows:** spring break, summer break and winter
   holidays from the school calendar, checked against each person's travel
   window automatically ("Spring break Apr 12–19: OK for everyone; summer:
   renew the visa stamp first").
2. **Finance:** accounts, balances and holdings in the same database
   (amounts plain for planning, account numbers encrypted), then
   recommendations and a house-purchase plan. Same rules: nothing leaves the
   Mac except masked, through `_llm.call()`.
