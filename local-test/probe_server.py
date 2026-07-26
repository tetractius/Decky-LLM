#!/usr/bin/env python3
"""Check that a local model server is reachable, and that it can actually see.

Run this before `sim_chat.py`. It answers, in order:

1. Is the server up and does the URL have the `/v1` mistake in it?
2. Which models does it have?
3. Does a plain text request work?
4. Does an *image* request work -- i.e. is the vision projector loaded?

Step 4 is the one worth having. A vision model served without its `mmproj`
starts fine, accepts images, and silently ignores them; the only symptom is
vaguely wrong answers. Here we send a picture containing a word and check
whether the reply contains it.

    python3 local-test/probe_server.py
    python3 local-test/probe_server.py --base-url http://192.168.1.50:8080
    python3 local-test/probe_server.py --provider ollama --base-url http://localhost:11434
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from typing import Any, List, Optional, Tuple

from harness import (
    Colour,
    apply_verbosity,
    add_common_arguments,
    build_settings,
    check_base_url,
    fail,
    info,
    ok,
    warn,
)

#: The word drawn into the probe image. Deliberately not a word a model would
#: produce by chance when guessing about a picture it cannot see.
VISION_CANARY = "ZEPHYR"


def get_json(url: str, timeout: float = 10.0) -> Tuple[int, Any]:
    request = urllib.request.Request(url, method="GET")
    request.add_header("accept", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
            try:
                return response.status, json.loads(raw)
            except ValueError:
                return response.status, {"_raw": raw[:400]}
    except urllib.error.HTTPError as exc:
        return exc.code, {"_raw": exc.read().decode("utf-8", errors="replace")[:400]}
    except Exception as exc:  # noqa: BLE001 - reported, not handled
        return 0, {"_error": str(exc)}


def list_models(provider: str, base_url: str) -> Optional[List[str]]:
    root = base_url.rstrip("/")
    path = "/api/tags" if provider == "ollama" else "/v1/models"
    status, body = get_json(root + path)

    if status == 0:
        fail(f"Could not reach {root}{path}")
        info(f"  {body.get('_error', '')}")
        info("  Check that the server is running, that it was started with a")
        info("  host of 0.0.0.0, and that no firewall is in the way.")
        return None

    if status >= 400:
        fail(f"{root}{path} returned HTTP {status}")
        info(f"  {json.dumps(body)[:300]}")
        return None

    if provider == "ollama":
        names = [m.get("name", "") for m in body.get("models", []) if isinstance(m, dict)]
    else:
        names = [m.get("id", "") for m in body.get("data", []) if isinstance(m, dict)]

    names = [n for n in names if n]
    ok(f"Server reachable at {root} ({len(names)} model(s))")
    for name in names:
        print(f"    {Colour.CYAN}{name}{Colour.RESET}")
    if not names:
        warn("The server is up but has no models loaded.")
    return names


def probe_text(settings, timeout: float) -> bool:
    from decky_llm.providers import build_provider

    provider = build_provider(settings.provider_config(), timeout=timeout)
    print(f"\n{Colour.BOLD}Text request{Colour.RESET}")

    started = time.time()
    try:
        reply = provider.complete(
            "You are a test harness. Answer with exactly one word.",
            [{"role": "user", "text": "Reply with the single word: pong", "image": None}],
        )
    except Exception as exc:  # noqa: BLE001 - this is the report
        fail(f"{type(exc).__name__}: {exc}")
        detail = getattr(exc, "detail", None)
        if detail:
            info(f"  {detail}")
        return False

    elapsed = time.time() - started
    ok(f"Replied in {elapsed:.1f}s: {reply.text[:80]!r}")
    if reply.model:
        info(f"  model: {reply.model}")
    return True


def probe_vision(settings, timeout: float) -> bool:
    from decky_llm.providers import build_provider, encode_image
    from make_frame import write_canary_frame

    print(f"\n{Colour.BOLD}Vision request{Colour.RESET}")

    path = write_canary_frame(VISION_CANARY)
    image = encode_image(path)
    info(f"  sent a 640x360 image containing the word {VISION_CANARY}")

    provider = build_provider(settings.provider_config(), timeout=timeout)
    started = time.time()
    try:
        reply = provider.complete(
            "You are a test harness. Answer briefly.",
            [
                {
                    "role": "user",
                    "text": "What word is written in this image? "
                    "Reply with just the word.",
                    "image": image,
                }
            ],
        )
    except Exception as exc:  # noqa: BLE001 - this is the report
        fail(f"{type(exc).__name__}: {exc}")
        detail = getattr(exc, "detail", None)
        if detail:
            info(f"  {detail}")
        info("  A 400 here usually means the model is not vision-capable.")
        return False

    elapsed = time.time() - started

    if VISION_CANARY.lower() in reply.text.lower():
        ok(f"Read the image correctly in {elapsed:.1f}s: {reply.text.strip()[:80]!r}")
        return True

    fail(f"Did not read the image ({elapsed:.1f}s): {reply.text.strip()[:120]!r}")
    info("  The request succeeded but the model could not see the picture.")
    info("  Most likely causes, in order:")
    info("    1. llama-server started without --mmproj (the vision projector).")
    info("    2. The loaded model is text-only -- check for the vision badge")
    info("       in LM Studio, or a matching mmproj file for the GGUF.")
    info("    3. The model genuinely has weak OCR. Try sim_chat.py with a real")
    info("       screenshot before concluding this one; the canary is small text.")
    return False


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check a local model server for Decky LLM.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    add_common_arguments(parser)
    parser.add_argument(
        "--skip-vision", action="store_true", help="Only run the text check."
    )
    args = parser.parse_args()

    apply_verbosity(args)
    check_base_url(args.base_url)

    print(f"{Colour.BOLD}Server{Colour.RESET}")
    names = list_models(args.provider, args.base_url)
    if names is None:
        return 1

    if not args.model and names:
        args.model = names[0]
        info(f"\nUsing the first model listed: {args.model}")

    settings = build_settings(args)

    if not probe_text(settings, args.timeout):
        return 1

    if args.skip_vision:
        return 0

    if not probe_vision(settings, args.timeout):
        return 1

    print(f"\n{Colour.GREEN}Ready.{Colour.RESET} Now try:")
    print(
        f"  python3 local-test/sim_chat.py --base-url {args.base_url} "
        f"--model {args.model or '<model>'} --image <screenshot.png>"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
