"""Non-secret config plus masked key storage.

Layout under the app data dir (``$KIROCREW_HOME/apps/voice-mode/data``):

    config.json          non-secret settings
    usage.json           per-day minute counter
    secrets/keys.json    API keys, mode 0600 (``credentialMasks: ["secrets/"]``)

Keys are write-only through the API: ``public_view`` returns ``{set, last4}``.
Nothing here logs a key, and ``get_key`` is called only by the provider
connector inside the backend process.
"""

from __future__ import annotations

import json
import os
import re
import stat
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from .voices import VOICES, canonical_voice

APP_NAME = "voice-mode"
PROVIDERS = ("gemini", "grok", "openai")
# Keys stored in keys.json: the voice providers plus Anthropic, used only for OpenAI "Improve my prompts" (prompt_cleanup.py).
KEY_NAMES = PROVIDERS + ("anthropic",)
_KEY_RE = re.compile(r"^[A-Za-z0-9_\-\.]{16,400}$")
_LANG_RE = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8}){0,2}$")

DEFAULTS: dict[str, Any] = {
    "provider": "gemini",
    "geminiTier": "free",  # owner-declared; a key does not reveal its tier [unverified]
    "language": "en-US",
    # Languages the owner speaks, as hints for the INPUT transcription (Gemini `inputAudioTranscription.languageCodes`).
    # The default language is always first; this list adds the others. Empty list = automatic detection.
    "transcriptionLanguages": ["pl-PL"],
    "followSpokenLanguage": True,
    "soundCues": True,  # short WebAudio tones in the page when a conversation starts and ends
    "greeting": True,  # one spoken welcome sentence on a fresh start
    "improvePrompts": True,  # a stateless text-model rewrite of the owner's transcript before relay (prompt_cleanup.py)
    "confirmBeforeSending": False,  # relay mode: send the owner's own words without a click (True = card + 1.5 s delay)
    "allowOtherSessions": False,  # Talk chip (focus mode) steers ONLY its own session unless this is on
    "audioOutput": "headset",  # headset | speakers
    "voice": "",  # legacy free-text voice (before 0.1.1); migrated into voiceName, kept for older configs
    "voiceName": {"gemini": "", "grok": "", "openai": ""},  # per provider; "" = provider default; validated against voices.py
    "outputDeviceId": "",  # page playback device (MediaDeviceInfo.deviceId); "" = system default
    "idleMinutes": 3,
    "dailyCapMinutes": 60,
}
_ENUMS = {
    "provider": set(PROVIDERS) | {"test"},
    "geminiTier": {"free", "paid"},
    "audioOutput": {"headset", "speakers"},
}
_INT_RANGES = {"idleMinutes": (1, 30), "dailyCapMinutes": (1, 600)}


class SettingsError(ValueError):
    pass


def migrate_voice(old: str) -> dict[str, str]:
    """Old single free-text voice -> per-provider names: kept only for a provider whose list has it."""
    return {p: (canonical_voice(p, old) or "") for p in VOICES}


def data_dir() -> Path:
    override = os.environ.get("VOICE_MODE_DATA_DIR")
    if override:
        return Path(override)
    home = os.environ.get("KIROCREW_HOME") or str(Path.home() / ".kiro" / "crew")
    return Path(home) / "apps" / APP_NAME / "data"


class Settings:
    def __init__(self, root: Path | None = None) -> None:
        self.root = Path(root) if root else data_dir()
        self._lock = threading.Lock()

    # -- paths ---------------------------------------------------------------
    @property
    def _config_path(self) -> Path:
        return self.root / "config.json"

    @property
    def _secrets_dir(self) -> Path:
        return self.root / "secrets"

    @property
    def _keys_path(self) -> Path:
        return self._secrets_dir / "keys.json"

    @property
    def _usage_path(self) -> Path:
        return self.root / "usage.json"

    # -- config --------------------------------------------------------------
    def get_config(self) -> dict[str, Any]:
        cfg = dict(DEFAULTS)
        try:
            raw = json.loads(self._config_path.read_text("utf-8"))
        except (OSError, ValueError):
            raw = {}
        if isinstance(raw, dict):
            for k in DEFAULTS:
                if k in raw:
                    try:
                        cfg[k] = self._validate(k, raw[k])
                    except SettingsError:
                        pass
            if "voiceName" not in raw and cfg["voice"]:
                cfg["voiceName"] = migrate_voice(cfg["voice"])
        return cfg

    def _validate(self, key: str, value: Any) -> Any:
        if key not in DEFAULTS:
            raise SettingsError(f"unknown setting {key!r}")
        if key in _ENUMS:
            if not isinstance(value, str) or value not in _ENUMS[key]:
                raise SettingsError(f"{key} must be one of {sorted(_ENUMS[key])}")
            return value
        if key in _INT_RANGES:
            lo, hi = _INT_RANGES[key]
            if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
                raise SettingsError(f"{key} must be an integer in [{lo}, {hi}]")
            return value
        if key in ("followSpokenLanguage", "allowOtherSessions", "confirmBeforeSending", "soundCues", "greeting", "improvePrompts"):
            if not isinstance(value, bool):
                raise SettingsError(f"{key} must be a boolean")
            return value
        if key == "transcriptionLanguages":
            if (not isinstance(value, list) or len(value) > 4
                    or not all(isinstance(v, str) and _LANG_RE.match(v) for v in value)):
                raise SettingsError("transcriptionLanguages must be a list of up to 4 BCP-47 tags")
            return list(dict.fromkeys(value))
        if key == "language":
            if not isinstance(value, str) or not _LANG_RE.match(value):
                raise SettingsError("language must be a BCP-47 tag such as en-US")
            return value
        if key == "voiceName":
            if not isinstance(value, dict) or not set(value) <= set(PROVIDERS):
                raise SettingsError("voiceName must be an object keyed by provider")
            out = {}
            for prov, name in value.items():
                canon = canonical_voice(prov, name) if isinstance(name, str) else None
                if canon is None:
                    raise SettingsError(f"voiceName.{prov} must be one of the documented voices or ''")
                out[prov] = canon
            return {**{p: "" for p in PROVIDERS}, **out}
        if key == "outputDeviceId":
            if not isinstance(value, str) or len(value) > 256 or not re.fullmatch(r"[A-Za-z0-9+/=_.\-]*", value):
                raise SettingsError("outputDeviceId must be a device id string")
            return value
        if key == "voice":
            if not isinstance(value, str) or len(value) > 64 or not re.fullmatch(r"[A-Za-z0-9_\-]*", value):
                raise SettingsError("voice must be a short name")
            return value
        raise SettingsError(f"unknown setting {key!r}")  # pragma: no cover

    def update_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(patch, dict):
            raise SettingsError("body must be an object")
        cleaned = {k: self._validate(k, v) for k, v in patch.items()}
        with self._lock:
            cfg = self.get_config()
            cfg.update(cleaned)
            self.root.mkdir(parents=True, exist_ok=True)
            self._atomic_write(self._config_path, json.dumps(cfg, indent=2), 0o600)
        return cfg

    # -- keys ----------------------------------------------------------------
    def _read_keys(self) -> dict[str, str]:
        try:
            raw = json.loads(self._keys_path.read_text("utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(raw, dict):
            return {}
        return {k: v for k, v in raw.items() if k in KEY_NAMES and isinstance(v, str) and v}

    def set_key(self, provider: str, key: Any) -> None:
        if provider not in KEY_NAMES:
            raise SettingsError("unknown provider")
        if not isinstance(key, str):
            raise SettingsError("key must be a string")
        key = key.strip()
        if not _KEY_RE.match(key):
            # The message never echoes the value.
            raise SettingsError("key has an unexpected shape (16-400 chars of A-Z a-z 0-9 _ - .)")
        with self._lock:
            keys = self._read_keys()
            keys[provider] = key
            self._write_keys(keys)

    def delete_key(self, provider: str) -> None:
        if provider not in KEY_NAMES:
            raise SettingsError("unknown provider")
        with self._lock:
            keys = self._read_keys()
            keys.pop(provider, None)
            self._write_keys(keys)

    def get_key(self, provider: str) -> str | None:
        """Backend-internal. Never route this value to a response or a log."""
        return self._read_keys().get(provider)

    def public_view(self) -> dict[str, Any]:
        keys = self._read_keys()
        return {
            p: {"set": p in keys, "last4": keys[p][-4:] if p in keys else ""}
            for p in KEY_NAMES
        }

    def _write_keys(self, keys: dict[str, str]) -> None:
        self._secrets_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self._secrets_dir, 0o700)
        # The temp file is created inside the masked directory, so a crash never
        # leaves a key outside the mask.
        self._atomic_write(self._keys_path, json.dumps(keys), 0o600)

    @staticmethod
    def _atomic_write(path: Path, text: str, mode: int) -> None:
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-")
        try:
            os.fchmod(fd, mode)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def keys_file_mode(self) -> int | None:
        try:
            return stat.S_IMODE(os.stat(self._keys_path).st_mode)
        except OSError:
            return None

    # -- usage ---------------------------------------------------------------
    @staticmethod
    def _today() -> str:
        return time.strftime("%Y-%m-%d")

    def _read_usage(self) -> dict[str, Any]:
        from . import usage as _usage

        try:
            raw = json.loads(self._usage_path.read_text("utf-8"))
        except (OSError, ValueError):
            raw = {}
        return _usage.migrate(raw)

    def _write_usage(self, data: dict[str, Any]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self._atomic_write(self._usage_path, json.dumps(data, separators=(",", ":")), 0o600)

    def update_usage(self, fn: Any) -> None:
        """Read, change and write usage.json under the settings lock (fn receives (data, today))."""
        with self._lock:
            data = self._read_usage()
            fn(data, self._today())
            self._write_usage(data)

    def usage_data(self) -> dict[str, Any]:
        return self._read_usage()

    def minutes_today(self) -> float:
        """All providers' minutes today (the daily cap), version-1 files included."""
        from . import usage as _usage

        return _usage.minutes_on(self._read_usage(), self._today())

    def add_usage(self, seconds: float, key: str = "legacy") -> float:
        from . import usage as _usage

        self.update_usage(lambda d, day: _usage.add_minutes(d, day, key, max(0.0, seconds) / 60.0))
        return self.minutes_today()
