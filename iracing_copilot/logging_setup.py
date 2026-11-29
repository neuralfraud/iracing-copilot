"""Session logging: one human-readable session log (console + file, both
syslog-style: ISO timestamp, computer name, log level, message) plus a
separate newline-delimited JSON telemetry log (one JSON object per line,
no other formatting - telemetry samples are already JSON-serializable
dicts, see iracing_copilot.telemetry/features), configured once per run.

Telemetry is split into its own file rather than mixed into the session
log because it's high-frequency (poll_hz times a second) and a different
shape (structured samples, not log lines) - keeping it newline-delimited
JSON also makes it directly loadable with any JSONL reader for later
analysis.
"""

import json
import logging
import os
import socket
from datetime import datetime

SESSION_LOG_FORMAT = "%(asctime)s %(hostname)s %(levelname)s %(message)s"


class _HostnameFilter(logging.Filter):
    _hostname = socket.gethostname()

    def filter(self, record):
        record.hostname = self._hostname
        return True


class _IsoFormatter(logging.Formatter):
    def formatTime(self, record, datefmt=None):
        return datetime.fromtimestamp(record.created).astimezone().isoformat(timespec="milliseconds")


def setup_logging(log_dir, console_log_level="INFO", run_name=None):
    """Configure and return (session_logger, telemetry_logger, session_log_path,
    telemetry_log_path). Safe to call once per process - re-running it
    replaces any handlers a previous call attached to the same loggers.
    """
    os.makedirs(log_dir, exist_ok=True)
    run_name = run_name or datetime.now().strftime("%Y%m%d-%H%M%S")

    session_log_path = os.path.join(log_dir, f"{run_name}-session.log")
    telemetry_log_path = os.path.join(log_dir, f"{run_name}-telemetry.jsonl")

    formatter = _IsoFormatter(SESSION_LOG_FORMAT)
    hostname_filter = _HostnameFilter()

    session_logger = logging.getLogger("iracing_copilot")
    session_logger.setLevel(logging.DEBUG)
    session_logger.handlers.clear()
    session_logger.propagate = False

    console_handler = logging.StreamHandler()
    console_handler.setLevel(console_log_level)
    console_handler.setFormatter(formatter)
    console_handler.addFilter(hostname_filter)
    session_logger.addHandler(console_handler)

    file_handler = logging.FileHandler(session_log_path, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)  # the file always gets everything, regardless of console_log_level
    file_handler.setFormatter(formatter)
    file_handler.addFilter(hostname_filter)
    session_logger.addHandler(file_handler)

    telemetry_logger = logging.getLogger("iracing_copilot.telemetry")
    telemetry_logger.setLevel(logging.DEBUG)
    telemetry_logger.handlers.clear()
    telemetry_logger.propagate = False

    telemetry_handler = logging.FileHandler(telemetry_log_path, encoding="utf-8")
    telemetry_handler.setFormatter(logging.Formatter("%(message)s"))
    telemetry_logger.addHandler(telemetry_handler)

    return session_logger, telemetry_logger, session_log_path, telemetry_log_path


def log_telemetry_sample(telemetry_logger, sample):
    """Log one telemetry sample (a plain dict, e.g. from TelemetryLogger.poll())
    as a single newline-delimited JSON line."""
    telemetry_logger.info(json.dumps(sample, default=str, sort_keys=True))
