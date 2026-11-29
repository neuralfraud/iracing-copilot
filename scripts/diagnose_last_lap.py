#!/usr/bin/env python3
"""Demo: connect to iRacing, and after each completed lap take a typed
driver complaint (a stand-in for push-to-talk/STT - see scripts/ptt_copilot.py
for the real voice pipeline) and print Claude's structured setup diagnosis.

One run of this script is one DiagnosisSession (iracing_copilot/diagnosis.py):
every complaint is a turn in the same conversation, not a fresh context-free
call, so Claude can track what's already been tried across the laps.

Needs an ANTHROPIC_API_KEY - a Claude.ai Pro/Max/Team *subscription* login
is not sufficient on its own (confirmed in practice: it returns 429s on
Messages API calls), so this needs a separate Anthropic Console API key
regardless of what chat plan you already have.

Settings (polling frequency, the diagnosis model, log directory, etc.) come
from config.ini in the project root - see iracing_copilot/config.py for the
full list and defaults. Console output is also written to a syslog-style
session log file, and every telemetry sample is appended to a separate
newline-delimited JSON log - both under config.ini's [logging] log_dir.

Usage:
    python scripts/diagnose_last_lap.py
    python scripts/diagnose_last_lap.py --test snapshot.bin
"""

import argparse
import os
import sys
import time

_PROJECT_ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(_PROJECT_ROOT, "lib", "pyirsdk"))  # vendored irsdk.py - see lib/pyirsdk/VENDORED.md
sys.path.insert(0, _PROJECT_ROOT)

from iracing_copilot.car_setup import CarSetupReader
from iracing_copilot.cli_format import format_diagnosis
from iracing_copilot.config import load_config
from iracing_copilot.diagnosis import DiagnosisError, DiagnosisSession
from iracing_copilot.features import extract_lap_features
from iracing_copilot.logging_setup import log_telemetry_sample, setup_logging
from iracing_copilot.session import IRacingSession
from iracing_copilot.telemetry import TelemetryLogger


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

    diagnosis_session = DiagnosisSession(
        model=config.diagnosis_model,
        max_tokens=config.diagnosis_max_tokens,
        effort=config.diagnosis_effort,
    )

    logger.info("waiting for iRacing... (Ctrl+C to quit)")
    last_completed_seen = None

    try:
        while True:
            session.poll_connection()

            if session.is_connected:
                sample = telemetry.poll()
                if sample is not None:
                    log_telemetry_sample(telemetry_logger, sample)

                completed_lap = telemetry.get_last_completed_lap()

                if completed_lap and completed_lap[-1].get("Lap") != last_completed_seen:
                    last_completed_seen = completed_lap[-1].get("Lap")
                    _run_diagnosis(completed_lap, car_setup.read(), diagnosis_session, logger)

            time.sleep(1 / config.poll_hz)
    except KeyboardInterrupt:
        pass
    finally:
        session.shutdown()


def _run_diagnosis(lap_samples, setup, diagnosis_session, logger):
    if not setup:
        logger.info("no car setup available yet - get in the car/garage")
        return

    print(f"\nlap {lap_samples[-1].get('Lap')} complete. How did that feel? (blank to skip)")
    complaint = input("> ").strip()
    if not complaint:
        return

    logger.info(f'heard: "{complaint}"')
    features = extract_lap_features(lap_samples).to_dict()

    try:
        result = diagnosis_session.ask(complaint, features, setup)
    except DiagnosisError as e:
        logger.error(f"diagnosis failed: {e}")
        return

    logger.info(format_diagnosis(result))


if __name__ == "__main__":
    main()
