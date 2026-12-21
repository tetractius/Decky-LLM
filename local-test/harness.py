"""Shared plumbing for the local-test scripts.

These scripts drive the *real* plugin modules -- the same `Settings`,
`ChatSession` and provider adapters the Decky backend uses -- so that what you
see here is what the handheld would do. The only thing swapped out is capture:
instead of asking gamescope for the current frame, we take an image off disk
and run it through the same postprocessing the real capture path applies.

Nothing here imports `decky`, so it runs anywhere Python 3 does.
"""

from __future__ import annotations

import logging
import os
import sys
import tempfile
from typing import Any, Dict, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(ROOT, "py_modules") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "py_modules"))

from decky_llm import capture as capture_mod  # noqa: E402
from decky_llm.chat import ChatSession  # noqa: E402
from decky_llm.log import logger  # noqa: E402
from decky_llm.providers import encode_image  # noqa: E402
from decky_llm.settings import Settings  # noqa: E402

# The backend logs every conversion at INFO, which is right on the device and
# noise here. `--verbose` puts it back.
logger.setLevel(logging.WARNING)

#: Local servers ignore the key, but the OpenAI adapter refuses to build a
#: request without one. This is the placeholder the docs tell you to use.
PLACEHOLDER_KEY = "local"


class Colour:
    """ANSI codes, blanked out when stdout is not a terminal."""

    _on = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None

    RESET = "\033[0m" if _on else ""
    DIM = "\033[2m" if _on else ""
    BOLD = "\033[1m" if _on else ""
    RED = "\033[31m" if _on else ""
    GREEN = "\033[32m" if _on else ""
    YELLOW = "\033[33m" if _on else ""
    BLUE = "\033[34m" if _on else ""
    CYAN = "\033[36m" if _on else ""


def ok(message: str) -> None:
    print(f"{Colour.GREEN}✓{Colour.RESET} {message}")


def warn(message: str) -> None:
    print(f"{Colour.YELLOW}!{Colour.RESET} {message}")


def fail(message: str) -> None:
    print(f"{Colour.RED}✗{Colour.RESET} {message}")


def info(message: str) -> None:
    print(f"{Colour.DIM}{message}{Colour.RESET}")


def add_common_arguments(parser) -> None:
    """Register the connection flags every script here accepts."""
    parser.add_argument(
        "--provider",
        default="llamacpp",
        choices=("llamacpp", "openai", "ollama", "anthropic"),
        help="llamacpp for LM Studio and llama-server (default; no key needed), "
        "ollama for Ollama, openai for any other OpenAI-compatible server",
    )
    parser.add_argument(
        "--base-url",
        default="http://localhost:1234",
        help="Server root. Do NOT include /v1 -- the adapter appends it. "
        "(default: %(default)s)",
    )
    parser.add_argument(
        "--model",
        default="",
        help="Model id. Defaults to whatever the server lists first.",
    )
    parser.add_argument(
        "--api-key",
        default="",
        help="Only if the server checks one. With --provider openai a "
        f"placeholder ({PLACEHOLDER_KEY!r}) is filled in, since that adapter "
        "refuses to build a request without a key.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=180.0,
        help="Seconds to wait for a reply. Local models are slow on the first "
        "request of a session (default: %(default)s)",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Show the backend's own INFO logging (image conversion, retries).",
    )


def apply_verbosity(args) -> None:
    if getattr(args, "verbose", False):
        logging.basicConfig(level=logging.INFO)
        logger.setLevel(logging.INFO)


def check_base_url(base_url: str) -> None:
    """Warn about the `/v1` mistake rather than letting it 404 mysteriously."""
    if base_url.rstrip("/").endswith("/v1"):
        warn(
            f"Base URL ends with /v1: {base_url}\n"
            f"  The adapter appends /v1/chat/completions itself, so this will\n"
            f"  request /v1/v1/chat/completions and come back 404.\n"
            f"  Use {base_url.rstrip('/')[:-3].rstrip('/')} instead."
        )


def build_settings(args, **overrides: Any) -> Settings:
    """A `Settings` object configured from the CLI flags.

    Written into a throwaway directory so running these scripts can never
    disturb a real plugin installation's settings file.
    """
    settings = Settings(tempfile.mkdtemp(prefix="decky-llm-localtest-"))
    settings.load()

    patch: Dict[str, Any] = {
        "provider": args.provider,
        "request_timeout": max(1, int(args.timeout)),
        args.provider: {"base_url": args.base_url},
    }
    if args.model:
        patch[args.provider]["model"] = args.model
    api_key = getattr(args, "api_key", "") or (
        PLACEHOLDER_KEY if args.provider == "openai" else ""
    )
    if api_key:
        patch[args.provider]["api_key"] = api_key

    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(patch.get(key), dict):
            patch[key].update(value)
        else:
            patch[key] = value

    settings.update(patch)
    return settings


def make_session(settings: Settings) -> ChatSession:
    return ChatSession(settings, tempfile.mkdtemp(prefix="decky-llm-frames-"))


def attach_image(session: ChatSession, path: str, quiet: bool = False) -> Dict[str, Any]:
    """Attach `path` to the session as if it had just been captured.

    This mirrors `ChatSession.take_screenshot()` with the compositor call
    removed: the same downscale-and-re-encode step runs, so the bytes the model
    receives are the bytes the handheld would have sent.
    """
    if not os.path.exists(path):
        raise SystemExit(f"No such image: {path}")

    config = dict(session.settings.data.get("capture", {}))
    max_edge = int(config.get("max_edge", 1280))
    fmt = config.get("format", "jpeg")
    quality = int(config.get("jpeg_quality", 82))

    original_bytes = os.path.getsize(path)
    prepared = path

    if capture_mod._converter() is None:
        if not quiet:
            warn(
                "No image converter found (magick / convert / ffmpeg), so "
                "max_edge and format are NOT being applied -- the original "
                "file is sent as-is. `brew install imagemagick` to match what "
                "the handheld does."
            )
    else:
        prepared = capture_mod.postprocess(
            path,
            os.path.join(session.runtime_dir, "frame-localtest"),
            max_edge,
            fmt,
            quality,
        )

    session.screenshot_path = prepared
    session._image = encode_image(prepared)

    return {
        "source": path,
        "prepared": prepared,
        "mediaType": capture_mod.media_type_for(prepared),
        "originalBytes": original_bytes,
        "preparedBytes": os.path.getsize(prepared),
        "maxEdge": max_edge,
    }


def human_bytes(count: Optional[int]) -> str:
    if not count:
        return "0 B"
    value = float(count)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def default_frame() -> Optional[str]:
    """The newest image in `local-test/frames/`, if there is one."""
    frames_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "frames")
    if not os.path.isdir(frames_dir):
        return None
    candidates = [
        os.path.join(frames_dir, name)
        for name in os.listdir(frames_dir)
        if os.path.splitext(name)[1].lower() in (".png", ".jpg", ".jpeg")
    ]
    if not candidates:
        return None
    return max(candidates, key=os.path.getmtime)
