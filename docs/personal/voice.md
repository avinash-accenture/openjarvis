# Voice, iPhone app, and the 9:10 briefing

Everything here stays on your Mac and your devices. Speech is synthesised by
macOS (`say`, Serena: British English, female) or by the iPhone itself; speech-to-text runs on the Mac
with whisper.cpp. Nothing goes to a cloud speech service (local-only mode
blocks them).

## 1. A British English female voice

Serena (British English, female) at 0.72 is the default voice for chat
replies and the briefing. macOS doesn't install her by default, so download
her once on the Mac:

System Settings → Accessibility → Spoken Content → System voice → **Manage
Voices…** → English (United Kingdom) → **Serena** (Premium sounds best;
Enhanced is smaller).

Then check what SHIELD will use and hear it:

```bash
shield voice check --say "Good morning. Here is your briefing."
```

The best installed edition is chosen automatically (Premium, then Enhanced,
then standard). If Serena isn't installed, SHIELD uses another British female
voice (Kate, Stephanie, Martha), then Samantha, and logs which. It never
picks a male voice by mistake. To choose another voice, in
`~/.shield/config.toml`:

```toml
[speech]
tts_backend = "macos_say"
voice_id = "Serena"      # or "Kate", "Stephanie", "Martha", "Kate (Enhanced)"
voice_speed = 0.72
```

Audio is produced as WAV for chat replies and AAC (`.m4a`) for the briefing,
which plays on the Mac, on iPhone and in Shortcuts.

## 2. Spoken replies in the app

In the app: **Settings → Speech → Text-to-Speech** on, then **Speak replies
automatically** on. Every answer
is then read aloud in Serena's voice (citations, links and formatting are
not spoken). Each reply also has a speaker button to replay it.

On iPhone, audio can only start after you have tapped something on the page;
the app unlocks its player on your first tap, so after sending your first
question replies play by themselves.

## 3. Talk mode (hands-free conversation)

Tap the **sound-wave button** next to the microphone. SHIELD listens, waits
for you to pause, answers aloud, and listens again, like a phone call. Say
**"stop"**, **"goodbye"** or **"that's all"** (or tap **End**) to finish; it
also ends after a while of silence. Audio is recorded only while SHIELD is
listening, never while it speaks, and is transcribed on your Mac. Talk mode
needs Speech-to-Text on and set up (below) and works in Safari on iPhone and Mac.

## 4. Asking by voice

Two ways:

- **iPhone keyboard dictation** (no setup): tap the microphone on the keyboard
  while typing in the chat box.
- **The app's microphone button**: records on the phone, transcribes on your
  Mac with whisper.cpp. Setup on the Mac (once):

  ```bash
  xcode-select --install
  ```

  ```bash
  git clone https://github.com/ggml-org/whisper.cpp ~/Documents/whisper.cpp
  ```

  ```bash
  cd ~/Documents/whisper.cpp && cmake -B build && cmake --build build -j --config Release
  ```

  ```bash
  sh ./models/download-ggml-model.sh base.en && mkdir -p ~/.shield/models && cp models/ggml-base.en.bin ~/.shield/models/
  ```

  If `cmake` is missing, install it with `brew install cmake` (or
  `pip install cmake`). The model download is a one-time public file. Then:

  ```bash
  uv run shield config set speech.backend whisper_cpp
  ```
  ```bash
  uv run shield config set speech.whisper_cpp_binary ~/Documents/whisper.cpp/build/bin/whisper-cli
  ```

  Restart the server (`shield remote install-server`). Safari's recordings are
  converted with macOS's own `afconvert`; Chrome on the Mac records WebM, which
  also needs `brew install ffmpeg`.

  (`faster-whisper`, the default engine, needs onnxruntime, which has no
  builds for Intel Macs on macOS 12; whisper.cpp does not need it.)

## 5. The app on your iPhone

Step by step in [iphone.md](iphone.md).

## 6. The briefing at 9:10

On the Mac, the briefing is generated and played at 9:10 by the LaunchAgent
from Phase 2 (`[digest] schedule = "10 9 * * *"`):

```bash
shield briefing install-schedule
```

### Hear it on the iPhone automatically (Shortcuts)

In the **Shortcuts** app → **Automation** → **New Automation** →
**Time of Day**: 9:20 AM (gives the Mac time to finish), Daily, **Run
Immediately**. Add these actions:

1. **Text**: `https://<mac>.<tailnet>.ts.net/api/digest`
2. **Get Contents of URL** (the Text): Method **GET**, Headers:
   `Authorization` = `Bearer <your API key>`
3. **Get Dictionary Value**: key `text` from *Contents of URL*
4. **Speak Text**: *Dictionary Value*, Voice **Serena** (under English (UK);
   download it in Settings → Accessibility → Spoken Content → Voices →
   English → Serena), Rate to taste

The iPhone speaks the briefing text with its own British voice. If no briefing
exists yet the request returns an error; run it again later or check
`shield briefing status` on the Mac.

### "Hey Siri, Ask SHIELD"

New Shortcut named **Ask SHIELD**:

1. **Dictate Text**
2. **Get Contents of URL**: `https://<mac>.<tailnet>.ts.net/api/ask`,
   Method **POST**, Headers `Authorization` = `Bearer <your API key>`,
   Request Body **JSON** with field `question` = *Dictated Text*
3. **Get Dictionary Value**: key `spoken` from *Contents of URL*
4. **Speak Text**: *Dictionary Value*, Voice **Serena**

Say "Hey Siri, Ask SHIELD", then your question. Answers take a while on the
Mac's CPU; if Shortcuts gives up waiting, ask shorter questions or use the app.

Privacy notes:

- Both shortcuts store your API key on the phone, as the app already does.
  If the phone is lost, rotate the key (see remote-access.md).
- **Dictate Text** may send your spoken question to Apple for recognition
  unless the iPhone does on-device dictation for your language. The answer is
  spoken by the iPhone itself. Use the app's microphone button to keep the
  recording between the phone and the Mac only.
