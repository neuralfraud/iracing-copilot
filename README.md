# iRacing Copilot

Foundational telemetry/setup-reading layer for a voice-driven race-engineer
assistant, built on [pyirsdk](https://github.com/kutu/pyirsdk) (vendored
under `lib/pyirsdk/` - see below).

## Requires

- Windows, with iRacing installed and running - the SDK connects to local
  shared memory that iRacing only exposes on Windows while the sim is
  running. (`--test` mode below lets you develop on non-Windows machines
  against a recorded snapshot instead.)
- Python 3.7+

## Install

    pip install -r requirements.txt

`pyirsdk` itself is vendored (see below), not pip-installed - it isn't in
`requirements.txt`; everything in that file is `irsdk.py`'s own runtime
dependency (`PyYAML`) plus this project's other dependencies.

## Authenticating Claude

`diagnosis.py` calls `anthropic.Anthropic()` with no arguments, which needs
`ANTHROPIC_API_KEY` set - a separate Anthropic Console/platform API key,
billed per token.

Earlier revisions of this README claimed a Claude.ai Pro/Max/Team
**subscription** login (`ant auth login` or Claude Code's own `/login`)
could be used instead, with no separate key. **That's wrong - confirmed in
practice, not just in docs.** A subscription's OAuth login isn't authorized
for direct Messages API access: it returns a 429 on the first real call.
API access is a separate account/entitlement from a chat subscription
regardless of which login mechanism mints the token. If you only have a
Pro/Max/Team plan, you still need to create a separate Anthropic Console
API account (console.anthropic.com) and fund it to use this project - a
chat subscription alone won't do it.

Speech-to-text is unrelated to this and local/offline by default (see
`iracing_copilot/speech_to_text.py` below) - no second API key needed.

## Configuration

Runtime settings live in `config.ini` in the project root, in plain INI
sections - polling frequency, the push-to-talk hotkey, speech-to-text
model size, the diagnosis model/max_tokens/effort, overlay size, and the
log directory/console log level. Edit it directly; no code changes needed.
See `iracing_copilot/config.py` for the full list of settings and their
built-in defaults - a missing file, section, or individual key always
falls back to those defaults rather than erroring, so `config.ini` only
needs to list what you actually want to change.

## Logging

Every script sets up two log files per run under `config.ini`'s
`[logging] log_dir` (default `logs/`, resolved against the project root
regardless of where you run a script from):

- **`<timestamp>-session.log`** - everything that would otherwise just go
  to the console, in a syslog-style format: ISO-8601 timestamp, computer
  name, log level, message. The console itself only shows
  `console_log_level` and above (default `INFO`); the file always gets
  everything, `DEBUG` included.
- **`<timestamp>-telemetry.jsonl`** - every telemetry sample, one
  newline-delimited JSON object per line (no timestamp/level prefix - the
  samples are already JSON-serializable dicts), for later analysis with
  any JSONL reader.

See `iracing_copilot/logging_setup.py`.

## What's here

- `lib/pyirsdk/` - a verbatim, vendored copy of upstream
  [pyirsdk](https://github.com/kutu/pyirsdk) (MIT licensed), pinned to a
  known commit instead of pulled from PyPI - see `lib/pyirsdk/VENDORED.md`
  for why and its provenance. All of this project's scripts add it to
  `sys.path` before `import irsdk`; nothing else needs to change if you
  later modify it (e.g. to extend the `IBT` class so it also parses
  `CarSetup` from recorded `.ibt` files, which upstream doesn't do).
- `iracing_copilot/config.py` - loads `config.ini` (see "Configuration"
  above) into a small typed `Config` object, pre-seeded with defaults so
  a missing file/section/key always falls back cleanly.
- `iracing_copilot/logging_setup.py` - configures the session log (console
  + file, syslog-style) and the telemetry JSONL log in one call - see
  "Logging" above.
- `iracing_copilot/session.py` - connection lifecycle: connects to iRacing,
  detects disconnects/restarts, throttles reconnect attempts.
- `iracing_copilot/telemetry.py` - polls live telemetry every tick and
  buckets it into a rolling per-lap buffer (`get_current_lap()`,
  `get_last_completed_lap()`, `recent_samples(seconds)`). Needed because
  iRacing's shared memory only exposes the latest tick, not history.
- `iracing_copilot/car_setup.py` - reads the car's current setup
  (`ir['CarSetup']`) with change detection, so callers only react when the
  driver actually applies a setup change in the garage.
- `iracing_copilot/channels.py` - the default telemetry channel list. Some
  cars expose extra car-specific channels not included here - inspect
  `ir.var_headers_names` at runtime to discover them.
- `iracing_copilot/features.py` - turns a lap's raw samples into compact,
  labeled evidence for the LLM diagnosis step: corner segmentation off
  lateral G, brake lock-up and trail-braking detection, a simplified
  under/oversteer "tell" from steering-vs-yaw-rate behavior, and tire
  carcass-temp spread/balance. These are heuristic proxies, not a vehicle
  dynamics model - see the module docstring for the exact rules.
- `iracing_copilot/diagnosis.py` - `DiagnosisSession` holds one evolving
  conversation with Claude across a whole iRacing session: each `ask()`
  (driver complaint + the lap's feature summary + the current car setup)
  is a new turn in the same conversation, not a fresh context-free call,
  so Claude can track what's already been tried and how the car's
  behavior is changing over the session. Returns a validated `Diagnosis`:
  symptom summary, cited evidence, setup-change recommendations
  (addressed by the exact key path in `CarSetup`, since the schema
  differs per car), driving-technique feedback (used when the telemetry
  points to driver error - late braking, corrective steering, erratic
  throttle - rather than, or alongside, a setup issue), a one-line
  `radio_message` (the terse, spoken-style summary actually sent to TTS -
  see below), and caveats - via the Anthropic Messages API's structured
  output (Pydantic), re-validated fresh on every turn. The system prompt
  is cached (`cache_control`) since every turn in a session resends it
  unchanged. `diagnose()` is a one-shot convenience wrapper (a
  single-turn session, used once and discarded) for simple callers. Model,
  `max_tokens` and `effort` are all configurable (`config.ini`'s
  `[diagnosis]` section). Needs `ANTHROPIC_API_KEY` - see "Authenticating
  Claude" above.
- `iracing_copilot/push_to_talk.py` - hold a hotkey (default F13, see the
  module docstring for why and how to remap a wheel/button-box button to
  it) to record audio, release to get it back as WAV bytes. Uses
  `sounddevice` + `pynput`, no admin rights needed on Windows.
  `resolve_hotkey(name)` turns a `config.ini` hotkey name (e.g. `f13`,
  `scroll_lock`) into the `pynput.keyboard.Key` this expects.
- `iracing_copilot/speech_to_text.py` - transcribes that WAV audio locally
  via `faster-whisper` by default: no API key, no per-call cost, no
  network dependency after the model's one-time download. `transcribe_whisper_api()`
  (OpenAI's hosted endpoint, raw HTTP) is kept as an opt-in alternative for
  lower-spec machines - requires `OPENAI_API_KEY` and incurs real cost
  per recording.
- `iracing_copilot/overlay.py` - an always-on-top window (plain `tkinter`,
  no extra dependency) logging every diagnosis, scrollable. Not iRacing's
  own in-sim chat - `ir.chat_command()` only reaches other drivers, not a
  private channel for this tool. Runs on the main thread; other components
  post to it through a thread-safe queue.
- `iracing_copilot/text_to_speech.py` - speaks each diagnosis aloud,
  local/offline and free, no network dependency (only the Claude
  diagnosis call needs the network). **On Windows** (the real deployment
  target), talks to SAPI5 directly via `pywin32`
  (`win32com.client.Dispatch("SAPI.SpVoice")` + a synchronous `.Speak()`
  call), not through `pyttsx3` - confirmed on real hardware that
  pyttsx3's SAPI5 driver speaks the first utterance fine, then silently
  does nothing on every call after that (no exception raised), even with
  a fresh pyttsx3 engine per utterance (tried first; insufficient on its
  own). `SpVoice.Speak()` is synchronous and needs no event-loop pumping
  or "done speaking" callback at all, which is what pyttsx3's driver gets
  stuck on - so one `SpVoice` COM object is built once and safely reused
  for every utterance. Off Windows (local dev only), falls back to
  `pyttsx3` with a fresh engine per utterance. Backend init and every
  utterance are wrapped so a failure (no audio device, no voice
  installed, etc.) reaches `on_error` instead of failing silently - the
  very first version of this had none of these fixes, so it spoke once
  per session at most with no visible error.
- `iracing_copilot/cli_format.py` - shared `Diagnosis` formatting:
  `format_diagnosis()` (the full written report, for the terminal/overlay,
  headed by the `radio_message` line so you can see exactly what was/would
  be spoken) and `speakable_diagnosis()` (just `radio_message` itself - one
  short, F1-radio-style sentence picking the single highest-priority item,
  not a recitation of every recommendation/tip).

## Try it

With iRacing running (in a car, on track or in the garage):

    python scripts/run_logger.py

To develop without iRacing running, dump a shared-memory snapshot once while
connected, then replay it:

    python lib/pyirsdk/irsdk.py --dump snapshot.bin
    python scripts/run_logger.py --test snapshot.bin

To exercise the full pipeline (telemetry -> features -> setup -> Claude
diagnosis) after each completed lap, with `ANTHROPIC_API_KEY` set (see
"Authenticating Claude" above) - one run is one `DiagnosisSession`, so later
complaints build on earlier ones across the laps:

    python scripts/diagnose_last_lap.py

For the full voice pipeline - push-to-talk capture -> local Whisper
transcription -> Claude diagnosis -> spoken + on-screen overlay delivery -
with `ANTHROPIC_API_KEY` set (speech-to-text needs no key, just the
one-time model download on first run):

    python scripts/ptt_copilot.py

(On macOS, granting your terminal/Python Microphone and Input Monitoring
permissions is required for mic capture and the global hotkey listener;
on the Windows deployment target neither needs elevated permissions. Also
on macOS: if your Python build lacks `tkinter`/Tk support, the overlay
window will fail to open - a python.org installer build has it built in,
which is also what a typical Windows Python install includes.)

## Known limitations

- The iRacing SDK can only *read* the car setup - there is no command to
  write values back into the garage. Recommendations from this project
  need to be applied by the driver manually in-game.
- `DiagnosisSession`/`diagnose()` call Claude on every turn, metered
  per-call against `ANTHROPIC_API_KEY` - there's no local/offline mode for
  this step, since the setup reasoning needs an actual LLM, and no
  subscription-based alternative (see "Authenticating Claude" above).
  Speech-to-text and text-to-speech are both local/offline and free by
  default.
