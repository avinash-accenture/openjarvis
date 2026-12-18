# Your requests first, and a cool Mac

The model on this Mac answers one request at a time. Some model work runs in
the background: the scheduled morning briefing, and memory extraction after
a chat. SHIELD keeps that work out of your way:

- **Your requests go first.** While you're talking to Sam (in the app, Siri,
  or the terminal), and for 30 seconds after each answer, background work
  waits before its next model call. A call that has already started
  finishes; it is never cut off halfway.
- **Background work waits while the Mac is hot.** When macOS limits the
  CPU's speed to cool down (`CPU_Speed_Limit` below 100 in
  `pmset -g therm`), background work pauses and lets it cool.
- **Background work waits while the Mac is on battery.**

Waiting for heat or battery is capped at 20 minutes per job, so the
briefing is late rather than missing. Your own requests never wait for heat.

## See it

```bash
shield workload status
```

```bash
shield workload log
```

`shield status` shows a Heat line, and each line in the router trace
(`~/.shield/logs/router.jsonl`) records the heat and power at the time, so
you can see whether heat slows answers down.

## Change it

```bash
shield config set workload.pause_on_battery false
```

```bash
shield config set workload.max_wait_minutes 10
```

```bash
shield config set workload.pause_when_hot false
```

## Help it stay cool

- Charge from the ports on the right side of a 2019 MacBook Pro; the left
  side runs hotter.
- Keep it on a hard surface or a stand, not on a bed or sofa.
- Fewer browser tabs and apps open leave more room for the model.
