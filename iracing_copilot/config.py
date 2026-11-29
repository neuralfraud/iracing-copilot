"""Loads this project's runtime settings from an INI file, so things like
polling frequency or the push-to-talk hotkey can be changed without
touching code.

See config.ini in the project root for the file itself and its comments.
DEFAULTS below are the fallback for anything the file, its section, or a
particular key doesn't set - so a missing file, a missing section, or one
missing key all still work, rather than raising.
"""

import configparser
import os

_PROJECT_ROOT = os.path.join(os.path.dirname(__file__), "..")
DEFAULT_CONFIG_PATH = os.path.join(_PROJECT_ROOT, "config.ini")

DEFAULTS = {
    "iracing": {
        "poll_hz": "20",
        "max_laps_buffered": "5",
    },
    "push_to_talk": {
        # Any pynput.keyboard.Key name (e.g. f13, scroll_lock, caps_lock) -
        # see iracing_copilot.push_to_talk.resolve_hotkey().
        "hotkey": "f13",
    },
    "speech_to_text": {
        "model_size": "base",  # tiny/base/small/medium/large-v3
        "device": "cpu",
        "compute_type": "int8",
        "language": "en",  # blank lets Whisper auto-detect
    },
    "text_to_speech": {
        "rate": "",  # blank = engine default; SAPI5's native Rate is -10..10
        "voice_id": "",  # blank = engine default
    },
    "diagnosis": {
        "model": "claude-opus-5-5",
        "max_tokens": "16000",
        "effort": "high",  # low/medium/high/xhigh/max
    },
    "overlay": {
        "title": "iRacing Copilot",
        "width": "520",
        "height": "360",
    },
    "logging": {
        "log_dir": "logs",
        "console_log_level": "INFO",
    },
}


class Config:
    """Thin typed wrapper around configparser.ConfigParser, pre-seeded with
    DEFAULTS so a missing file/section/key always falls back cleanly."""

    def __init__(self, path=None):
        self.path = path or DEFAULT_CONFIG_PATH
        self._parser = configparser.ConfigParser()
        self._parser.read_dict(DEFAULTS)
        if os.path.exists(self.path):
            self._parser.read(self.path)

    # --- iracing ---
    @property
    def poll_hz(self):
        return self._parser.getint("iracing", "poll_hz")

    @property
    def max_laps_buffered(self):
        return self._parser.getint("iracing", "max_laps_buffered")

    # --- push_to_talk ---
    @property
    def hotkey_name(self):
        return self._parser.get("push_to_talk", "hotkey")

    # --- speech_to_text ---
    @property
    def stt_model_size(self):
        return self._parser.get("speech_to_text", "model_size")

    @property
    def stt_device(self):
        return self._parser.get("speech_to_text", "device")

    @property
    def stt_compute_type(self):
        return self._parser.get("speech_to_text", "compute_type")

    @property
    def stt_language(self):
        return self._parser.get("speech_to_text", "language") or None

    # --- text_to_speech ---
    @property
    def tts_rate(self):
        value = self._parser.get("text_to_speech", "rate")
        return int(value) if value else None

    @property
    def tts_voice_id(self):
        return self._parser.get("text_to_speech", "voice_id") or None

    # --- diagnosis ---
    @property
    def diagnosis_model(self):
        return self._parser.get("diagnosis", "model")

    @property
    def diagnosis_max_tokens(self):
        return self._parser.getint("diagnosis", "max_tokens")

    @property
    def diagnosis_effort(self):
        return self._parser.get("diagnosis", "effort")

    # --- overlay ---
    @property
    def overlay_title(self):
        return self._parser.get("overlay", "title")

    @property
    def overlay_width(self):
        return self._parser.getint("overlay", "width")

    @property
    def overlay_height(self):
        return self._parser.getint("overlay", "height")

    # --- logging ---
    @property
    def log_dir(self):
        """Resolved against the project root if not already absolute, so
        scripts land their logs in the same place regardless of the
        directory they happen to be run from."""
        value = self._parser.get("logging", "log_dir")
        return value if os.path.isabs(value) else os.path.join(_PROJECT_ROOT, value)

    @property
    def console_log_level(self):
        return self._parser.get("logging", "console_log_level")


def load_config(path=None):
    """path: explicit config file location, else IRACING_COPILOT_CONFIG env
    var, else config.ini in the project root (DEFAULT_CONFIG_PATH)."""
    return Config(path or os.environ.get("IRACING_COPILOT_CONFIG"))
