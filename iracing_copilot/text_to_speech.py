"""Local, offline text-to-speech for spoken delivery of diagnoses.

Uses pyttsx3 (SAPI5 on Windows, NSSpeechSynthesizer on macOS, espeak on
Linux) rather than a cloud TTS API - no API key, no per-call cost, and low
enough latency for in-car feedback, unlike the paid Whisper/Claude calls
elsewhere in this project.

pyttsx3 engines aren't thread-safe or reentrant - TextToSpeechWorker does
all speaking on one dedicated background thread, fed through a queue, so
callers never touch an engine directly or call speak() concurrently.

A fresh engine is built for every utterance rather than reusing one
long-lived engine for the whole process. Reusing a single engine across
multiple say()+runAndWait() cycles over time is a widely reported pyttsx3
limitation - it commonly speaks the first utterance fine, then silently
does nothing on every call after that (no exception raised), especially
with the SAPI5 driver on Windows. Building a new engine per utterance is
the documented, reliable workaround.

Engine init and every utterance still run inside their own try/except,
reported via the `on_error`/`on_ready` callbacks - not silently. The
original version of this class had neither: if pyttsx3.init() failed (no
SAPI5 voice registered, no audio device, etc.), the worker thread just
died with a traceback on stderr, and every later say() call queued text
that was never spoken and never would be, with nothing visible anywhere
in the app.
"""

import queue
import threading

import pyttsx3


class TextToSpeechWorker:
    def __init__(self, rate=None, voice_id=None, engine_factory=pyttsx3.init, on_error=None, on_ready=None):
        self._queue = queue.Queue()
        self._rate = rate
        self._voice_id = voice_id
        self._engine_factory = engine_factory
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
        try:
            self._build_engine()  # fail fast at startup if TTS can't be used at all
        except Exception as e:
            self._on_error(f"text-to-speech failed to start: {e}")
            return

        self._on_ready()

        while True:
            text = self._queue.get()
            if text is None:
                break
            try:
                engine = self._build_engine()  # see module docstring on why: fresh per utterance
                engine.say(text)
                engine.runAndWait()
            except Exception as e:
                self._on_error(f"text-to-speech failed to speak: {e}")

    def _build_engine(self):
        engine = self._engine_factory()
        if self._rate is not None:
            engine.setProperty("rate", self._rate)
        if self._voice_id is not None:
            engine.setProperty("voice", self._voice_id)
        return engine
