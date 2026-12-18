# Notifications: approvals and the morning briefing

Sam can tell your iPhone (or any browser) when:

- **something waits for your approval**: an email, event or reminder you
  asked for ("Waiting for your approval: Add 'Dentist' on Fri Dec 18, 3:00
  PM"). Tapping it opens Actions. Things approved straight away (for example
  auto-approved reminders) don't notify you.
- **the morning briefing is ready**, or couldn't be made. Tapping it opens
  the Briefing page.
- **a responsibility is coming up** (10 minutes before), from your
  [about-me](about-me.md) file: "Meet Maya at the bus, 1:35 PM (Half day)".
  It follows that day's times and is skipped on days with no school.
  `shield config set notifications.reminder_minutes 15` changes the lead;
  `shield config set notifications.reminders false` turns them off.
- **an answer Siri couldn't wait for** is ready.

Timed reminders themselves already alert you through Apple Reminders.

## What leaves the Mac

Nothing, until a device turns notifications on. After that, each
notification goes from your Mac to that device's push service (Apple's, for
an iPhone) and on to the device. The message is encrypted for that device
(Web Push, RFC 8291): Apple sees that a notification was sent, when, and to
which device, but not what it says. SHIELD sends only to the known push
services (Apple, Google, Mozilla, Microsoft) and to nothing else. Your lists
key can't turn notifications on, so family members never see your approvals.

To keep the details off the lock screen ("Something is waiting for your
approval" instead):

```bash
shield config set notifications.details false
```

Turn one kind off with `notifications.approvals false` or
`notifications.briefing false`; all of them with `notifications.enabled false`.

## Setting it up

**On the Mac**, once:

```bash
cd ~/SHIELD && git pull
```

```bash
uv sync --extra server
```

```bash
uv run shield config set server.web_app_display standalone
```

```bash
launchctl kickstart -k gui/$(id -u)/com.shield.server
```

`uv sync` installs the encryption library; `standalone` makes the Home Screen
icon open SHIELD as an app, which iPhone needs for notifications.

**On the iPhone** (iOS 16.4 or later):

1. Delete the old SHIELD icon from the Home Screen if you have one.
2. In Safari, open your `https://…ts.net` address, tap **Share** › **Add to
   Home Screen**.
3. Open SHIELD from the new icon (not Safari). Enter your API key in
   Settings if it asks.
4. **Settings** › **Notifications** › **Turn on for this device**, then
   **Allow**.
5. Tap **Send a test**.

If the Home Screen app won't connect after switching to `standalone`, switch
back with `shield config set server.web_app_display browser` (notifications
then stop working on iPhone) and tell me what you see.

## On the Mac

```bash
shield notify          # which devices get notifications
shield notify test     # send a test to all of them
shield notify off      # stop all (or: shield notify off <id>)
```

## If notifications don't arrive

- `shield notify` shows a "last error" per device.
- **iPhone Settings › Notifications › SHIELD** must allow notifications, and
  a Focus mode can hold them back.
- Tailscale doesn't need to be on for notifications to arrive (they come
  through Apple), but the Mac must be awake and online when they're sent.
