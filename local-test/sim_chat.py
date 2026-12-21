#!/usr/bin/env python3
"""Simulate the Decky LLM chat loop against a screenshot on disk.

This drives the real `ChatSession`, so image-attachment rules, the history
window, the "keep the screenshot turn even when it falls out of the window"
behaviour and the provider request shape are all exercised exactly as they are
on the handheld. Only the compositor call is replaced.

    # one-shot
    python3 local-test/sim_chat.py --image shot.png --ask "What game is this?"

    # interactive, which is the point of it
    python3 local-test/sim_chat.py --image shot.png

    # find the image size at which your model stops reading the HUD
    python3 local-test/sim_chat.py --sweep --ask "What is my health?"

Inside the REPL, `/help` lists the commands. `/wire` is the useful one: it
prints the exact JSON that would go to the server, with the base64 elided.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from typing import Any, Dict, List, Optional

from harness import (
    Colour,
    apply_verbosity,
    add_common_arguments,
    attach_image,
    build_settings,
    check_base_url,
    default_frame,
    fail,
    human_bytes,
    info,
    make_session,
    ok,
    warn,
)

SWEEP_EDGES = (1600, 1280, 960, 720, 512)

HELP = """
  /help              this
  /new               start a fresh conversation, keeping the screenshot
  /image <path>      attach a different screenshot
  /history           the transcript as the frontend would see it
  /wire              the exact request body for the next turn (base64 elided)
  /settings          the resolved settings for this run
  /system <text>     replace the system prompt for subsequent turns
  /quit              leave
"""


def elide_base64(value: Any) -> Any:
    """Recursively shorten anything that looks like image data, for printing."""
    if isinstance(value, dict):
        return {key: elide_base64(item) for key, item in value.items()}
    if isinstance(value, list):
        return [elide_base64(item) for item in value]
    if isinstance(value, str) and len(value) > 120:
        return f"<{len(value)} chars elided>"
    return value


def show_reply(result: Dict[str, Any], elapsed: float) -> None:
    print(f"\n{Colour.GREEN}{result['reply']}{Colour.RESET}\n")

    usage = result.get("usage") or {}
    bits = [f"{elapsed:.1f}s"]
    if result.get("model"):
        bits.append(result["model"])
    prompt_tokens = usage.get("input_tokens") or usage.get("prompt_tokens")
    reply_tokens = usage.get("output_tokens") or usage.get("completion_tokens")
    if prompt_tokens:
        bits.append(f"in {prompt_tokens}")
    if reply_tokens:
        bits.append(f"out {reply_tokens}")
        if elapsed > 0:
            bits.append(f"{reply_tokens / elapsed:.1f} tok/s")
    if result.get("stopReason"):
        bits.append(result["stopReason"])
    info("  " + "  ·  ".join(bits))


def ask_once(session, question: str) -> bool:
    started = time.time()
    try:
        result = session.ask(question)
    except Exception as exc:  # noqa: BLE001 - the harness reports, never raises
        elapsed = time.time() - started
        fail(f"{type(exc).__name__} after {elapsed:.1f}s: {exc}")
        detail = getattr(exc, "detail", None)
        if detail:
            info(f"  {detail}")
        if getattr(exc, "retryable", False):
            info("  This one is worth retrying.")
        return False
    show_reply(result, time.time() - started)
    return True


def run_sweep(args, question: str) -> int:
    """Ask the same question at descending image sizes.

    The point is to find where your model stops being able to read on-screen
    text, which is the number that should drive `capture.max_edge` in Settings.
    """
    image = args.image or default_frame()
    if not image:
        fail("No image. Pass --image, or run make_frame.py first.")
        return 1

    print(f"{Colour.BOLD}Sweeping max_edge{Colour.RESET}  question: {question!r}\n")

    for edge in SWEEP_EDGES:
        settings = build_settings(args, capture={"max_edge": edge, "format": args.format})
        session = make_session(settings)
        try:
            meta = attach_image(session, image, quiet=True)
        except SystemExit as exc:
            fail(str(exc))
            return 1

        header = f"max_edge {edge:>4}  ({human_bytes(meta['preparedBytes'])})"
        print(f"{Colour.BOLD}{header}{Colour.RESET}")
        ask_once(session, question)

    info("\nPick the smallest size that still answers correctly, then set")
    info("capture.max_edge to it in the plugin's Settings.")
    return 0


def repl(session, args) -> int:
    print(f"\n{Colour.DIM}/help for commands, /quit to leave{Colour.RESET}")

    while True:
        try:
            line = input(f"\n{Colour.BOLD}you >{Colour.RESET} ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0

        if not line:
            continue

        if line.startswith("/"):
            command, _, rest = line.partition(" ")
            rest = rest.strip()

            if command in ("/quit", "/q", "/exit"):
                return 0

            if command == "/help":
                print(HELP)

            elif command == "/new":
                image = session._image
                path = session.screenshot_path
                session.reset()
                session._image = image
                session.screenshot_path = path
                ok("New conversation. The screenshot is still attached.")

            elif command == "/image":
                if not rest:
                    fail("Usage: /image <path>")
                    continue
                # Reset first: a new screenshot means a new conversation, and
                # reset() clears the attached image.
                session.reset()
                try:
                    meta = attach_image(session, os.path.expanduser(rest))
                except SystemExit as exc:
                    fail(str(exc))
                    continue
                ok(
                    f"Attached {meta['source']} "
                    f"({human_bytes(meta['originalBytes'])} → "
                    f"{human_bytes(meta['preparedBytes'])})"
                )

            elif command == "/history":
                print(json.dumps(session.history(), indent=2))

            elif command == "/wire":
                from decky_llm.providers import build_provider

                data = session.settings.data
                wire = session._wire_messages(int(data.get("history_limit", 12)))
                # A turn is only added when you ask, so show what the *next*
                # question would look like alongside it.
                provider = build_provider(session.settings.provider_config())
                request = provider.build(data.get("system_prompt", ""), wire)
                print(f"\n{Colour.CYAN}POST {request['url']}{Colour.RESET}")
                print(json.dumps(elide_base64(request["payload"]), indent=2))

            elif command == "/settings":
                print(json.dumps(session.settings.public(), indent=2))

            elif command == "/system":
                if not rest:
                    print(session.settings.data.get("system_prompt", ""))
                    continue
                session.settings.update({"system_prompt": rest})
                ok("System prompt replaced.")

            else:
                fail(f"Unknown command {command}. /help for the list.")

            continue

        ask_once(session, line)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Simulate a Decky LLM conversation about a screenshot.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=HELP,
    )
    add_common_arguments(parser)
    parser.add_argument(
        "--image",
        default="",
        help="Screenshot to ask about. Defaults to the newest file in "
        "local-test/frames/, generating a synthetic one if that is empty.",
    )
    parser.add_argument("--ask", default="", help="Ask one question and exit.")
    parser.add_argument(
        "--system", default="", help="Override the system prompt for this run."
    )
    parser.add_argument(
        "--game",
        default="",
        help="Name the game in the system prompt. Worth doing with local "
        "models -- they are much better at reasoning about a game they have "
        "been told the name of than at recognising it.",
    )
    parser.add_argument("--max-edge", type=int, default=1280)
    parser.add_argument("--format", default="png", choices=("png", "jpeg"),
                        help="png (default here) preserves small HUD text; the "
                             "plugin defaults to jpeg to save bandwidth.")
    parser.add_argument(
        "--sweep",
        action="store_true",
        help="Ask --ask at several image sizes to calibrate capture.max_edge.",
    )
    args = parser.parse_args()

    apply_verbosity(args)
    check_base_url(args.base_url)

    if args.sweep:
        return run_sweep(args, args.ask or "What is my health?")

    overrides: Dict[str, Any] = {
        "capture": {"max_edge": args.max_edge, "format": args.format}
    }
    if args.system:
        overrides["system_prompt"] = args.system
    elif args.game:
        overrides["system_prompt"] = (
            "You are a concise in-game assistant on a handheld console. "
            f"The user is playing {args.game} and has sent a screenshot of "
            "their current frame. Answer from what is visible. If the answer "
            "depends on game knowledge you are not sure of, say so in one "
            "sentence rather than guessing."
        )

    settings = build_settings(args, **overrides)
    session = make_session(settings)

    image = args.image or default_frame()
    if not image:
        from make_frame import GROUND_TRUTH, build_frame, write_png

        here = os.path.dirname(os.path.abspath(__file__))
        image = os.path.join(here, "frames", "synthetic.png")
        os.makedirs(os.path.dirname(image), exist_ok=True)
        write_png(image, build_frame())
        warn("No screenshot given, so a synthetic frame was generated.")
        info(f"  Ground truth: {json.dumps(GROUND_TRUTH)}")
        info("  A real screenshot is a much better test.")

    meta = attach_image(session, os.path.expanduser(image))

    print(f"\n{Colour.BOLD}Decky LLM — local simulation{Colour.RESET}")
    info(f"  provider  {args.provider} @ {args.base_url}")
    info(f"  model     {args.model or '(server default)'}")
    info(
        f"  image     {os.path.basename(meta['source'])}  "
        f"{human_bytes(meta['originalBytes'])} → {human_bytes(meta['preparedBytes'])} "
        f"({meta['mediaType']}, max_edge {meta['maxEdge']})"
    )

    if args.ask:
        return 0 if ask_once(session, args.ask) else 1

    return repl(session, args)


if __name__ == "__main__":
    sys.exit(main())
