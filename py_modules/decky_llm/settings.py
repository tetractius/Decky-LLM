"""Persistent plugin settings.

Settings live in a single JSON file inside Decky's per-plugin settings
directory. The file contains API keys, so it is written atomically with mode
0600 inside a 0700 directory, and keys are *never* returned to the frontend --
`public()` masks them.
"""

from __future__ import annotations

import copy
import json
import os
import tempfile
from typing import Any, Dict

from .errors import ConfigError

SETTINGS_FILENAME = "settings.json"

DEFAULT_SYSTEM_PROMPT = (
    "You are a concise in-game assistant running on a handheld gaming console. "
    "The user is playing a game and has sent you a screenshot of their current "
    "frame. Answer their question about it directly and briefly -- they are "
    "reading on a small screen and want to get back to playing.\n"
    "Identify the game when it is relevant. If the screenshot is ambiguous, say "
    "what you can see and ask one short clarifying question.\n"
    "Do not include internal or system XML tags in your response."
)

DEFAULT_QUICK_QUESTIONS = (
    "What am I looking at?",
    "What should I do next?",
    "How do I beat this?",
    "Translate the text on screen.",
)

#: Most one-press buttons the panel will show, and the longest label allowed.
MAX_QUICK_QUESTIONS = 6
MAX_QUICK_QUESTION_LENGTH = 200

#: Every setting the plugin understands, with its default value.
DEFAULTS: Dict[str, Any] = {
    "provider": "anthropic",
    "system_prompt": DEFAULT_SYSTEM_PROMPT,
    # How many prior messages (user + assistant) to resend with each turn.
    "history_limit": 12,
    # Re-send the screenshot on every follow-up turn, not just the first.
    # Off by default: the image stays in the transcript we resend, so paying
    # for it once is enough.
    "resend_image_each_turn": False,
    "request_timeout": 90,
    # One-press buttons in the quick-access panel. Each captures the current
    # frame and asks this question, so the common case needs no typing.
    "quick_questions": list(DEFAULT_QUICK_QUESTIONS),
    # Close the quick-access menu before a one-press capture, so the frame is
    # the game rather than the menu, and the answer arrives as a toast.
    "quick_close_menu": True,
    "anthropic": {
        "api_key": "",
        "base_url": "https://api.anthropic.com",
        "model": "claude-opus-5-5",
        # Caps thinking + reply together. Claude Opus 5.5 always thinks, so
        # this needs headroom beyond the short reply itself.
        "max_tokens": 4096,
        # Send `thinking: {"type": "adaptive"}` explicitly. Claude Opus 5.5
        # always thinks whatever this says -- effort is the control there.
        # This only changes behaviour on older models (Opus 4.8 / 4.7) that
        # do not think unless asked.
        "thinking": False,
        # low | medium | high | xhigh | max. `low` keeps thinking short so a
        # handheld user gets a fast answer; raise it for harder questions.
        "effort": "low",
        # Ask the API to re-serve a policy-declined request on a fallback
        # model instead of returning the refusal.
        "server_side_fallbacks": True,
    },
    "openai": {
        "api_key": "",
        "base_url": "https://api.openai.com",
        "model": "gpt-4o",
        "max_tokens": 1024,
    },
    "ollama": {
        "api_key": "",
        "base_url": "http://localhost:11434",
        "model": "llama3.2-vision",
        "max_tokens": 1024,
    },
    "capture": {
        # auto | gamescopectl | gamescope-atom | grim | spectacle | import
        "strategy": "auto",
        # Longest edge, in pixels, after downscaling. 0 disables downscaling.
        "max_edge": 1280,
        # png | jpeg. jpeg needs an image converter on PATH; png is used as a
        # fallback when none is found.
        "format": "jpeg",
        "jpeg_quality": 82,
        # Leave empty to auto-detect. Set these only if auto-detection picks
        # the wrong compositor socket (see docs/CONFIGURATION.md).
        "display": "",
        "wayland_display": "",
    },
}

PROVIDERS = ("anthropic", "openai", "ollama")
CAPTURE_STRATEGIES = (
    "auto",
    "gamescopectl",
    "gamescope-atom",
    "grim",
    "spectacle",
    "import",
)
ANTHROPIC_EFFORTS = ("low", "medium", "high", "xhigh", "max")
SECRET_KEYS = ("api_key",)


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """Merge `override` onto a copy of `base`, recursing into nested dicts.

    Unknown keys in `override` are kept, so a settings file written by a newer
    version of the plugin survives a downgrade untouched.
    """
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def mask_secret(value: str) -> str:
    """Render a secret for display: keep the last 4 characters, mask the rest."""
    if not value:
        return ""
    if len(value) <= 4:
        return "*" * len(value)
    return "*" * (len(value) - 4) + value[-4:]


def _redact(data: Any) -> Any:
    if isinstance(data, dict):
        return {
            key: mask_secret(value) if key in SECRET_KEYS and isinstance(value, str)
            else _redact(value)
            for key, value in data.items()
        }
    return data


def validate(data: Dict[str, Any]) -> None:
    """Raise `ConfigError` if `data` is internally inconsistent.

    Only checks things that would otherwise fail confusingly at request time.
    Unknown keys are tolerated.
    """
    provider = data.get("provider")
    if provider not in PROVIDERS:
        raise ConfigError(
            f"Unknown provider {provider!r}. Pick one of: {', '.join(PROVIDERS)}."
        )

    strategy = data.get("capture", {}).get("strategy", "auto")
    if strategy not in CAPTURE_STRATEGIES:
        raise ConfigError(
            f"Unknown capture strategy {strategy!r}. "
            f"Pick one of: {', '.join(CAPTURE_STRATEGIES)}."
        )

    if data.get("capture", {}).get("format") not in ("png", "jpeg"):
        raise ConfigError("Screenshot format must be 'png' or 'jpeg'.")

    anthropic = data.get("anthropic", {})
    effort = anthropic.get("effort", "low")
    if effort not in ANTHROPIC_EFFORTS:
        raise ConfigError(
            f"Unknown Anthropic effort {effort!r}. "
            f"Pick one of: {', '.join(ANTHROPIC_EFFORTS)}."
        )

    questions = data.get("quick_questions")
    if not isinstance(questions, list) or not all(
        isinstance(q, str) for q in questions
    ):
        raise ConfigError("quick_questions must be a list of questions.")
    if len(questions) > MAX_QUICK_QUESTIONS:
        raise ConfigError(
            f"At most {MAX_QUICK_QUESTIONS} quick questions fit in the panel."
        )
    if any(len(q) > MAX_QUICK_QUESTION_LENGTH for q in questions):
        raise ConfigError(
            f"Keep each quick question under {MAX_QUICK_QUESTION_LENGTH} characters."
        )

    for key in ("history_limit", "request_timeout"):
        value = data.get(key)
        if not isinstance(value, int) or value <= 0:
            raise ConfigError(f"{key} must be a positive whole number.")

    for name in PROVIDERS:
        max_tokens = data.get(name, {}).get("max_tokens")
        if not isinstance(max_tokens, int) or max_tokens <= 0:
            raise ConfigError(f"{name}.max_tokens must be a positive whole number.")


class Settings:
    """Load / save / mask the settings JSON file."""

    def __init__(self, directory: str) -> None:
        self.directory = directory
        self.path = os.path.join(directory, SETTINGS_FILENAME)
        self._data: Dict[str, Any] = copy.deepcopy(DEFAULTS)

    # -- persistence ----------------------------------------------------

    def load(self) -> Dict[str, Any]:
        """Read the settings file, filling in defaults for anything missing.

        A missing or corrupt file is not an error: we fall back to defaults so
        the plugin still starts and the user can fix it from the UI.
        """
        try:
            with open(self.path, "r", encoding="utf-8") as handle:
                stored = json.load(handle)
        except FileNotFoundError:
            stored = {}
        except (OSError, ValueError):
            # Corrupt file -- keep it around for forensics, start from defaults.
            try:
                os.replace(self.path, self.path + ".corrupt")
            except OSError:
                pass
            stored = {}

        if not isinstance(stored, dict):
            stored = {}
        self._data = _deep_merge(DEFAULTS, stored)
        return self._data

    def save(self) -> None:
        """Write the settings file atomically with restrictive permissions."""
        os.makedirs(self.directory, exist_ok=True)
        try:
            os.chmod(self.directory, 0o700)
        except OSError:
            pass

        fd, tmp_path = tempfile.mkstemp(dir=self.directory, prefix=".settings-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(self._data, handle, indent=2, sort_keys=True)
            os.chmod(tmp_path, 0o600)
            os.replace(tmp_path, self.path)
        except BaseException:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise

    # -- access ---------------------------------------------------------

    @property
    def data(self) -> Dict[str, Any]:
        """The full settings dict, secrets included. Backend use only."""
        return self._data

    def public(self) -> Dict[str, Any]:
        """Settings safe to hand to the frontend: every secret is masked.

        Also reports which providers hold a key, so the UI can show a
        configured/not-configured badge without ever seeing the key itself.
        """
        redacted = _redact(copy.deepcopy(self._data))
        redacted["_configured"] = {
            name: bool(self._data.get(name, {}).get("api_key"))
            for name in PROVIDERS
        }
        # Ollama is normally keyless, so "configured" means "has a base URL".
        redacted["_configured"]["ollama"] = bool(
            self._data.get("ollama", {}).get("base_url")
        )
        return redacted

    def update(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        """Apply a partial update and persist it.

        A secret whose incoming value is empty or unchanged-and-masked is left
        alone -- that is what lets the frontend round-trip the masked value it
        was given without wiping the stored key.
        """
        patch = _strip_unchanged_secrets(patch, self._data)
        candidate = _deep_merge(self._data, patch)
        validate(candidate)
        self._data = candidate
        self.save()
        return self.public()

    def reset(self) -> Dict[str, Any]:
        """Restore every default and persist. This clears stored API keys."""
        self._data = copy.deepcopy(DEFAULTS)
        self.save()
        return self.public()

    def provider_config(self, provider: str | None = None) -> Dict[str, Any]:
        name = provider or self._data.get("provider", "anthropic")
        if name not in PROVIDERS:
            raise ConfigError(f"Unknown provider {name!r}.")
        config = dict(self._data.get(name, {}))
        config["provider"] = name
        return config


def _strip_unchanged_secrets(
    patch: Dict[str, Any], current: Dict[str, Any]
) -> Dict[str, Any]:
    """Drop secret fields from `patch` that are empty or still masked."""
    out: Dict[str, Any] = {}
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(current.get(key), dict):
            nested = _strip_unchanged_secrets(value, current[key])
            if nested:
                out[key] = nested
            continue
        if key in SECRET_KEYS:
            if value is None:
                # Explicit clear. The UI's "Clear key" button sends null.
                out[key] = ""
                continue
            if isinstance(value, str):
                stored = current.get(key, "")
                # An empty string, or the masked form of what we already hold,
                # means "leave it as it is" -- not "delete it".
                if value == "" or value == mask_secret(stored):
                    continue
        out[key] = value
    return out
