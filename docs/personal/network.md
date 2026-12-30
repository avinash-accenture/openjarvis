# What leaves your Mac

SHIELD keeps your data on this Mac. The **network gate** makes that a rule of
every SHIELD process, not a promise of each feature: every outgoing
connection is checked before it is made, and anything not allowed is refused
and written down.

## What is allowed

Always, because it never reaches the internet:

- this Mac (Ollama, the SHIELD server);
- your local network;
- your tailnet (your iPhone over Tailscale).

On the internet, only these:

| Destination | Why | What is sent |
|---|---|---|
| Open-Meteo | Weather | A town name, or its coordinates; never the event |
| SerpApi (Google Flights search) | Flight prices for trips you watch (`shield plan`), only after you add a key | Airport codes, two dates, the number of adults, children and infants; no names |
| Apple / Google / Mozilla / Microsoft push services | Notifications | Encrypted end to end; the service sees only size and timing |

Nothing else, including any cloud AI service. (Models run in Ollama on this
Mac; the local-only switch separately refuses any cloud model.)

```bash
shield egress status
```

## The log

Every request that leaves for the internet, and every one that was blocked,
is recorded on this Mac in `~/.shield/logs/egress.jsonl`:

```bash
shield egress log
```

```bash
shield egress log --blocked
```

## Allowing a host yourself

Check a host first:

```bash
shield egress check huggingface.co
```

Allow it (it is still logged every time):

```bash
shield config set security.egress_allow '["huggingface.co"]'
```

Then restart SHIELD:

```bash
launchctl kickstart -k gui/$(id -u)/com.shield.server
```

`security.egress = "log"` records without blocking, for troubleshooting.
`"off"` doesn't start the gate; `shield egress status` warns when it is off.
Once a SHIELD process is enforcing, it can't be relaxed without a restart.

## A second lock: LuLu

The gate covers SHIELD's own processes. Other programs on the Mac are outside
it: Ollama (which downloads models when you run `ollama pull`), Mail, and
Tailscale itself. For a lock that doesn't depend on SHIELD's code at all, use
[LuLu](https://objective-see.org/products/lulu.html), a free, open-source
firewall for the Mac that asks before any program connects out:

- allow `ollama` only while you pull a model;
- allow SHIELD's Python (`readlink -f ~/shield/.venv/bin/python`) only to the
  hosts in the table above.

## If something needs the internet later

A masked path is planned: send as little as possible, swap names for
placeholders using what SHIELD knows about your people and places, show you
exactly what will be sent for approval, and put the names back on this Mac.
