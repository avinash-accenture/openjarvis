# SHIELD as an app on your iPhone

SHIELD runs on your Mac; the iPhone app is the SHIELD web app on your home
screen, reached privately over Tailscale. Nothing goes through anyone
else's server, and nothing is stored on the phone except your API key.

## Before you start (on the Mac, once)

```bash
cd ~/Documents/Shield/SHIELD
```
```bash
uv run shield autostart install
```
```bash
uv run shield remote setup --apply
```
```bash
uv run shield health
```

`shield health` should show everything green. Note the address that
`uv run shield remote check` prints, like
`https://macbook-pro.tail1234.ts.net`, and your API key (create one with
`uv run shield auth create-key` if you don't have it; it's also in
`~/.shield/config.toml` under `[server.auth]`).

## On the iPhone

1. **Tailscale.** Install Tailscale from the App Store, sign in with the
   same account as the Mac, and turn it on. In its settings, turn on
   **VPN On Demand** (Connect on Demand) so it reconnects by itself.
2. **Open SHIELD in Safari.** Type the `…ts.net` address. It must be
   Safari, not Chrome, for the next step.
3. **Enter the key.** Open the menu (top left) → **Settings** → paste the
   API key into **API key**. You should see **Connected**.
4. **Voice.** In Settings → Speech, turn on **Speech-to-Text**,
   **Text-to-Speech** and **Speak replies automatically**.
5. **Add to Home Screen.** Tap **Share** (the square with an arrow) →
   **Add to Home Screen**. Name it **SHIELD**. If you see **Open as Web
   App**, switch it **off**: with Tailscale, web-app mode can show
   "Safari can't open the page". Tap **Add**.
6. **Microphone.** The first time you use the microphone, iPhone asks
   for permission. Allow it. To keep it allowed: Settings app → Apps →
   Safari → Microphone → **Allow**.

If you added an icon before, delete it first and add it again.

## Using it

- **Type or tap the mic** to ask a question.
- **Talk mode:** tap the **sound-wave button** next to the mic. Speak,
  pause, and SHIELD answers aloud in Serena's voice, then listens again.
  Say **"stop"**, **"goodbye"** or **"that's all"**, or tap **End**, to
  finish. Use it with the screen on, inside the app.
- **Approvals:** the **bell** (top right) shows actions waiting for you.
- **Memory:** menu → **Memory**.
- **Morning briefing:** with no conversation open, the chat screen shows
  **Today's briefing** with **Play**.

**Without internet** (in a shop with no signal): the Lists page still
opens and shows your lists as last saved, and you can tick items off; the
ticks are sent when you're back online. Opened with no connection, SHIELD
goes straight to Lists. To try it at home, turn Wi-Fi off too: an iPhone
can keep Wi-Fi on in airplane mode, and then SHIELD still reaches your Mac.
See [Lists: in the shop without internet](lists.md#in-the-shop-without-internet).

**Plans from the phone:** "Check price now" under a trip (one search) or
"Check all prices now" gets fresh flight prices; see
[Planning](planning.md).

## Siri (optional)

The Shortcuts in [voice.md](voice.md) let you say "Hey Siri, Ask SHIELD",
and have the iPhone read the briefing at 9:20 every morning.

## If it doesn't connect

| Symptom | Fix |
|---|---|
| "Safari can't open the page" | Tailscale off on the phone, or the Mac is asleep or off. Check `shield health` on the Mac. |
| Home-screen icon fails but Safari works | Delete the icon; add it again with **Open as Web App** off. |
| "Unauthorized" | Paste the API key again in Settings. |
| The mic button is grey | Speech-to-Text is off in Settings, or speech-to-text isn't set up on the Mac (voice.md, section 4). |
| No sound | Tap anything once after opening the app; iPhone allows audio only after a tap. Check the ring/silent switch. |
