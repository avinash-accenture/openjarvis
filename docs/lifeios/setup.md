# Life IOS with SHIELD: setup on a Mac

Life IOS is a separate project from the SHIELD personal assistant. This branch
(`lifeios`) adds a small, opt-in integration so Life IOS can run private-data
tasks on SHIELD's local model:

- `POST /api/lifeios/infer`: one plain call to the local model (classify,
  extract, redact, summarize). No agent, tools or memory context. Behind the
  API key and the local-only policy like the rest of `/api`.
- The Life IOS protected window (05:00–07:00, read from Life IOS's
  `cos-config.json`): `/v1/*` and `/api/*` answer 503 and approvals are
  refused. If the config can't be read, SHIELD fails closed.

All of it is off unless `LIFEIOS_COS_CONFIG` is set, which the `lshield`
launcher does. Plain `shield` commands behave exactly as before.

This copy of SHIELD keeps its own state in `~/.life-ios/shield` (not
`~/.shield`) and listens on port 8100 (not 8000), so it never touches your
other SHIELD install. Nothing here schedules a briefing or any other job.

## Layout

```
/Users/avimac/Documents/lifeios/      ← Life IOS root (any folder works)
├── shield/          this repo, branch lifeios
├── life-ios-core/   branch lifeios-local-inference
└── bin/lshield      launcher (created by the setup script)
```

Outside the root: `~/.life-ios/` (private state and secrets),
`~/Dropbox/_SYSTEM/Config` and `Scripts` (Life IOS config), and
`~/Obsidian/LifeIOS/Inbox`.

## 1. Get both repos

```bash
mkdir -p /Users/avimac/Documents/lifeios && cd /Users/avimac/Documents/lifeios
```
```bash
git clone -b lifeios https://github.com/avinash-accenture/SHIELD.git shield
```
```bash
git clone https://github.com/lifeios-labs/life-ios-core.git
```

## 2. Put life-ios-core on the local-inference branch

The commit is carried in this repo as a patch, because it isn't pushed to
`lifeios-labs/life-ios-core` yet.

```bash
cd /Users/avimac/Documents/lifeios/life-ios-core && git switch -c lifeios-local-inference
```
```bash
git am ../shield/scripts/lifeios/patches/life-ios-core-local-inference.patch
```

It changes `config/cos-config.json` (new `local_inference` block),
`scripts/_llm.py` (new `call_local`), `config/secrets.env.example`, and adds
`tests/test_llm_local.py`. Push the branch if you have access to that repo:

```bash
git push -u origin lifeios-local-inference
```

## 3. Install SHIELD's dependencies

```bash
cd /Users/avimac/Documents/lifeios/shield && uv sync --extra server
```

## 4. Run the setup script, create the key, run it again

The first run creates the launcher and copies the Life IOS config. The second
copies SHIELD's API key into `~/.life-ios/secrets.env` (never printed).

```bash
sh /Users/avimac/Documents/lifeios/shield/scripts/lifeios/setup-mac.sh
```
```bash
/Users/avimac/Documents/lifeios/bin/lshield init
```
```bash
/Users/avimac/Documents/lifeios/bin/lshield auth create-key
```
```bash
ollama pull qwen3.5:4b
```
```bash
sh /Users/avimac/Documents/lifeios/shield/scripts/lifeios/setup-mac.sh
```

Do not use `lshield init --digest`, `shield briefing install`,
`shield remote install-server` (its launchd name clashes with your other
SHIELD) or `life-ios-core/deploy.sh` (it puts the S-08/S-16 briefing jobs in
`~/Library/LaunchAgents`, which macOS loads at login).

## 5. Start it

```bash
/Users/avimac/Documents/lifeios/bin/lshield serve --port 8100
```

## 6. Check it

In a second terminal tab:

```bash
. ~/.life-ios/secrets.env && cd ~/Dropbox/_SYSTEM/Scripts && python3 -c "import _llm; print(_llm.call_local('classify','Reply with one word: task, note or receipt.','Pay Amex by Dec 2'))"
```

Expected: one word such as `task`. Between 05:00 and 07:00 Chicago time you
get `LocalUnavailable: SHIELD answered 503 ... protected window` instead, which
is correct.

Tests:

```bash
cd /Users/avimac/Documents/lifeios/shield && uv run pytest tests/lifeios -q
```
```bash
cd /Users/avimac/Documents/lifeios/life-ios-core && python3 -m unittest discover -s tests
```

## macOS notes

- The first time Terminal reads `~/Documents`, macOS asks for permission.
  Allow it.
- If iCloud "Desktop & Documents Folders" is on, iCloud syncs and may offload
  the repos and their `.venv`. Turn it off or keep the root outside Documents
  (for example `~/lifeios`). The setup script works from any root.
