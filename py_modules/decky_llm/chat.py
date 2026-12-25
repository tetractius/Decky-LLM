"""Conversation state: one screenshot, then as many follow-up turns as you like.

`ChatSession` owns the message list, decides which turns get resent to the
provider, and keeps base64 image data away from the frontend -- the UI only
ever receives text plus a small preview thumbnail.
"""

from __future__ import annotations

import glob
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from . import capture as capture_mod
from . import context as context_mod
from .errors import ConfigError
from .log import logger
from .providers import Reply, build_provider, encode_image, guide_domains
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
    #: The screenshot file behind `image`, for providers that read files
    #: (Claude Code opens it with its Read tool).
    image_path: Optional[str] = None
    created_at: float = field(default_factory=time.time)
    #: The model that wrote an assistant turn, so the transcript can say so.
    model: str = ""
    #: Context block sent ahead of a user turn's text (game, device, OS).
    #: Sent to the provider, never shown in the transcript.
    context: str = ""
    #: The game a user turn was asked about, for the transcript.
    game: str = ""
    #: Guide pages an assistant turn drew on: [{"title", "url"}].
    sources: List[Dict[str, str]] = field(default_factory=list)

    def public(self) -> Dict[str, Any]:
        """The frontend-safe view: no base64, just a flag."""
        return {
            "role": self.role,
            "text": self.text,
            "hasImage": self.image is not None,
            "createdAt": self.created_at,
            "model": self.model,
            "game": self.game,
            "sources": self.sources,
        }

    def wire_text(self) -> str:
        return f"{self.context}\n\n{self.text}" if self.context else self.text


class ChatSession:
    def __init__(self, settings: Settings, runtime_dir: str) -> None:
        self.settings = settings
        self.runtime_dir = runtime_dir
        self.turns: List[Turn] = []
        self.screenshot_path: Optional[str] = None
        self._image: Optional[Dict[str, str]] = None
        # Whether `_image` has gone out with a question yet. Tracked per
        # capture, so a fresh "Capture again" mid-conversation is sent with
        # the next question instead of being silently ignored.
        self._image_sent = False
        # The question currently being answered, so a panel that was closed
        # and reopened mid-request can show that something is in flight.
        self.pending: Optional[str] = None
        # One question at a time: the chat panel and the full-screen page can
        # both send, and interleaved turns would scramble the transcript.
        self._ask_lock = threading.Lock()
        # Claude Code keeps its own conversation; follow-ups resume it.
        self._claude_code_session: Optional[str] = None

    # -- state ----------------------------------------------------------

    def reset(self) -> None:
        self.turns = []
        self.screenshot_path = None
        self._image = None
        self._image_sent = False
        self._claude_code_session = None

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
        self._image_sent = False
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

    def capture_and_ask(
        self,
        question: str,
        tier: Optional[str] = None,
        game: Any = None,
        lookup: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """One-press flow: grab the current frame, then ask about it.

        The question is checked first so an empty preset does not cost a
        capture. A failed capture raises before anything is sent, so the
        question is never asked about a stale frame.
        """
        if not (question or "").strip():
            raise ConfigError("Type a question first.")
        screenshot = self.take_screenshot()
        result = self.ask(question, tier, game, lookup)
        result["screenshot"] = screenshot
        return result

    def ask(
        self,
        question: str,
        tier: Optional[str] = None,
        game: Any = None,
        lookup: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Send `question` (plus the screenshot, when appropriate) and reply.

        `tier` picks the model level; None means the typed-question level
        (`chat_tier`).
        """
        question = (question or "").strip()
        if not question:
            raise ConfigError("Type a question first.")

        if not self._ask_lock.acquire(blocking=False):
            raise ConfigError(
                "Still answering the previous question. Wait for it to finish."
            )
        try:
            self.pending = question
            return self._ask_locked(question, tier, game, lookup)
        finally:
            self.pending = None
            self._ask_lock.release()

    def _ask_locked(
        self,
        question: str,
        tier: Optional[str],
        game: Any = None,
        lookup: Optional[bool] = None,
    ) -> Dict[str, Any]:
        data = self.settings.data
        timeout = float(data.get("request_timeout", 90))
        config = self.settings.provider_config(tier=tier)

        # Guide lookups: on in settings, for a provider that can, and not
        # switched off for this question (a quick question can opt out).
        guides = config["guides"]
        if lookup is False:
            guides["enabled"] = False
        guide_url = ""
        if guides.get("enabled"):
            guide_url = context_mod.guide_url_for(game, data.get("game_guides"))
            if guide_url:
                # Fetch tools only open links present in the conversation, and
                # with "only these sites" only on those: name it, allow its site.
                config["guide_extra_domain"] = context_mod.guide_host(guide_url)
        if config.get("provider") == "claudecode":
            config["resume_session"] = self._claude_code_session

        # Build the provider before touching the transcript: a missing API key
        # raises here, and leaving a stray user turn behind for that would show
        # the question in the history with no answer under it.
        provider = build_provider(config, timeout=timeout)

        attach_image: Optional[Dict[str, str]] = None
        if self._image is not None and (
            not self._image_sent or data.get("resend_image_each_turn", False)
        ):
            attach_image = self._image

        parts: List[str] = []
        if data.get("include_context", True):
            mode = "Game Mode" if capture_mod._find_gamescope_runtime_dir() else "Desktop Mode"
            parts.append(context_mod.describe(game, mode))
        if guides.get("enabled"):
            parts.append(
                context_mod.describe_lookups(
                    guide_domains(config), guide_url, bool(guides.get("only_these_sites"))
                )
            )
        self.turns.append(
            Turn(
                role="user",
                text=question,
                image=attach_image,
                image_path=self.screenshot_path if attach_image is not None else None,
                context="\n".join(parts),
                game=context_mod.game_label(game),
            )
        )
        wire = self._wire_messages(int(data.get("history_limit", 12)))

        try:
            reply: Reply = provider.complete(data.get("system_prompt", ""), wire)
        except Exception:
            # Drop the user turn we optimistically appended so a retry does not
            # duplicate it in the transcript.
            self.turns.pop()
            raise

        if attach_image is not None:
            self._image_sent = True
        if reply.session_id:
            self._claude_code_session = reply.session_id
        self.turns.append(
            Turn(
                role="assistant",
                text=reply.text,
                model=reply.model or config["model"],
                sources=list(reply.sources),
            )
        )
        return {
            "reply": reply.text,
            "model": reply.model or config["model"],
            "tier": config["tier"],
            "provider": reply.provider,
            "stopReason": reply.stop_reason,
            "usage": reply.usage,
            "sources": reply.sources,
            "history": self.history(),
        }

    def _wire_messages(self, limit: int) -> List[Dict[str, Any]]:
        """The trailing window of turns to send, in provider-neutral form.

        The window always keeps the turn carrying the latest screenshot, even
        when it has scrolled out of `limit` -- otherwise a long conversation
        silently loses the image it is about. Older screenshots that are still
        inside the window are sent as they are.
        """
        window = self.turns[-limit:] if limit > 0 else list(self.turns)

        image_turn = next((turn for turn in reversed(self.turns) if turn.image), None)
        # Identity, not equality: two turns with the same text and timestamp
        # would compare equal as dataclasses and hide a real omission.
        if image_turn is not None and not any(turn is image_turn for turn in window):
            window = [image_turn] + window

        return [
            {
                "role": turn.role,
                "text": turn.wire_text(),
                "image": turn.image,
                "image_path": turn.image_path,
            }
            for turn in window
        ]
