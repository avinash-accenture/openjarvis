"""Native macOS text-to-speech backend using the built-in say command."""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from shield.core.registry import TTSRegistry
from shield.speech.tts import TTSBackend, TTSResult

logger = logging.getLogger(__name__)

#: British English female. macOS ships it as a free download (System Settings
#: > Accessibility > Spoken Content > System voice > Manage Voices > English
#: (United Kingdom)); the Premium and Enhanced editions sound most natural.
_DEFAULT_VOICE = "Serena"
_DEFAULT_RATE = 175

#: Used, in order, when the requested voice is not installed: British female
#: voices first, then Samantha (US, installed on every Mac).
BRITISH_FEMALE_VOICES = ("Serena", "Kate", "Stephanie", "Martha")
_FALLBACK_VOICES = (*BRITISH_FEMALE_VOICES, "Samantha")
#: British voices that are male, so never chosen as a British-female stand-in.
_BRITISH_MALE_VOICES = {"daniel", "arthur", "oliver", "jamie", "malcolm", "eddy"}
_QUALITY_RANK = {"premium": 0, "enhanced": 1, "": 2}
_VOICE_LINE = re.compile(
    r"^(?P<name>.+?)\s+(?P<locale>[a-z]{2,3}[_-][A-Za-z0-9]+)\s+#"
)

#: Output formats. ``say`` writes AIFF; others are converted with macOS's
#: built-in ``afconvert``. WAV plays in every browser; M4A (AAC) is small and
#: plays on iPhone, in Safari and in Shortcuts.
_AFCONVERT_ARGS = {
    "wav": ["-f", "WAVE", "-d", "LEI16"],
    "m4a": ["-f", "m4af", "-d", "aac"],
}
_FORMATS = {"aiff", "aif", *_AFCONVERT_ARGS}


def _convert(source: Path, output_format: str) -> Path:
    """Convert an AIFF file with macOS's afconvert."""
    afconvert = shutil.which("afconvert")
    if not afconvert:
        raise RuntimeError("macOS 'afconvert' command was not found.")
    target = source.with_suffix(f".{output_format}")
    completed = subprocess.run(
        [afconvert, *_AFCONVERT_ARGS[output_format], str(source), str(target)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if completed.returncode != 0 or not target.exists():
        raise RuntimeError(
            f"Audio conversion to {output_format} failed: {completed.stderr.strip()}"
        )
    return target


_VOICE_CACHE: Dict[str, Tuple[float, Dict[str, str]]] = {}
_VOICE_CACHE_SECONDS = 600.0


def installed_voices(say_path: Optional[str] = None) -> Dict[str, str]:
    """Installed ``say`` voices: full name (e.g. "Serena (Premium)") -> locale.

    Listing voices takes most of a second, so the list is kept for ten
    minutes instead of being read before every sentence.
    """
    say_path = say_path or shutil.which("say")
    if not say_path:
        return {}
    cached = _VOICE_CACHE.get(say_path)
    if cached and time.monotonic() - cached[0] < _VOICE_CACHE_SECONDS:
        return dict(cached[1])
    voices = _list_voices(say_path)
    if voices:
        _VOICE_CACHE[say_path] = (time.monotonic(), voices)
    return dict(voices)


def _list_voices(say_path: str) -> Dict[str, str]:
    try:
        listing = subprocess.run(
            [say_path, "-v", "?"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        ).stdout
    except (subprocess.SubprocessError, OSError):
        return {}
    voices: Dict[str, str] = {}
    for line in listing.splitlines():
        match = _VOICE_LINE.match(line)
        if match:
            voices[match["name"].strip()] = match["locale"].replace("-", "_")
    return voices


def _split(name: str) -> Tuple[str, str]:
    """ "Serena (Premium)" -> ("serena", "premium")."""
    match = re.search(r"\((premium|enhanced)\)\s*$", name, re.IGNORECASE)
    quality = match[1].lower() if match else ""
    # "Eddy (English (UK))" -> "eddy": drop any parenthesised qualifier.
    return name.split(" (")[0].strip().lower(), quality


def _best_edition(base: str, voices: Dict[str, str]) -> Optional[str]:
    """The highest-quality installed edition of voice *base*."""
    editions = [name for name in voices if _split(name)[0] == base.lower()]
    if not editions:
        return None
    return min(editions, key=lambda name: _QUALITY_RANK[_split(name)[1]])


def resolve_voice(requested: str, voices: Dict[str, str]) -> Optional[str]:
    """The installed voice to use for *requested*, or None for the system voice.

    A specific installed edition is kept ("Kate (Enhanced)"); a plain name
    picks that voice's best installed edition (Premium, Enhanced, standard). Otherwise the first installed
    British female voice, then any other British voice that is not male,
    then Samantha.
    """
    if not voices:
        return requested or _DEFAULT_VOICE  # cannot list; let say decide
    if requested in voices and _split(requested)[1]:
        return requested  # a specific edition, e.g. "Kate (Enhanced)"
    for candidate in (_split(requested)[0] if requested else "", *_FALLBACK_VOICES):
        if candidate:
            found = _best_edition(candidate, voices)
            if found:
                return found
            if candidate.lower() == "samantha":
                break
    british = sorted(
        (
            name
            for name, locale in voices.items()
            if locale == "en_GB" and _split(name)[0] not in _BRITISH_MALE_VOICES
        ),
        key=lambda name: _QUALITY_RANK[_split(name)[1]],
    )
    if british:
        return british[0]
    return None


@TTSRegistry.register("macos_say")
class MacOSSayBackend(TTSBackend):
    """Local text-to-speech using Apple's native speech synthesizer."""

    backend_id = "macos_say"

    def synthesize(
        self,
        text: str,
        *,
        voice_id: str = _DEFAULT_VOICE,
        speed: float = 1.0,
        output_format: str = "aiff",
    ) -> TTSResult:

        if sys.platform != "darwin":
            raise RuntimeError("macos_say is only available on macOS.")

        say_path = shutil.which("say")
        if not say_path:
            raise RuntimeError("macOS 'say' command was not found.")

        if not text or not text.strip():
            raise ValueError("Text cannot be empty.")

        if speed <= 0:
            raise ValueError("Speech speed must be greater than zero.")

        output_format = output_format.lower()
        if output_format not in _FORMATS:
            raise ValueError(
                f"macos_say supports {', '.join(sorted(_FORMATS))} output."
            )

        requested = voice_id or _DEFAULT_VOICE
        voice = resolve_voice(requested, installed_voices(say_path))
        if voice is not None and _split(voice)[0] != _split(requested)[0]:
            logger.warning(
                "Voice %r is not installed; using %r. Download it in System "
                "Settings > Accessibility > Spoken Content > System voice > "
                "Manage Voices.",
                requested,
                voice,
            )
        rate = round(_DEFAULT_RATE * speed)

        with tempfile.TemporaryDirectory(prefix="shield-say-") as temp_dir:
            base = [say_path, *(["-v", voice] if voice else []), "-r", str(rate)]
            completed = None
            if output_format == "wav":
                # say writes WAV itself: one process instead of say + afconvert.
                audio_path = Path(temp_dir) / "speech.wav"
                completed = subprocess.run(
                    [
                        *base,
                        "--file-format=WAVE",
                        "--data-format=LEI16@22050",
                        "-o",
                        str(audio_path),
                        text,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=180,
                    check=False,
                )
                written = audio_path.exists() and audio_path.stat().st_size > 0
                if completed.returncode == 0 and written:
                    output_format_done = True
                else:
                    completed = None
            if completed is None:
                output_format_done = False
                audio_path = Path(temp_dir) / "speech.aiff"
                completed = subprocess.run(
                    [*base, "-o", str(audio_path), text],
                    capture_output=True,
                    text=True,
                    timeout=180,
                    check=False,
                )

            if completed.returncode != 0:
                raise RuntimeError(
                    f"macOS speech synthesis failed: {completed.stderr.strip()}"
                )

            if not audio_path.exists() or audio_path.stat().st_size == 0:
                raise RuntimeError("macOS generated an empty audio file.")

            if output_format in _AFCONVERT_ARGS and not output_format_done:
                audio_path = _convert(audio_path, output_format)

            audio = audio_path.read_bytes()

        estimated_duration = len(text.split()) * 60.0 / rate

        return TTSResult(
            audio=audio,
            format=output_format,
            duration_seconds=estimated_duration,
            voice_id=voice or "system default",
            metadata={
                "backend": "macos_say",
                "local": True,
                "rate": rate,
            },
        )

    def available_voices(self) -> List[str]:
        return list(installed_voices())

    def health(self) -> bool:
        return sys.platform == "darwin" and shutil.which("say") is not None
