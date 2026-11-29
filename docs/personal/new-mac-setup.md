# Setting up SHIELD on a new Mac

For an Intel MacBook Pro (2019, 16 GB RAM) on macOS 26 Tahoe. Everything
runs on the Mac: the model, your mail and calendar, the voice. Nothing is
sent to a cloud service, and the server is reachable only from your own
devices over Tailscale.

## 1. Tools

```bash
xcode-select --install
```

Install [Homebrew](https://brew.sh), then:

```bash
brew install uv git ffmpeg cmake
```

Install [Ollama](https://ollama.com/download) (the Mac app) and
[Tailscale](https://tailscale.com/download/mac) (the Mac App Store or
standalone app; macOS 26 is supported). Sign in to Tailscale with the
same account you use on your iPhone.

## 2. SHIELD

```bash
cd ~/Documents
git clone https://github.com/avinash-accenture/SHIELD.git
cd SHIELD
uv sync --extra server
uv run shield init
```

`shield init` writes `~/.shield/config.toml` with the safe defaults: local
inference only, read-only tools, and the `personal` agent for the server.

If you used the assistant on your old Mac, copy its config folder's
`config.toml` and `digest.db` into `~/.shield/` instead, then check that
`[server] agent = "personal"`.

## 3. Model

On an Intel Mac, Ollama runs on the CPU (it does not use the AMD GPU), so
model size decides how long you wait:

| Model | Memory | Use |
|---|---|---|
| `qwen3.5:4b` | ~3.5 GB | **Recommended.** Chat and tool calls in seconds. |
| `qwen3.5:9b` | ~7 GB | Better writing, about twice as slow. Fine for the 9:10 briefing. |

```bash
ollama pull qwen3.5:4b
```

Set it in `~/.shield/config.toml`:

```toml
[intelligence]
default_model = "qwen3.5:4b"

[engine.ollama]
num_ctx = 16384     # 16 GB leaves room for long email threads
keep_alive = "30m"  # keep the model loaded between questions
```

Most calendar, birthday and "latest email from …" questions don't use the
model at all; they are answered straight from your data. `[agent] fast_path`
turns this on or off.

## 4. Mail and Calendar permissions

**Mail.** Mail's database is protected. Give **Full Disk Access** to the app
that runs SHIELD (Terminal, and `uv`/`python` if you use the background
server): System Settings → Privacy & Security → Full Disk Access. Then:

```bash
uv run shield mail doctor
```

This lists the accounts it found and how many Inbox messages each has for
the last 7 days. Rename or hide accounts if you like:

```toml
[mail]
account_names = { "<account id from mail doctor>" = "Work" }
exclude_accounts = ["Old account"]
```

**Calendar.** macOS 14 and later only allow Calendar through Apple's
EventKit. Run this once from Terminal and click **Allow** when macOS asks:

```bash
uv run shield calendar doctor
```

It shows the permission state and your next few events. If the background
server later says Calendar access is not granted, add the same app under
System Settings → Privacy & Security → Calendars.

## 5. Server and iPhone access

```bash
uv run shield remote install-server   # starts SHIELD at login (127.0.0.1 only)
uv run shield remote setup --apply    # Tailscale Serve: HTTPS on your tailnet
uv run shield remote check            # everything green, prints your URL
uv run shield auth create-key         # the API key for your devices
```

On the iPhone (with Tailscale connected), open the printed
`https://<mac>.<tailnet>.ts.net` in Safari, paste the API key, and add the
page to the Home Screen with **Open as Web App** switched off (see
[voice.md](voice.md)).

## 6. Briefing and voice

```bash
uv run shield briefing install-schedule   # every day at 9:10
uv run shield briefing run                # try it now
```

The voice is Serena, British English female (macOS `say`). Download her once
(System Settings → Accessibility → Spoken Content → System voice → Manage
Voices → English (United Kingdom) → Serena), then run
`uv run shield voice check --say "Hello"`. For speaking to SHIELD, whisper.cpp is
the dependable speech-to-text on an Intel Mac; the steps are in
[voice.md](voice.md).

## 7. Check it

```bash
scripts/verify_phase1_security.sh
scripts/ask.sh "What are my events for tomorrow?"
scripts/ask.sh "When is <name>'s birthday?"
scripts/ask.sh "Read my latest email from Walgreens"
```

Run `ask.sh` with `SHIELD_URL=https://<mac>.<tailnet>.ts.net` to test the
same way your phone connects.
