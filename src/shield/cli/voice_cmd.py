# ruff: noqa: E501
"""``shield voice``: which macOS voice SHIELD speaks with."""

from __future__ import annotations

import subprocess
import sys

import click
from rich.console import Console
from rich.markup import escape


@click.group("voice")
def voice() -> None:
    """Speaking voice (macOS say)."""


@voice.command("check")
@click.option("--say", "say_text", default="", help="Speak this text aloud.")
def check(say_text: str) -> None:
    """Show the configured voice, the one actually used, and British voices."""
    from shield.core.config import load_config
    from shield.speech import macos_say

    console = Console()
    speech = load_config().speech
    requested = speech.voice_id or macos_say._DEFAULT_VOICE
    console.print(
        f"Configured: [bold]{escape(requested)}[/bold] ({speech.tts_backend})"
    )
    if sys.platform != "darwin":
        console.print("[yellow]macOS voices are only available on a Mac.[/yellow]")
        return

    voices = macos_say.installed_voices()
    chosen = macos_say.resolve_voice(requested, voices)
    console.print(f"Used: [bold]{escape(chosen or 'the system voice')}[/bold]")
    british = sorted(name for name, locale in voices.items() if locale == "en_GB")
    console.print(
        "British English voices installed: "
        + (escape(", ".join(british)) if british else "none")
    )
    missing = [
        name
        for name in macos_say.BRITISH_FEMALE_VOICES
        if macos_say._best_edition(name, voices) is None
    ]
    if chosen is None or macos_say._split(chosen)[0] != macos_say._split(requested)[0]:
        console.print(
            f"\n[yellow]{escape(requested)} is not installed.[/yellow] Download it: "
            "System Settings > Accessibility > Spoken Content > System voice > "
            "Manage Voices > English (United Kingdom), then choose "
            f"{escape(requested)} (Premium or Enhanced sounds best)."
        )
    elif missing:
        console.print(
            f"Other British female voices you can download: {', '.join(missing)}."
        )
    if say_text:
        rate = str(round(175 * (speech.voice_speed or 1.0)))
        args = ["say", *(["-v", chosen] if chosen else []), "-r", rate, say_text]
        subprocess.run(args, check=False)


@voice.command("speed")
@click.option(
    "--text",
    default="Saturday looks wet in Boston, so take an umbrella.",
    help="Sentence to time.",
)
def speed(text: str) -> None:
    """Time how long each edition of your voice takes to speak a sentence.

    Premium voices sound best but are the slowest to produce on an Intel
    Mac; this shows whether the Enhanced or standard edition would start
    talking sooner.
    """
    import time

    from shield.core.config import load_config
    from shield.speech import macos_say

    console = Console()
    if sys.platform != "darwin":
        console.print("[yellow]macOS voices are only available on a Mac.[/yellow]")
        return
    speech = load_config().speech
    requested = speech.voice_id or macos_say._DEFAULT_VOICE
    voices = macos_say.installed_voices()
    base = macos_say._split(macos_say.resolve_voice(requested, voices) or requested)[0]
    editions = sorted(
        (name for name in voices if macos_say._split(name)[0] == base),
        key=lambda name: macos_say._QUALITY_RANK[macos_say._split(name)[1]],
    )
    if not editions:
        console.print(f"[yellow]{escape(requested)} is not installed.[/yellow]")
        return
    backend = macos_say.MacOSSayBackend()
    console.print(f'Timing: "{escape(text)}"\n')
    results = []
    for name in editions:
        times = []
        audio_seconds = 0.0
        for _ in range(3):
            started = time.perf_counter()
            result = backend.synthesize(
                text, voice_id=name, speed=speech.voice_speed or 1.0, output_format="wav"
            )
            times.append(time.perf_counter() - started)
            audio_seconds = max(0.0, (len(result.audio) - 44) / (22050 * 2))
        best = min(times[1:])  # the first run includes loading the voice
        results.append((best, name))
        console.print(
            f"  {escape(name):28} first {times[0]:.1f} s, then {best:.1f} s "
            f"for {audio_seconds:.1f} s of speech"
        )
    fastest = min(results)[1]
    current = requested if requested in editions else editions[0]
    console.print()
    timings = {n: t for t, n in results}
    if fastest != current and timings[fastest] < 0.6 * timings[current]:
        console.print(
            f"{escape(fastest)} starts talking sooner. To use it:\n"
            f'  shield config set speech.voice_id "{escape(fastest)}"\n'
            "then restart the SHIELD server."
        )
    else:
        console.print(f"{escape(current)} is a good choice: keep it.")
    console.print(
        "Replies start speaking after the first piece is ready, so the time "
        "above is roughly the pause before you hear her."
    )
