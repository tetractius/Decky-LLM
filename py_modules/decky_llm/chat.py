"""Conversation state: one screenshot, then as many follow-up turns as you like.

`ChatSession` owns the message list, decides which turns get resent to the
provider, and keeps base64 image data away from the frontend -- the UI only
ever receives text plus a small preview thumbnail.
"""

from __future__ import annotations

import glob
import os
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from . import capture as capture_mod
from .errors import ConfigError
from .log import logger
from .providers import Reply, build_provider, encode_image
from .settings import Settings

#: Longest edge of the preview thumbnail sent to the UI, in pixels.
PREVIEW_MAX_EDGE = 320

#: Refuse to inline anything larger than this as a data: URL. Base64 inflates
#: by a third, and this crosses the plugin websocket.
PREVIEW_MAX_BYTES = 400_000

#: How many capture files to keep on disk before pruning the oldest.
KEEP_CAPTURES = 6


@dataclass
class Turn:
    role: str
    text: str
    image: Optional[Dict[str, str]] = None
    created_at: float = field(default_factory=time.time)

    def public(self) -> Dict[str, Any]:
        """The frontend-safe view: no base64, just a flag."""
        return {
            "role": self.role,
            "text": self.text,
            "hasImage": self.image is not None,
            "createdAt": self.created_at,
        }


class ChatSession:
    def __init__(self, settings: Settings, runtime_dir: str) -> None:
        self.settings = settings
        self.runtime_dir = runtime_dir
        self.turns: List[Turn] = []
        self.screenshot_path: Optional[str] = None
        self._image: Optional[Dict[str, str]] = None

    # -- state ----------------------------------------------------------

    def reset(self) -> None:
        self.turns = []
        self.screenshot_path = None
        self._image = None

    def history(self) -> List[Dict[str, Any]]:
        return [turn.public() for turn in self.turns]

    # -- screenshot -----------------------------------------------------

    def take_screenshot(self) -> Dict[str, Any]:
        """Capture the current frame and attach it to the next question.

        Returns metadata plus a small preview the UI can render, so the user
        can confirm they grabbed the frame they meant to.
        """
        config = dict(self.settings.data.get("capture", {}))
        shot = capture_mod.capture(self.runtime_dir, config)
        self.screenshot_path = shot.path
        self._image = encode_image(shot.path)
        self._prune_captures()

        logger.info(
            "decky-llm: captured %s via %s (%d bytes)",
            shot.path,
            shot.strategy,
            shot.size_bytes,
        )
        return {
            "path": shot.path,
            "strategy": shot.strategy,
            "sizeBytes": shot.size_bytes,
            "mediaType": shot.media_type,
            "preview": self._preview_data_url(shot.path),
            "notes": shot.notes,
        }

    def _preview_data_url(self, path: str) -> Optional[str]:
        """Build a small data: URL for the UI, or None if we cannot shrink it.

        We deliberately do not fall back to sending the full-size image: pushing
        a megabyte of base64 over the plugin's websocket to draw a thumbnail is
        not a good trade.
        """
        import base64

        if capture_mod._converter() is None:
            # Without a converter, postprocess() would just copy the full-size
            # image under a "preview" name. Say we have no preview instead.
            return None

        preview_base = os.path.join(self.runtime_dir, "preview")
        try:
            preview = capture_mod.postprocess(
                path, preview_base, PREVIEW_MAX_EDGE, "jpeg", 70
            )
        except Exception as exc:  # pragma: no cover - converter-dependent
            logger.warning("decky-llm: preview generation failed: %s", exc)
            return None

        # A failed conversion falls back to copying the original, so check the
        # size rather than trusting that we got a thumbnail.
        try:
            if os.path.getsize(preview) > PREVIEW_MAX_BYTES:
                return None
        except OSError:
            return None

        try:
            with open(preview, "rb") as handle:
                data = base64.standard_b64encode(handle.read()).decode("ascii")
        except OSError:
            return None
        return f"data:{capture_mod.media_type_for(preview)};base64,{data}"

    def _prune_captures(self) -> None:
        files = sorted(
            glob.glob(os.path.join(self.runtime_dir, "frame-*")),
            key=os.path.getmtime,
            reverse=True,
        )
        for stale in files[KEEP_CAPTURES:]:
            try:
                os.unlink(stale)
            except OSError:
                pass

    # -- asking ---------------------------------------------------------

    def ask(self, question: str) -> Dict[str, Any]:
        """Send `question` (plus the screenshot, when appropriate) and reply."""
        question = (question or "").strip()
        if not question:
            raise ConfigError("Type a question first.")

        data = self.settings.data

        # Build the provider before touching the transcript: a missing API key
        # raises here, and leaving a stray user turn behind for that would show
        # the question in the history with no answer under it.
        provider = build_provider(
            self.settings.provider_config(),
            timeout=float(data.get("request_timeout", 90)),
        )

        attach_image: Optional[Dict[str, str]] = None
        if self._image is not None:
            first_turn = not any(turn.image for turn in self.turns)
            if first_turn or data.get("resend_image_each_turn", False):
                attach_image = self._image

        self.turns.append(Turn(role="user", text=question, image=attach_image))
        wire = self._wire_messages(int(data.get("history_limit", 12)))

        try:
            reply: Reply = provider.complete(data.get("system_prompt", ""), wire)
        except Exception:
            # Drop the user turn we optimistically appended so a retry does not
            # duplicate it in the transcript.
            self.turns.pop()
            raise

        self.turns.append(Turn(role="assistant", text=reply.text))
        return {
            "reply": reply.text,
            "model": reply.model,
            "provider": reply.provider,
            "stopReason": reply.stop_reason,
            "usage": reply.usage,
            "history": self.history(),
        }

    def _wire_messages(self, limit: int) -> List[Dict[str, Any]]:
        """The trailing window of turns to send, in provider-neutral form.

        The window always keeps the turn carrying the screenshot, even when it
        has scrolled out of `limit` -- otherwise a long conversation silently
        loses the image it is about.
        """
        window = self.turns[-limit:] if limit > 0 else list(self.turns)

        image_turn = next((turn for turn in self.turns if turn.image), None)
        # Identity, not equality: two turns with the same text and timestamp
        # would compare equal as dataclasses and hide a real omission.
        if image_turn is not None and not any(turn is image_turn for turn in window):
            window = [image_turn] + window

        return [
            {"role": turn.role, "text": turn.text, "image": turn.image}
            for turn in window
        ]
