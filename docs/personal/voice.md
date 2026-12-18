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
**"stop"**, **"goodbye"** or **"that's all"** (or tap **End**) to finish.
Audio is recorded only while SHIELD is listening, never while it speaks, and
is transcribed on your Mac. Talk mode needs Speech-to-Text on and set up
(below) and works in Safari on iPhone and Mac.

**Hands-free** (Settings > Hands-free, on by default):

- Opening the app shows **Tap anywhere to talk**. One tap, then just talk:
  iPhone needs that one tap before a page may play the replies.
- It stays on while the app is open. Say **"Sam…"** whenever you want it;
  for 30 seconds after each reply, follow-ups ("and on Saturday?") don't
  need the name. Other talk in the room is ignored.
- After 5 minutes with nothing said to Sam it rests ("Sam is resting, tap
  to talk"). Every sentence it hears is transcribed on the Mac, so resting
  keeps a TV or a busy room from heating the Mac all day.
- The screen stays on while it listens. Switching apps or locking the phone
  ends it (iPhone takes the microphone away); coming back shows the tap
  screen again. For the phone in your pocket, use the Siri loop in
  [Lists](lists.md#hands-free-with-siri-or-the-action-button).

## 4. Asking by voice

Two ways:

- **iPhone keyboard dictation** (no setup): tap the microphone on the keyboard
  while typing in the chat box.
- **The app's microphone button and talk mode**: the phone records, your Mac
  transcribes with whisper.cpp. Nothing leaves your devices. Setup on the
  Mac (once):

  1. Build whisper.cpp (a few minutes; Homebrew no longer ships ready-made
     packages for Intel Macs, so this builds it directly):
     ```bash
     xcode-select --install
     ```
     ```bash
     uv tool install cmake
     ```
     ```bash
     git clone --depth 1 https://github.com/ggml-org/whisper.cpp ~/Documents/whisper.cpp
     ```
     ```bash
     cd ~/Documents/whisper.cpp && cmake -B build -DCMAKE_BUILD_TYPE=Release -DGGML_METAL=OFF && cmake --build build -j 8 --config Release
     ```
     (On Apple Silicon you can drop `-DGGML_METAL=OFF`, or use
     `brew install whisper-cpp` instead.)
  2. Download the English speech model (about 140 MB; a one-time public file):
     ```bash
     mkdir -p ~/.shield/models && curl -L -o ~/.shield/models/ggml-base.en.bin https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.en.bin
     ```
  3. Point SHIELD at it:
     ```bash
     uv run shield config set speech.backend whisper_cpp
     ```
     ```bash
     uv run shield config set speech.whisper_cpp_binary "$HOME/Documents/whisper.cpp/build/bin/whisper-cli"
     ```
  4. Restart the server so it picks this up:
     ```bash
     uv run shield remote install-server
     ```
  5. Check: in the app, **Settings → Speech → Backend status** should be
     green.

  For better accuracy (slower), use `ggml-small.en.bin` (about 470 MB) the
  same way and set `speech.whisper_cpp_model` to its path. Safari's
  recordings are converted with macOS's own `afconvert`; Chrome on the Mac
  records WebM, which also needs `brew install ffmpeg`.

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

## If the voice is slow to start

Replies start speaking after the first short phrase is ready. How long that
takes depends on the voice edition: Premium voices sound best but take the
longest on an Intel Mac. Time them:

```bash
shield voice speed
```

It times each installed edition of your voice (Premium, Enhanced, standard)
and suggests a faster one if it would make a real difference. The server log
also records how long each piece took ("Synthesized … in … ms").
