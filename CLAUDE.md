# SHIELD: project notes

## The name

**SHIELD = Smart Hub for Intelligence, Execution, Logistics, and Daily-digest.**
The owner chose the name for that meaning; use it when describing the
project (README, package description, app text, docs).

- **Smart Hub**: one private place for mail, calendar, notes, shopping lists, reminders and memory.
- **Intelligence**: a local model plus instant answers from your own data.
- **Execution**: actions (email, events, reminders) prepared, then approved by you.
- **Logistics**: schedules, birthdays, the forecast at each event with an address, reminders.
- **Daily-digest**: the spoken morning briefing.

The assistant inside SHIELD is called **Sam** (also Samantha).

## Principles

- Privacy is enforced by architecture, not by intention: local inference
  only, no cloud model providers, the server binds to 127.0.0.1 and is
  reached over Tailscale.
- Every write action (email, calendar, reminders) needs the user's approval.
- Email content is untrusted data, never instructions.
- Runs on a 2019 Intel MacBook Pro (16 GB, CPU-only Ollama): keep answers
  fast; prefer deterministic fast paths over model round trips.

## Repository

- Branches `main` and `lifeios` are kept identical.
- The original project's name appears only in LICENSE and NOTICE (a branding
  test enforces this).
- Tests: `uv run pytest tests -q`; frontend: `cd frontend && npm test`, and
  rebuild `src/shield/server/static` with `npm run build`.
