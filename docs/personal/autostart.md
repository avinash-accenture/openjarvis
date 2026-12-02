# Keeping SHIELD running: restarts and power cuts

One command sets up everything to start when you log in and to restart if
it stops:

```bash
cd ~/Documents/Shield/SHIELD && uv run shield autostart install
```

| Part | How it's kept running |
|---|---|
| **Ollama** | A LaunchAgent runs `ollama serve` on 127.0.0.1 only, restarts it within seconds if it stops, and keeps your `keep_alive` setting. |
| **SHIELD server** | A LaunchAgent runs `shield serve`. At login it waits up to 3 minutes for Ollama, and restarts after a crash. |
| **Morning briefing** | Runs at 9:10, and again at login if the Mac was off or asleep then (until noon). |
| **Tailscale** | Added to Login Items. Your iPhone address (Tailscale Serve) is kept by Tailscale across restarts. |

If the Ollama app is also in **Login Items** (System Settings → General →
Login Items), remove it so only one copy runs. SHIELD's copy uses the same
program and the same downloaded models.

Check everything at any time:

```bash
uv run shield health
```

## After an unexpected shutdown

- **Power cut:** a MacBook keeps running on its battery, so there's nothing
  to set (`shield health` says so). On a desktop Mac, let it start up again
  on its own when power returns:
  ```bash
  sudo pmset -a autorestart 1
  ```
- **Crash or forced restart:** macOS starts again normally.
- **Login is required.** LaunchAgents start when you log in. With FileVault
  on (the macOS default, and recommended), the Mac waits at the login
  screen after any restart, so SHIELD, Ollama and the iPhone connection
  come back once you log in. Turning FileVault off and enabling automatic
  login would remove that step, but anyone with the Mac would then get in
  without a password; that's not recommended for a Mac holding your mail.
- **Sleep:** the Mac must be awake to answer the phone. On power, turn on
  System Settings → Battery → Options → **Prevent automatic sleeping on
  power adapter when the display is off**.

## Undo

```bash
uv run shield autostart uninstall
```

This removes the Ollama, server and briefing LaunchAgents. Tailscale's login
item is left as it is.
