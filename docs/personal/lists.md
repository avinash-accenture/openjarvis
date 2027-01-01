# Lists: shopping lists shared live

One list per shop (Costco, Trader Joe's and Patel Brothers to start), plus any
list you name. Kept on your Mac in `~/.shield/lists.db`. Everyone you share
them with sees each change on their phone within about a second.

## Ask Sam

In chat, talk mode, or the phone Shortcut below. These are answered instantly
by SHIELD itself, without the model:

| You say | Sam does |
|---|---|
| "What do I need to buy from Costco?" | "From Costco you need 3 things: milk, eggs and paper towels." |
| "What do I need to buy?" / "What's on my grocery list?" | Everything, shop by shop |
| "Add milk, eggs and paper towels to Costco" | Adds three items |
| "Put ghee on my Patel Bros list", "we need olive oil from Costco" | Adds them |
| "We're out of dish soap" | Adds to Groceries (unless a shop's list already has it) |
| "I bought the eggs", "cross off milk", "remove bananas from TJ's" | Ticks them off |
| "Read my list from Costco", "read my Costco list" | Reads it |
| "Clear my Costco list" | Empties it |
| "Add nails to the Home Depot list" | Makes a Home Depot list and adds them |

Shop names are forgiving: "traders joe", "Trader Joe's", "TJ's" and "TJs" are
all Trader Joe's; "Patel", "Patel Bros" are Patel Brothers. Adding something
already on the list doesn't add it twice. A ticked item stays (struck through)
until you clear it, so a wrong tick can be undone by anyone.

Your shops are a setting:

```bash
shield config set lists.stores '["Costco", "Trader Joe'"'"'s", "Patel Brothers", "Wegmans"]'
```

### Why lists change without approval

Emails, events and reminders change things outside SHIELD, so they wait for
your approval. A list lives only in SHIELD, so adding or ticking happens at
once. Words that came from an email never change a list: in a turn where an
email was read, list commands are ignored.

## The Lists page

**Lists** in the sidebar (or `/lists` on your phone). Tap a shop, type
"milk, eggs" and press Add; tap the circle to tick an item off. "Live" in the
corner means changes are arriving as they happen; after a dropped connection
it catches up by itself, so nothing is missed.

## From the command line

```bash
shield lists                      # everything still to buy
shield lists show costco --all    # including ticked-off items
shield lists add costco "milk, eggs" bananas
shield lists done milk
shield lists clear costco         # remove ticked-off items
shield lists say what do I need from costco
```

## Sharing with your family

Two ways to share, and neither opens your mail, calendar, notes, memory or chat.

**1. A lists key** (simplest). On the Mac:

```bash
shield lists key
```

It prints a key starting `shield_lists_`. It opens only `/api/lists` and
`/api/quick`. On their phone (on your tailnet, see
[Remote access](remote-access.md)), open:

```
https://<your-mac>.<tailnet>.ts.net/lists#key=<the key>
```

The app saves the key, removes it from the address bar and shows only the
lists. Add it to the home screen. `shield lists key --new` replaces the key
(the old one stops working at once); `shield lists key --remove` turns it off.

**2. Their Tailscale login.** If you use `server.tailscale_allowed_logins`,
add them as list-only people. Tailscale proves who they are, and SHIELD holds
them to the lists even if they had your API key:

```bash
shield config set server.tailscale_list_only_logins '["priya@example.com"]'
shield config set lists.people '{"priya@example.com" = "Priya"}'
```

Items then show "added by Priya" / "ticked by Priya".

## Quick-add from the iPhone (Siri and Shortcuts)

One Shortcut does both: adding and asking.

1. Shortcuts > **+** > name it **Sam**, so you can say "Hey Siri, Sam".
   Siri may still pick a contact named Sam: "Ask …", "Tell …" and
   "Message …" always go to contacts, and a bare name sometimes does. If it
   does, rename the Shortcut to something no contact is called, such as
   **Hey Sam** ("Hey Siri, hey Sam"), **Sam please** or **Shield**.
2. **Dictate Text**.
3. **Get Contents of URL**
   - URL: `https://<your-mac>.<tailnet>.ts.net/api/quick`
   - Method: **POST**
   - Headers: `Authorization` = `Bearer <your API key or the lists key>`
   - Request Body: **JSON**, key `text`, value **Dictated Text**
4. **Get Dictionary Value**: key `text` from **Contents of URL**.
5. **Speak Text** (or **Show Result**).

Then: "Hey Siri, Sam", wait for the prompt, and say "add Amul milk to buy from Costco" or "what do I need
from Costco?". The answer comes back in about a second; it never waits for
the model. With your own API key the same Shortcut also prepares calendar
events ("add dentist on Friday at 3pm", "schedule lunch with Priya tomorrow
at noon at Olive Garden"), reminders ("remind me to call mum at 6pm") and
notes ("note: …"). Events and reminders wait for your approval, and your
iPhone gets a notification for them (see [Notifications](notifications.md)).
A sentence without a clear day and time is left for the app.

For the shop itself, make a second shortcut with **Text** "what do I need
from Costco?" instead of Dictate Text, and add it to the home screen.

The same shortcut works on the Mac (Shortcuts app, "Hey Siri").

### Ask anything (with your own API key)

With your own API key (not the lists key), anything the Shortcut can't
answer instantly goes to the full assistant on the Mac. If the answer is
ready within about 20 seconds Siri speaks it; otherwise Sam says "I'll send
the answer to your phone" and it arrives as a notification (see
[Notifications](notifications.md)). To keep a shortcut instant-only, add
`full` = **false** to its JSON body.

### Hands-free with Siri or the Action Button

A looping version keeps listening until you say "that's all", without
opening the app:

1. Shortcuts > **+** > name it **Talk to Sam**.
2. **Repeat** 20 times, and inside it:
   1. **Dictate Text**.
   2. **Get Contents of URL**: the same URL, method, header and body as above.
   3. **Get Dictionary Value**: key `text` from **Contents of URL** > **Speak Text**.
   4. **Get Dictionary Value**: key `end` from **Contents of URL**.
   5. **If** Dictionary Value **is** `true` (or "has any value") > **Stop This Shortcut**.
3. Start it with "Hey Siri, talk to Sam", or on an iPhone with an Action
   Button: Settings > Action Button > **Shortcut** > Talk to Sam. One press,
   no screen.

Saying "stop", "that's all", "no thanks" or "bye" ends the loop (SHIELD
answers `"end": true`).

## In the shop without internet

The Lists page works with no signal, as long as it has been opened once
on that phone while connected (it is saved each time it updates).

- **Open SHIELD from the home screen as usual.** The app itself is stored
  on the phone. With no connection it goes straight to Lists (from any other
  page, tap **Open Lists** in the Offline bar), showing the copy saved last
  time, with "Offline: showing your lists from today 3:42 PM".
- **Tick items off.** Ticks show at once and wait on the phone; when the
  phone can reach your Mac again they are sent in the order you made them.
  A tick for an item someone deleted meanwhile is dropped, and one already
  ticked on another phone is skipped.
- **Adding, deleting and clearing need a connection.** They're hidden or
  explain why while offline.
- **What is saved:** only the shared lists, only in this phone's storage,
  and only for the key that opened them. A different key on the phone
  doesn't see them, and the saved copy is removed. Nothing else (mail,
  calendar, records, chat) is saved for offline use.

## How the sync works

Each change gets a number in `lists.db`, with the item as it now is. The app
opens `/api/lists/stream?since=<last number>` (Server-Sent Events over your
tailnet) and applies changes as they come; after a dropped connection it asks
again from the last number it saw. Changes from the CLI, Sam or another phone
all go through the same log. An edit made from an older copy of an item is
refused instead of overwriting someone else's.

## If nothing happens

**The Lists page says "The string did not match the expected pattern"** (or,
after this update, "SHIELD on your Mac doesn't have Lists yet"), **and the
Shortcut says nothing.** The SHIELD server on the Mac is running code from
before Lists. Update it and restart it:

```bash
cd ~/SHIELD && git pull
```

```bash
launchctl kickstart -k gui/$(id -u)/com.shield.server
```

Then check it from the Mac (put your API key after `Bearer `):

```bash
curl -s -X POST http://127.0.0.1:8000/api/quick -H "Authorization: Bearer shield_sk_..." -H "Content-Type: application/json" -d '{"text": "what do I need to buy from Costco?"}'
```

It should print `{"text": "From Costco you need …", …}`.

**Still silent?** Temporarily add **Show Result** with **Contents of URL**
right after Get Contents of URL; it shows what SHIELD answered:

- `Missing Authorization header` / `Invalid API key`: check the header is
  `Authorization` = `Bearer <key>` (one space, no quotes, no line break).
- `Not Found` or a web page: SHIELD on the Mac still needs the update above.
- A connection error: turn Tailscale on on the iPhone.
