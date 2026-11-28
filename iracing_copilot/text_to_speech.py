"""Local, offline text-to-speech for spoken delivery of diagnoses.

No API key, no per-call cost, low enough latency for in-car feedback,
unlike the paid Whisper/Claude calls elsewhere in this project.

Two backends, picked by `sys.platform` (iRacing - and so this project's
real deployment - is Windows-only; non-Windows is only for developing the
rest of the pipeline on another machine):

- **Windows**: talks to SAPI5 directly via pywin32
  (`win32com.client.Dispatch("SAPI.SpVoice")` + a synchronous `.Speak()`
  call per utterance), not through pyttsx3. Confirmed on real hardware:
  pyttsx3's SAPI5 driver speaks the first utterance fine, then silently
  does nothing on every call after that, with no exception raised - even
  after rebuilding the pyttsx3 *engine* object fresh for every utterance
  (a previous fix here, insufficient on its own). That points to the bug
  living in pyttsx3's COM event-sink/notification plumbing (it watches
  for an async "done speaking" callback), not in engine reuse as such.
  `SpVoice.Speak()` with default flags is synchronous - it blocks until
  the utterance finishes and needs no event-loop pumping or callback
  wiring at all, sidestepping that layer entirely. One `SpVoice` COM
  object is built once and reused for every utterance on this backend;
  that's the normal, well-established way to drive SAPI5 directly and
  isn't expected to hit the same issue, since there's no notification
  sink involved to get into a bad state.
- **Everything else** (so local development/testing stays possible off
  Windows): falls back to pyttsx3, rebuilding its engine for every
  utterance (the previous, Windows-insufficient mitigation) - not
  verified against the same failure on macOS/Linux's own drivers
  (NSSpeechSynthesizer / espeak), just the best available guess without
  going driver-specific per platform there too.

COM objects are apartment-threaded: CoInitialize()/CoUninitialize() and
every call on the SpVoice object must happen on the *same* OS thread, so
the Windows backend's open()/speak()/close() all run on the worker's one
dedicated background thread - never the thread that calls say().
"""

import queue
import sys
import threading


def _default_backend_factory(rate, voice_id):
    if sys.platform == "win32":
        return _Sapi5Backend(rate, voice_id)
    return _Pyttsx3Backend(rate, voice_id)


class TextToSpeechWorker:
    def __init__(self, rate=None, voice_id=None, backend_factory=_default_backend_factory, on_error=None, on_ready=None):
        self._queue = queue.Queue()
        self._rate = rate
        self._voice_id = voice_id
        self._backend_factory = backend_factory
        self._on_error = on_error or (lambda message: None)
        self._on_ready = on_ready or (lambda: None)
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._thread.start()

    def say(self, text):
        """Thread-safe: call from any thread to enqueue text to be spoken."""
        self._queue.put(text)

    def stop(self):
        self._queue.put(None)

    def _run(self):
        backend = self._backend_factory(self._rate, self._voice_id)
        try:
            backend.open()
        except Exception as e:
            self._on_error(f"text-to-speech failed to start: {e}")
            return

        self._on_ready()

        try:
            while True:
                text = self._queue.get()
                if text is None:
                    break
                try:
                    backend.speak(text)
                except Exception as e:
                    self._on_error(f"text-to-speech failed to speak: {e}")
        finally:
            backend.close()


class _Sapi5Backend:
    """Windows-only: speaks via SAPI5 directly through pywin32 - see the
    module docstring for why. `dispatch`/`com` are injection points for
    tests (pywin32 isn't installable off Windows, so tests fake these
    rather than needing the real thing); production code leaves them
    unset and imports pywin32 lazily in open(), so this module can still
    be imported on a non-Windows dev machine.
    """

    # SAPI5 SpeechVoiceSpeakFlags.SVSFDefault - synchronous speech, the
    # default and the only flag used here: it blocks until the utterance
    # finishes, so no event-loop pumping or "done speaking" callback is
    # ever needed (see module docstring).
    SVSF_DEFAULT = 0

    def __init__(self, rate=None, voice_id=None, dispatch=None, com=None):
        self._rate = rate
        self._voice_id = voice_id
        self._dispatch = dispatch
        self._com = com
        self._voice = None

    def open(self):
        if self._dispatch is None or self._com is None:
            import pythoncom
            import win32com.client

            self._dispatch = self._dispatch or win32com.client.Dispatch
            self._com = self._com or pythoncom

        self._com.CoInitialize()
        self._voice = self._dispatch("SAPI.SpVoice")

        if self._rate is not None:
            # SAPI5's native Rate is -10..10, not pyttsx3's words-per-minute
            # style value - pass a SAPI5-scaled rate here if you set one.
            self._voice.Rate = self._rate
        if self._voice_id is not None:
            # Expects an index into GetVoices() (SpObjectTokenCollection).
            self._voice.Voice = self._voice.GetVoices().Item(self._voice_id)

    def speak(self, text):
        self._voice.Speak(text, self.SVSF_DEFAULT)

    def close(self):
        self._voice = None
        if self._com is not None:
            self._com.CoUninitialize()


class _Pyttsx3Backend:
    """Fallback for non-Windows development machines - see module docstring.
    Rebuilds the pyttsx3 engine for every utterance, since reusing one across
    calls is the documented (Windows) failure mode; not confirmed necessary
    or sufficient for macOS/Linux's own drivers, just the best available
    mitigation without a driver-specific fix for every platform.
    """

    def __init__(self, rate=None, voice_id=None, engine_factory=None):
        self._rate = rate
        self._voice_id = voice_id
        self._engine_factory = engine_factory

    def open(self):
        self._build_engine()  # fail fast at startup if TTS can't be used at all

    def speak(self, text):
        engine = self._build_engine()
        engine.say(text)
        engine.runAndWait()

    def close(self):
        pass

    def _build_engine(self):
        if self._engine_factory is None:
            import pyttsx3

            self._engine_factory = pyttsx3.init

        engine = self._engine_factory()
        if self._rate is not None:
            engine.setProperty("rate", self._rate)
        if self._voice_id is not None:
            engine.setProperty("voice", self._voice_id)
        return engine
