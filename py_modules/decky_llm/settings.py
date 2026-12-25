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
import re
import tempfile
from typing import Any, Dict

from .errors import ConfigError
from .local_llm import CATALOG as LOCAL_CATALOG
from .local_llm import DEFAULT_IMAGE as LOCAL_IMAGE
from .local_llm import DEFAULT_MODEL as LOCAL_DEFAULT_MODEL

SETTINGS_FILENAME = "settings.json"

DEFAULT_SYSTEM_PROMPT = (
    "You are an expert gaming assistant on a handheld console. The player has "
    "paused mid-game to ask you something, usually with a screenshot of what is "
    "on their screen right now.\n\n"
    "Questions may start with a context block from the plugin naming the game, "
    "the player's playtime and their device. Use it to identify the game, then "
    "answer with what you know about that game specifically: its quests, "
    "mechanics, items, locations, characters and common strategies. Read the "
    "on-screen text -- objectives, quest names, HUD values, menus -- and use it.\n\n"
    "Answer what the player is trying to do, not just what the picture shows: "
    "where they are, what the current objective means, and what to do next. If "
    "you are unsure of a game-specific detail, say so instead of inventing it. "
    "Don't spoil story beyond what is on screen unless asked. For questions "
    "about settings or performance, take the device and OS into account.\n\n"
    "Keep it short: they are reading on a small screen and want to get back to "
    "playing. A few sentences, or a few bullets for steps.\n"
    "Do not include internal or system XML tags in your response."
)

#: Earlier built-in prompts. A settings file still holding one of these word
#: for word gets the current default instead; an edited prompt is kept.
PREVIOUS_DEFAULT_SYSTEM_PROMPTS = (
    "You are a concise in-game assistant running on a handheld gaming console. "
    "The user is playing a game and has sent you a screenshot of their current "
    "frame. Answer their question about it directly and briefly -- they are "
    "reading on a small screen and want to get back to playing.\n"
    "Identify the game when it is relevant. If the screenshot is ambiguous, say "
    "what you can see and ask one short clarifying question.\n"
    "Do not include internal or system XML tags in your response.",
)

#: Model levels. Every provider maps each level to one of its models, so a
#: quick question can say "fast" and mean Haiku on Claude, a small model on
#: OpenAI, or whatever is loaded on a self-hosted server.
TIERS = ("fast", "balanced", "best")

DEFAULT_QUICK_QUESTIONS = (
    {"question": "What am I looking at?", "tier": "fast", "lookup": True},
    {"question": "What should I do next?", "tier": "fast", "lookup": True},
    {"question": "How do I beat this?", "tier": "fast", "lookup": True},
    # Needs only the screenshot: skip lookups, answer faster.
    {"question": "Translate the text on screen.", "tier": "fast", "lookup": False},
)

#: Guide sites Claude may search and read when guide lookups are on. Plain
#: hostnames; subdomains are covered (fandom.com covers every wiki on it).
DEFAULT_GUIDE_DOMAINS = (
    "ign.com",
    "fandom.com",
    "fextralife.com",
    "gamefaqs.gamespot.com",
    "game8.co",
    "powerpyx.com",
)

_HOSTNAME = re.compile(r"^(?=.{4,253}$)([a-z0-9-]{1,63}\.)+[a-z]{2,63}$")

#: Most one-press buttons the panel will show, and the longest label allowed.
MAX_QUICK_QUESTIONS = 8
MAX_QUICK_QUESTION_LENGTH = 200

#: Every setting the plugin understands, with its default value.
DEFAULTS: Dict[str, Any] = {
    "provider": "anthropic",
    "system_prompt": DEFAULT_SYSTEM_PROMPT,
    # Tell the model which game is running (from Steam) and on what device
    # and OS. Makes answers game-specific instead of a description of pixels.
    "include_context": True,
    # A guide to start from, per game: {"Control Resonant": "https://..."}.
    # Keyed by the name Steam reports; matched case-insensitively.
    "game_guides": {},
    # Looking things up in game guides, shared by both Claude providers: the
    # API one (Anthropic's server-side web tools, ~1 cent per search) and
    # Claude Code (its WebSearch / WebFetch, on your subscription).
    "guides": {
        "enabled": True,
        # Preferred sites; plain hostnames, subdomains included.
        "sites": list(DEFAULT_GUIDE_DOMAINS),
        # Off: prefer the sites above but use any relevant page (the best
        # walkthrough is often elsewhere). On: only these sites.
        "only_these_sites": False,
        # Claude API only: per-question caps on searches and page reads.
        "max_searches": 3,
        "max_fetches": 3,
    },
    # Which model level typed questions and follow-ups use. Quick questions
    # carry their own level.
    "chat_tier": "best",
    # How many prior messages (user + assistant) to resend with each turn.
    "history_limit": 12,
    # Re-send the screenshot on every follow-up turn, not just the first.
    # Off by default: the image stays in the transcript we resend, so paying
    # for it once is enough.
    "resend_image_each_turn": False,
    "request_timeout": 90,
    # One-press buttons in the quick-access panel. Each captures the current
    # frame and asks its question on its own model level.
    "quick_questions": [dict(q) for q in DEFAULT_QUICK_QUESTIONS],
    # Close the quick-access menu before a one-press capture, so the frame is
    # the game rather than the menu, and the answer arrives as a toast.
    "quick_close_menu": True,
    "anthropic": {
        "api_key": "",
        "base_url": "https://api.anthropic.com",
        "models": {
            "fast": "claude-haiku-5-5",
            "balanced": "claude-sonnet-5-5",
            "best": "claude-opus-5-5",
        },
        # Caps thinking + reply together. Current Claude models think by
        # default, so this needs headroom beyond the short reply itself.
        "max_tokens": 4096,
        # Send `thinking: {"type": "adaptive"}` explicitly. Current models
        # think whatever this says -- effort is the control there. This only
        # changes older models (Opus 4.8 / 4.7) that do not think unless asked.
        "thinking": False,
        # low | medium | high | xhigh | max. `low` keeps thinking short so a
        # handheld user gets a fast answer; raise it for harder questions.
        "effort": "low",
        # Ask the API to re-serve a policy-declined request on a fallback
        # model instead of returning the refusal. Not sent for Haiku, which
        # has no server-side fallback.
        "server_side_fallbacks": True,
    },
    # Claude Code on this device, signed in with your own Claude subscription.
    # The plugin runs `claude -p` per question; it never touches the login.
    "claudecode": {
        # Leave empty to find `claude` on PATH or in the usual install places.
        "path": "",
        "models": {"fast": "haiku", "balanced": "sonnet", "best": "opus"},
        # Most agent steps (reads, searches) per question; bounds time and usage.
        "max_turns": 8,
        # Seconds. A question with lookups takes ~20-40 s on Haiku.
        "timeout": 180,
    },
    "openai": {
        "api_key": "",
        "base_url": "https://api.openai.com",
        "models": {
            "fast": "gpt-5-mini",
            "balanced": "gpt-5-mini",
            "best": "gpt-5-mini",
        },
        "max_tokens": 4096,
    },
    # llama.cpp's `llama-server` speaks the OpenAI chat-completions API.
    "llamacpp": {
        "api_key": "",
        "base_url": "http://localhost:8080",
        # llama-server answers with whatever model it loaded; leave these
        # empty unless it runs several (router mode).
        "models": {"fast": "", "balanced": "", "best": ""},
        "max_tokens": 2048,
    },
    # A vision model on the handheld itself, which the plugin runs in a
    # llama.cpp container (see local_llm.py). One model serves every level.
    "local": {
        "model": LOCAL_DEFAULT_MODEL,
        # Loopback port the container publishes on.
        "port": 8181,
        "image": LOCAL_IMAGE,
        "context": 8192,
        "max_tokens": 1024,
    },
    "ollama": {
        "api_key": "",
        "base_url": "http://localhost:11434",
        "models": {
            "fast": "llama3.2-vision",
            "balanced": "llama3.2-vision",
            "best": "llama3.2-vision",
        },
        "max_tokens": 2048,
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

PROVIDERS = ("anthropic", "claudecode", "openai", "llamacpp", "local", "ollama")
#: Providers that work without an API key.
KEYLESS_PROVIDERS = ("claudecode", "llamacpp", "local", "ollama")
#: Providers that map each model level to its own model. `local` runs one.
TIERED_PROVIDERS = ("anthropic", "claudecode", "openai", "llamacpp", "ollama")
#: Providers that take a max_tokens setting.
TOKEN_PROVIDERS = ("anthropic", "openai", "llamacpp", "local", "ollama")
#: Providers that can look things up in game guides.
GUIDE_PROVIDERS = ("anthropic", "claudecode")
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


def normalize(data: Dict[str, Any]) -> Dict[str, Any]:
    """Upgrade older shapes in place so `validate` sees the current one.

    Runs on what was read from disk (or sent by the frontend) *before* it is
    merged onto the defaults, so "the file has no `models`" is still visible.

    - A quick question stored as a bare string becomes ``{question, tier}``
      on the fast level.
    - A provider with a single ``model`` and no ``models`` uses that model on
      every level.
    """
    anthropic = data.get("anthropic")
    if isinstance(anthropic, dict):
        moved = {
            "guide_lookups": "enabled",
            "guide_domains": "sites",
            "guide_max_searches": "max_searches",
            "guide_max_fetches": "max_fetches",
        }
        for old, new in moved.items():
            if old in anthropic:
                guides = data.setdefault("guides", {})
                if isinstance(guides, dict):
                    guides.setdefault(new, anthropic.pop(old))
    if data.get("system_prompt") in PREVIOUS_DEFAULT_SYSTEM_PROMPTS:
        data["system_prompt"] = DEFAULT_SYSTEM_PROMPT
    questions = data.get("quick_questions")
    if isinstance(questions, list):
        data["quick_questions"] = [
            {"question": q, "tier": "fast"} if isinstance(q, str) else q
            for q in questions
        ]
        for entry in data["quick_questions"]:
            if isinstance(entry, dict):
                entry.setdefault("lookup", True)
    for name in TIERED_PROVIDERS:
        config = data.get(name)
        if isinstance(config, dict) and "model" in config:
            legacy = config.pop("model")
            if isinstance(legacy, str) and legacy and "models" not in config:
                config["models"] = {tier: legacy for tier in TIERS}
    return data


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

    guides_cfg = data.get("guides", {})
    domains = guides_cfg.get("sites")
    if not isinstance(domains, list) or not 1 <= len(domains) <= 64:
        raise ConfigError("guides.sites must list 1 to 64 sites.")
    for domain in domains:
        if not isinstance(domain, str) or not _HOSTNAME.match(domain):
            raise ConfigError(
                f"{domain!r} is not a plain site name. Use e.g. ign.com "
                "(no https://, no path)."
            )
    for key in ("enabled", "only_these_sites"):
        if not isinstance(guides_cfg.get(key), bool):
            raise ConfigError(f"guides.{key} must be on or off.")
    for key in ("max_searches", "max_fetches"):
        value = guides_cfg.get(key)
        if not isinstance(value, int) or not 1 <= value <= 10:
            raise ConfigError(f"guides.{key} must be between 1 and 10.")

    claudecode = data.get("claudecode", {})
    if not isinstance(claudecode.get("path"), str):
        raise ConfigError("claudecode.path must be text.")
    turns = claudecode.get("max_turns")
    if not isinstance(turns, int) or not 1 <= turns <= 30:
        raise ConfigError("claudecode.max_turns must be between 1 and 30.")
    timeout = claudecode.get("timeout")
    if not isinstance(timeout, int) or not 30 <= timeout <= 600:
        raise ConfigError("claudecode.timeout must be between 30 and 600 seconds.")

    guides = data.get("game_guides")
    if not isinstance(guides, dict):
        raise ConfigError("game_guides must map game names to guide links.")
    for game, url in guides.items():
        if not isinstance(game, str) or not isinstance(url, str):
            raise ConfigError("game_guides must map game names to guide links.")
        if url and not re.match(r"^https?://[^\s/]+\.[^\s/]+(/\S*)?$", url):
            raise ConfigError(f"The guide for {game} is not a web link: {url!r}")

    if data.get("chat_tier") not in TIERS:
        raise ConfigError(
            f"Unknown model level {data.get('chat_tier')!r}. "
            f"Pick one of: {', '.join(TIERS)}."
        )

    questions = data.get("quick_questions")
    if not isinstance(questions, list):
        raise ConfigError("quick_questions must be a list.")
    if len(questions) > MAX_QUICK_QUESTIONS:
        raise ConfigError(
            f"At most {MAX_QUICK_QUESTIONS} quick questions fit in the panel."
        )
    for entry in questions:
        if not (
            isinstance(entry, dict)
            and isinstance(entry.get("question"), str)
            and entry.get("tier") in TIERS
            and isinstance(entry.get("lookup", True), bool)
        ):
            raise ConfigError(
                "Each quick question needs some text and a model level "
                f"({', '.join(TIERS)})."
            )
        if len(entry["question"]) > MAX_QUICK_QUESTION_LENGTH:
            raise ConfigError(
                f"Keep each quick question under {MAX_QUICK_QUESTION_LENGTH} "
                "characters."
            )

    local = data.get("local", {})
    if local.get("model") not in {model.id for model in LOCAL_CATALOG}:
        raise ConfigError(
            f"Unknown local model {local.get('model')!r}. Pick one in Settings."
        )
    port = local.get("port")
    if not isinstance(port, int) or not 1024 <= port <= 65535:
        raise ConfigError("local.port must be a number between 1024 and 65535.")
    if not isinstance(local.get("context"), int) or local["context"] < 1024:
        raise ConfigError("local.context must be at least 1024.")

    for key in ("history_limit", "request_timeout"):
        value = data.get(key)
        if not isinstance(value, int) or value <= 0:
            raise ConfigError(f"{key} must be a positive whole number.")

    for name in PROVIDERS:
        config = data.get(name, {})
        max_tokens = config.get("max_tokens")
        if name in TOKEN_PROVIDERS and (not isinstance(max_tokens, int) or max_tokens <= 0):
            raise ConfigError(f"{name}.max_tokens must be a positive whole number.")
        if name not in TIERED_PROVIDERS:
            continue
        models = config.get("models")
        if not isinstance(models, dict) or not all(
            isinstance(models.get(tier), str) for tier in TIERS
        ):
            raise ConfigError(
                f"{name}.models needs a model name for each level "
                f"({', '.join(TIERS)})."
            )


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
        self._data = _deep_merge(DEFAULTS, normalize(stored))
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
        # Self-hosted servers are normally keyless, so for them "configured"
        # means "has a server URL".
        redacted["_configured"] = {
            name: bool(
                self._data.get(name, {}).get(
                    "base_url" if name in KEYLESS_PROVIDERS else "api_key"
                )
            )
            for name in PROVIDERS
        }
        # The on-device model and Claude Code need nothing set up here.
        redacted["_configured"]["local"] = True
        redacted["_configured"]["claudecode"] = True
        # Its display name, so the panel can say "Gemma 4 E4B" without the
        # catalog. Read-only: never stored.
        local_model = redacted.get("local", {}).get("model")
        redacted["_local_label"] = next(
            (m.label for m in LOCAL_CATALOG if m.id == local_model), local_model or ""
        )
        return redacted

    def update(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        """Apply a partial update and persist it.

        A secret whose incoming value is empty or unchanged-and-masked is left
        alone -- that is what lets the frontend round-trip the masked value it
        was given without wiping the stored key.
        """
        patch = _strip_unchanged_secrets(normalize(copy.deepcopy(patch)), self._data)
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

    def provider_config(
        self, provider: str | None = None, tier: str | None = None
    ) -> Dict[str, Any]:
        """The active provider's settings, with `model` resolved for `tier`.

        `tier` defaults to `chat_tier`, the level typed questions use.
        """
        name = provider or self._data.get("provider", "anthropic")
        if name not in PROVIDERS:
            raise ConfigError(f"Unknown provider {name!r}.")
        tier = tier or self._data.get("chat_tier", "best")
        if tier not in TIERS:
            raise ConfigError(
                f"Unknown model level {tier!r}. Pick one of: {', '.join(TIERS)}."
            )
        config = copy.deepcopy(self._data.get(name, {}))
        config["provider"] = name
        config["tier"] = tier
        if name in TIERED_PROVIDERS:
            config["model"] = (config.get("models") or {}).get(tier, "").strip()
        # Guide settings travel with the provider config; chat may switch
        # lookups off for a question.
        config["guides"] = copy.deepcopy(self._data.get("guides", {}))
        if name not in GUIDE_PROVIDERS:
            config["guides"]["enabled"] = False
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
