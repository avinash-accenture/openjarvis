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
