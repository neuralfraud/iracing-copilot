#!/usr/bin/env python3
"""End-to-end demo: hold the push-to-talk hotkey, speak your complaint about
the car, and get Claude's structured setup diagnosis back - spoken aloud
immediately (text-to-speech) and logged in an always-on-top overlay window
you can scroll back through, grounded in the last completed lap's telemetry
features and the car's current setup.

One run of this script is one DiagnosisSession (iracing_copilot/diagnosis.py):
every complaint in the session is a new turn in the same conversation with
Claude, not a fresh context-free call, so it can track what's already been
tried and how the car's behavior is evolving across the session.

Speech-to-text is local/offline (faster-whisper) and free, same as
text-to-speech - no OpenAI key needed (see iracing_copilot/speech_to_text.py;
the very first run ever on a machine downloads the model, needing network
access that one time only). Claude needs an ANTHROPIC_API_KEY - a Claude.ai
Pro/Max/Team *subscription* login is not sufficient on its own (confirmed in
practice: it returns 429s on Messages API calls), so this needs a separate
Anthropic Console API key regardless of what chat plan you already have.

tkinter (the overlay) owns the main thread and its mainloop; telemetry
polling and recording processing run on background threads and only ever
reach the overlay through its thread-safe `post()` queue.

Settings (polling frequency, the push-to-talk hotkey, speech-to-text model
size, the diagnosis model, log directory, etc.) come from config.ini in the
project root - see iracing_copilot/config.py for the full list and
defaults. Every status/overlay message is also written to a syslog-style
session log file, and every telemetry sample is appended to a separate
newline-delimited JSON log - both under config.ini's [logging] log_dir.

Usage:
    python scripts/ptt_copilot.py
    python scripts/ptt_copilot.py --test snapshot.bin
"""

import argparse
import os
import queue
import sys
import threading
import time

_PROJECT_ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(_PROJECT_ROOT, "lib", "pyirsdk"))  # vendored irsdk.py - see lib/pyirsdk/VENDORED.md
sys.path.insert(0, _PROJECT_ROOT)

from iracing_copilot.car_setup import CarSetupReader
from iracing_copilot.cli_format import format_diagnosis, speakable_diagnosis
from iracing_copilot.config import load_config
from iracing_copilot.diagnosis import DiagnosisError, DiagnosisSession
from iracing_copilot.features import extract_lap_features
from iracing_copilot.logging_setup import log_telemetry_sample, setup_logging
from iracing_copilot.overlay import Overlay
from iracing_copilot.push_to_talk import PushToTalkRecorder, resolve_hotkey
from iracing_copilot.session import IRacingSession
from iracing_copilot.speech_to_text import TranscriptionError, preload_model, transcribe_local_whisper
from iracing_copilot.telemetry import TelemetryLogger
from iracing_copilot.text_to_speech import TextToSpeechWorker


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--test", help="replay a dumped irsdk shared-memory file instead of connecting live")
    args = parser.parse_args()

    config = load_config()
    logger, telemetry_logger, session_log_path, telemetry_log_path = setup_logging(
        config.log_dir, config.console_log_level
    )
    logger.info(f"session log: {session_log_path}")
    logger.info(f"telemetry log: {telemetry_log_path}")

    session = IRacingSession(test_file=args.test)
    telemetry = TelemetryLogger(session.ir, max_laps=config.max_laps_buffered)
    car_setup = CarSetupReader(session.ir)

    overlay = Overlay(title=config.overlay_title, width=config.overlay_width, height=config.overlay_height)
    tts = TextToSpeechWorker(
        rate=config.tts_rate,
        voice_id=config.tts_voice_id,
        on_error=lambda message: _announce(overlay, logger, f"[tts] {message}", level="error"),
        on_ready=lambda: _announce(overlay, logger, "text-to-speech ready"),
    )
    tts.start()

    # One DiagnosisSession for this whole process run - every complaint this
    # session hears is a turn in the same conversation with Claude.
    diagnosis_session = DiagnosisSession(
        model=config.diagnosis_model,
        max_tokens=config.diagnosis_max_tokens,
        effort=config.diagnosis_effort,
    )

    shutdown = threading.Event()
    threading.Thread(
        target=_poll_telemetry_loop,
        args=(session, telemetry, telemetry_logger, config.poll_hz, shutdown),
        daemon=True,
    ).start()

    # Push-to-talk releases fire on pynput's listener thread; hand recordings
    # off to a worker thread so transcription/diagnosis calls never block the
    # hotkey listener, the telemetry poll loop, or the overlay.
    work_queue = queue.Queue()
    recorder = PushToTalkRecorder(on_recording=work_queue.put, hotkey=resolve_hotkey(config.hotkey_name))

    threading.Thread(
        target=_process_recordings,
        args=(work_queue, telemetry, car_setup, overlay, logger, tts, recorder.hotkey, diagnosis_session, config),
        daemon=True,
    ).start()

    recorder.start()

    try:
        overlay.run()  # blocks on the Tk mainloop until the window is closed
    finally:
        shutdown.set()
        recorder.stop()
        tts.stop()
        session.shutdown()


def _announce(overlay, logger, message, level="info"):
    """Show a status message in the overlay and write it to the session log."""
    overlay.post(message)
    getattr(logger, level)(message)


def _poll_telemetry_loop(session, telemetry, telemetry_logger, poll_hz, shutdown):
    while not shutdown.is_set():
        session.poll_connection()
        if session.is_connected:
            sample = telemetry.poll()
            if sample is not None:
                log_telemetry_sample(telemetry_logger, sample)
        time.sleep(1 / poll_hz)


def _process_recordings(work_queue, telemetry, car_setup, overlay, logger, tts, hotkey, diagnosis_session, config):
    _announce(overlay, logger, "loading local speech-to-text model (first run may need to download it)...")
    preload_model(
        model_size=config.stt_model_size,
        device=config.stt_device,
        compute_type=config.stt_compute_type,
    )
    _announce(overlay, logger, f"ready - hold {hotkey} and speak to get setup feedback")

    while True:
        wav_bytes = work_queue.get()

        try:
            complaint = transcribe_local_whisper(wav_bytes, language=config.stt_language)
        except TranscriptionError as e:
            _announce(overlay, logger, f"couldn't transcribe: {e}", level="error")
            continue

        _announce(overlay, logger, f'heard: "{complaint}"')

        setup = car_setup.read()
        if not setup:
            _announce(overlay, logger, "no car setup available yet - get in the car/garage")
            continue

        lap_samples = telemetry.get_last_completed_lap() or telemetry.get_current_lap()
        if not lap_samples:
            _announce(overlay, logger, "no telemetry recorded yet - get on track first")
            continue

        features = extract_lap_features(lap_samples).to_dict()

        try:
            result = diagnosis_session.ask(complaint, features, setup)
        except DiagnosisError as e:
            _announce(overlay, logger, f"diagnosis failed: {e}", level="error")
            continue

        _announce(overlay, logger, format_diagnosis(result))
        tts.say(speakable_diagnosis(result))


if __name__ == "__main__":
    main()
