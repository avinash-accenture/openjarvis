<div align="center">
  <img alt="SHIELD" src="assets/Shield_Horizontal_Logo.png" width="400">

  <p><b>Smart Hub for Intelligence, Execution, Logistics, and Daily-digest</b></p>
  <p><i>A private personal assistant that lives on your Mac.</i></p>
</div>

---

**SHIELD** stands for **S**mart **H**ub for **I**ntelligence, **E**xecution,
**L**ogistics, and **D**aily-digest:

| | |
|---|---|
| **Smart Hub** | One private place on your Mac for your mail, calendar, notes, reminders and memory, reachable from your iPhone. |
| **Intelligence** | A local model answers questions about your day and the world; common questions are answered instantly from your data. |
| **Execution** | SHIELD prepares emails, events and reminders; nothing is sent or changed until you approve it. |
| **Logistics** | Schedules, birthdays, weather against your plans, reminders: the day-to-day organising. |
| **Daily-digest** | A spoken morning briefing of your calendar and important mail. |

Your assistant inside SHIELD is called Sam (or Samantha).

SHIELD reads your Apple Mail and Calendar, briefs you every morning at 9:10,
answers questions by text or voice, and is reachable from your iPhone. All of
it runs on your own Mac with a local model. Privacy is enforced by the
architecture, not by good intentions:

- **Local inference only.** A process-wide latch refuses any engine that is
  not on this machine. Cloud model providers cannot be enabled by accident.
- **You approve every action.** An allowlist decides which tools can run at
  all. Mail and calendar tools only read; SHIELD can *propose* an email,
  event or reminder, but only you can approve it, outside the chat.
- **No public exposure.** The server binds to `127.0.0.1` only, needs an API
  key, and is reached from your devices over Tailscale (WireGuard). Funnel and
  public tunnels are refused.
- **Email is untrusted.** Message bodies are marked as data, never
  instructions, and answers cite their sources (`[m1234]`, `[e1a2b3c4]`).

## What it does

| | |
|---|---|
| **Morning briefing** | Calendar, birthdays and important mail at 9:10, spoken in a British English female voice (Serena). Built from your data, not invented by the model. |
| **Ask anything** | "What are my events tomorrow?", "When is Priya's birthday?", "Read my latest email from Walgreens". Common questions are answered straight from your data in about a second; the rest go to the local model. |
| **Actions you approve** | "Email Sam I'm late", "move my dentist to Thursday", "remind me at 6". SHIELD prepares it; you approve each one with a tap. |
| **Notes** | "Note: call the plumber". Search them later by asking, or on the Notes page. |
| **Reminders** | "Remind me to call mum tomorrow at 6pm" goes to Apple Reminders once you approve it. |
| **Memory you control** | "Remember that Priya lives in Boston." Kept on your Mac, cited when used, editable and deletable on the Memory page. Never passwords or account numbers; never trusted from email. |
| **iPhone and iPad** | A home-screen web app over your tailnet, plus a Shortcut for Siri. |
| **Voice** | Talk mode: speak, pause, hear the answer in Serena's voice, keep going. Transcribed on your Mac. |
| **Always on** | `shield autostart install` keeps Ollama, the server, Tailscale and the briefing running across restarts; `shield health` checks it all. |
| **Diagnostics** | `shield health`, `shield mail doctor`, `shield calendar doctor`, `shield bench personal` (which model suits this Mac). |

## Get started

See **[Setting up SHIELD on a new Mac](docs/personal/new-mac-setup.md)**. In
short:

```bash
git clone https://github.com/avinash-accenture/SHIELD.git && cd SHIELD
uv sync --extra server
uv run shield init
ollama pull qwen3.5:4b
uv run shield mail doctor && uv run shield calendar doctor
uv run shield remote install-server && uv run shield remote setup --apply
```

## Documentation

- [Security baseline](docs/personal/security-baseline.md)
- [Morning briefing](docs/personal/morning-briefing.md)
- [Remote access](docs/personal/remote-access.md)
- [Personal agent](docs/personal/personal-agent.md)
- [The three assistants: briefing, notes, reminders](docs/personal/assistants.md)
- [Actions you approve](docs/personal/actions.md)
- [Memory](docs/personal/memory.md)
- [Voice and talk mode](docs/personal/voice.md)
- [The iPhone app](docs/personal/iphone.md)
- [Keeping it running](docs/personal/autostart.md)
- The framework's general documentation is in [docs/](docs/).

## Development

```bash
uv sync --extra dev --extra server
uv run pytest tests -q
uv run ruff check src tests
```

## License

Apache License 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
