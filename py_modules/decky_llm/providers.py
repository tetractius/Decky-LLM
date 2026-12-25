"""Provider adapters: Anthropic, OpenAI, and Ollama.

Each adapter turns the plugin's internal message list into that provider's wire
format, sends it, and turns the reply back into plain text. The internal format
is deliberately tiny:

    {"role": "user" | "assistant", "text": str, "image": Image | None}

where `Image` is ``{"media_type": "image/jpeg", "data": "<base64>"}``.

Splitting build/parse from send is what makes these testable: the unit tests in
``tests/test_providers.py`` assert on the request body without any network.
"""

from __future__ import annotations

import base64
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from . import local_llm
from .errors import ConfigError, ProviderError, RefusalError
from .http import RETRYABLE_STATUSES, join_url, post_json
from .log import logger

ANTHROPIC_VERSION = "2023-06-01"
#: Anthropic's server-side web tools (with dynamic filtering). Claude runs the
#: searches and page reads itself; results come back in the same response.
WEB_SEARCH_TOOL = "web_search_20260318"
WEB_FETCH_TOOL = "web_fetch_20260318"
#: Cap on how much of a guide page goes into context, in tokens.
GUIDE_PAGE_TOKENS = 8000
#: How many times to resume a turn the API paused mid-lookup.
MAX_PAUSE_RESUMES = 3
#: Sources shown under an answer.
MAX_SOURCES = 3
#: Beta flag for the `fallbacks: "default"` scalar form.
ANTHROPIC_FALLBACK_BETA = "server-side-fallback-2026-07-01"


def supports_fallbacks(model: str) -> bool:
    """Whether to ask for a server-side refusal fallback on `model`.

    Claude Haiku has no server-side fallback, so asking for one would only
    cost a rejected request and a retry.
    """
    return "haiku" not in model.lower()


@dataclass
class Reply:
    text: str
    model: str = ""
    provider: str = ""
    stop_reason: str = ""
    usage: Dict[str, Any] = field(default_factory=dict)
    #: Guide pages the answer drew on: [{"title", "url"}].
    sources: List[Dict[str, str]] = field(default_factory=list)
    #: Claude Code's session, to resume on follow-ups.
    session_id: str = ""


def encode_image(path: str) -> Dict[str, str]:
    """Read an image off disk into the internal image dict."""
    from .capture import media_type_for

    with open(path, "rb") as handle:
        data = base64.standard_b64encode(handle.read()).decode("ascii")
    return {"media_type": media_type_for(path), "data": data}


def _http_error(status: int, body: Any, provider: str) -> ProviderError:
    """Map a provider's error response onto a message worth showing a user."""
    detail = _error_detail(body)
    friendly = {
        400: "The request was rejected as invalid.",
        401: f"Your {provider} API key was not accepted. Check it in Settings.",
        403: f"Your {provider} key does not have access to this model.",
        404: f"That {provider} model or endpoint does not exist. Check the model name.",
        413: "The request was too large. Lower the screenshot size in Settings.",
        429: f"{provider} is rate limiting you. Wait a moment and try again.",
        500: f"{provider} had an internal error.",
        502: f"{provider} is unreachable right now.",
        503: f"{provider} is unavailable right now.",
        529: f"{provider} is overloaded. Try again shortly.",
    }.get(status, f"{provider} returned HTTP {status}.")

    return ProviderError(
        friendly,
        detail=detail,
        status=status,
        retryable=status in RETRYABLE_STATUSES,
    )


def _error_detail(body: Any) -> Optional[str]:
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict):
            message = error.get("message")
            if isinstance(message, str):
                return message[:600]
        if isinstance(error, str):
            return error[:600]
        raw = body.get("_raw")
        if isinstance(raw, str):
            return raw[:600]
    return None


class Provider:
    """Interface every adapter implements."""

    name = "provider"
    #: Whether a request can go out without naming a model.
    model_optional = False

    def __init__(self, config: Dict[str, Any], timeout: float = 90.0) -> None:
        self.config = config
        self.timeout = timeout

    def model(self) -> str:
        """The model for this request, already resolved from its level."""
        model = (self.config.get("model") or "").strip()
        if not model and not self.model_optional:
            tier = self.config.get("tier", "")
            level = f" for the {tier.capitalize()} level" if tier else ""
            raise ConfigError(
                f"No {self.name} model is set{level}. Pick one in Settings."
            )
        return model

    def build(self, system: str, messages: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Return ``{"url", "headers", "payload"}`` for this turn."""
        raise NotImplementedError

    def parse(self, body: Any) -> Reply:
        raise NotImplementedError

    def complete(self, system: str, messages: List[Dict[str, Any]]) -> Reply:
        request = self.build(system, messages)
        status, body = post_json(
            request["url"], request["payload"], request["headers"], timeout=self.timeout
        )
        if status >= 400:
            raise _http_error(status, body, self.name)
        return self.parse(body)


# ---------------------------------------------------------------------------
# Anthropic


class AnthropicProvider(Provider):
    name = "Anthropic"

    def build(self, system: str, messages: List[Dict[str, Any]]) -> Dict[str, Any]:
        api_key = self.config.get("api_key") or os.environ.get("ANTHROPIC_API_KEY", "")
        if not api_key:
            raise ConfigError(
                "No Anthropic API key set. Add one in the plugin's Settings section."
            )

        headers = {
            "x-api-key": api_key,
            "anthropic-version": ANTHROPIC_VERSION,
        }

        payload: Dict[str, Any] = {
            "model": self.model(),
            "max_tokens": int(self.config.get("max_tokens", 4096)),
            "system": system,
            "messages": [self._message(m) for m in messages],
            # NOTE: no temperature / top_p / top_k. The 4.7+ family rejects
            # sampling parameters with a 400.
            #
            # Effort is the real latency/cost control. On Claude Opus 5.5
            # thinking is always on, and it defaults to `medium` effort, so we
            # always send effort explicitly.
            "output_config": {"effort": self.config.get("effort", "low")},
        }

        # Never send `{"type": "disabled"}`: Claude Opus 5.5 (and Sonnet 5.5)
        # answer it with a 400 at every effort level. "Thinking off" therefore
        # means "omit the field": models that think by default (Opus 5.5,
        # Opus 5, Sonnet 5.5) run adaptive at the chosen effort, and older
        # models that don't (Opus 4.8 / 4.7) run without thinking.
        if self.config.get("thinking"):
            payload["thinking"] = {"type": "adaptive"}

        guides = self.config.get("guides") or {}
        if guides.get("enabled"):
            search: Dict[str, Any] = {
                "type": WEB_SEARCH_TOOL,
                "name": "web_search",
                "max_uses": int(guides.get("max_searches", 3)),
            }
            fetch: Dict[str, Any] = {
                "type": WEB_FETCH_TOOL,
                "name": "web_fetch",
                "max_uses": int(guides.get("max_fetches", 3)),
                "max_content_tokens": GUIDE_PAGE_TOKENS,
                "citations": {"enabled": True},
            }
            if guides.get("only_these_sites"):
                # Hard restriction. Otherwise the sites are a preference stated
                # in the context: the best walkthrough is often elsewhere.
                search["allowed_domains"] = guide_domains(self.config)
                fetch["allowed_domains"] = guide_domains(self.config)
            payload["tools"] = [search, fetch]

        if self.config.get("server_side_fallbacks", True) and supports_fallbacks(
            payload["model"]
        ):
            # If the safety classifiers decline the request, have the API
            # re-serve it on Anthropic's recommended fallback model rather
            # than handing us back a refusal.
            headers["anthropic-beta"] = ANTHROPIC_FALLBACK_BETA
            payload["fallbacks"] = "default"

        return {
            "url": join_url(
                self.config.get("base_url", "https://api.anthropic.com"), "/v1/messages"
            ),
            "headers": headers,
            "payload": payload,
        }

    @staticmethod
    def _message(message: Dict[str, Any]) -> Dict[str, Any]:
        content: List[Dict[str, Any]] = []
        image = message.get("image")
        if image:
            # The image goes before the text, which is what Anthropic's vision
            # guidance recommends.
            content.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": image["media_type"],
                        "data": image["data"],
                    },
                }
            )
        content.append({"type": "text", "text": message.get("text", "")})
        return {"role": message["role"], "content": content}

    def parse(self, body: Any) -> Reply:
        stop_reason = body.get("stop_reason") or ""
        if stop_reason == "refusal":
            # Check this before reading content: on a refusal `content` is
            # empty or partial, so indexing it blindly would break.
            details = body.get("stop_details") or {}
            category = details.get("category")
            suffix = f" (category: {category})" if category else ""
            raise RefusalError(
                f"Claude declined to answer this one{suffix}. "
                "Try rephrasing, or switch provider in Settings.",
                detail=details.get("explanation"),
            )

        text = _text_of(body)

        if not text and stop_reason == "max_tokens":
            # Thinking counts toward `max_tokens` even though its text is not
            # returned, so a tight limit can be spent before any reply starts.
            raise ProviderError(
                "Claude ran out of tokens before it could answer. "
                "Raise Max reply tokens or lower Effort in Settings.",
                detail="stop_reason=max_tokens with no text content",
            )

        return Reply(
            text=text,
            model=body.get("model", ""),
            provider=self.name,
            stop_reason=stop_reason,
            usage=body.get("usage", {}) or {},
            sources=_sources_of([body]),
        )

    def complete(self, system: str, messages: List[Dict[str, Any]]) -> Reply:
        request = self.build(system, messages)
        status, body = post_json(
            request["url"], request["payload"], request["headers"], timeout=self.timeout
        )

        # The server-side fallback parameter is behind a beta flag. If this
        # account or endpoint does not have it, retry once without it rather
        # than failing the user's question over an optional feature.
        if status == 400 and "fallbacks" in request["payload"]:
            detail = (_error_detail(body) or "").lower()
            if "fallback" in detail or "beta" in detail:
                logger.warning(
                    "decky-llm: server-side fallbacks rejected, retrying without them"
                )
                request["payload"].pop("fallbacks", None)
                request["headers"].pop("anthropic-beta", None)
                status, body = post_json(
                    request["url"],
                    request["payload"],
                    request["headers"],
                    timeout=self.timeout,
                )

        if status >= 400:
            raise _http_error(status, body, self.name)

        # A turn with guide lookups can pause partway (`pause_turn`). Resume
        # by sending the paused content back unchanged as the assistant turn
        # -- no extra user message -- plus the code-execution container the
        # web tools' filtering ran in. Earlier paused parts may hold text too.
        paused: List[Dict[str, Any]] = []
        resumes = 0
        while body.get("stop_reason") == "pause_turn" and resumes < MAX_PAUSE_RESUMES:
            resumes += 1
            paused.append(body)
            payload = request["payload"]
            payload["messages"] = payload["messages"] + [
                {"role": "assistant", "content": body.get("content", [])}
            ]
            container = body.get("container")
            if isinstance(container, dict) and container.get("id"):
                payload["container"] = container["id"]
            status, body = post_json(
                request["url"], payload, request["headers"], timeout=self.timeout
            )
            if status >= 400:
                raise _http_error(status, body, self.name)

        reply = self.parse(body)
        if paused:
            reply.text = "".join(_raw_text_of(part) for part in paused + [body]).strip()
            reply.sources = _sources_of(paused + [body])
        return reply


def guide_domains(config: Dict[str, Any]) -> List[str]:
    """Guide sites for this question, or [] when lookups are off. Adds the
    host of this game's guide link if no listed site covers it."""
    guides = config.get("guides") or {}
    if not guides.get("enabled"):
        return []
    domains = [d for d in guides.get("sites", []) if isinstance(d, str) and d]
    extra = config.get("guide_extra_domain")
    if isinstance(extra, str) and extra and not any(
        extra == d or extra.endswith("." + d) for d in domains
    ):
        domains.append(extra)
    return domains


def _raw_text_of(body: Any) -> str:
    """All text blocks of one response, joined untrimmed. With web lookups an
    answer is split into several blocks around citations, and the spaces
    between them matter."""
    return "".join(
        block.get("text", "")
        for block in (body.get("content") or [])
        if isinstance(block, dict) and block.get("type") == "text"
    )


def _text_of(body: Any) -> str:
    return _raw_text_of(body).strip()


def _sources_of(bodies: List[Any]) -> List[Dict[str, str]]:
    """Guide pages an answer drew on: pages it read, then pages it cited."""
    found: List[Dict[str, str]] = []
    seen = set()

    def add(url: Any, title: Any) -> None:
        if isinstance(url, str) and url.startswith("http") and url not in seen:
            seen.add(url)
            found.append({"url": url, "title": title if isinstance(title, str) else ""})

    for body in bodies:
        for block in body.get("content") or []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "web_fetch_tool_result":
                result = block.get("content") or {}
                if isinstance(result, dict) and result.get("type") == "web_fetch_result":
                    document = result.get("content") or {}
                    add(result.get("url"), document.get("title") if isinstance(document, dict) else "")
            elif block.get("type") == "text":
                for citation in block.get("citations") or []:
                    if isinstance(citation, dict):
                        add(citation.get("url"), citation.get("title"))
    return found[:MAX_SOURCES]


# ---------------------------------------------------------------------------
# OpenAI (and any OpenAI-compatible endpoint)


class OpenAIProvider(Provider):
    name = "OpenAI"
    default_base_url = "https://api.openai.com"
    key_required = True

    def build(self, system: str, messages: List[Dict[str, Any]]) -> Dict[str, Any]:
        api_key = self.config.get("api_key") or (
            os.environ.get("OPENAI_API_KEY", "") if self.key_required else ""
        )
        if self.key_required and not api_key:
            raise ConfigError(
                f"No {self.name} API key set. Add one in the plugin's Settings section."
            )
        base_url = self.config.get("base_url") or self.default_base_url
        if not base_url:
            raise ConfigError(
                f"No {self.name} server URL set. Add one in the plugin's Settings section."
            )

        wire: List[Dict[str, Any]] = [{"role": "system", "content": system}]
        wire += [self._message(m) for m in messages]

        payload: Dict[str, Any] = {
            "messages": wire,
            "max_tokens": int(self.config.get("max_tokens", 1024)),
        }
        model = self.model()
        if model:
            payload["model"] = model

        headers: Dict[str, str] = {}
        if api_key:
            headers["authorization"] = f"Bearer {api_key}"

        return {
            "url": join_url(base_url, "/v1/chat/completions"),
            "headers": headers,
            "payload": payload,
        }

    @staticmethod
    def _message(message: Dict[str, Any]) -> Dict[str, Any]:
        image = message.get("image")
        if not image:
            return {"role": message["role"], "content": message.get("text", "")}
        return {
            "role": message["role"],
            "content": [
                {"type": "text", "text": message.get("text", "")},
                {
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:{image['media_type']};base64,{image['data']}"
                    },
                },
            ],
        }

    def parse(self, body: Any) -> Reply:
        choices = body.get("choices") or []
        if not choices:
            raise ProviderError(
                "OpenAI returned no choices.", detail=str(body)[:400]
            )
        message = choices[0].get("message") or {}
        content = message.get("content")
        if isinstance(content, list):  # some gateways return block lists
            content = "".join(
                part.get("text", "") for part in content if isinstance(part, dict)
            )
        return Reply(
            text=(content or "").strip(),
            model=body.get("model", ""),
            provider=self.name,
            stop_reason=choices[0].get("finish_reason", "") or "",
            usage=body.get("usage", {}) or {},
        )

    def complete(self, system: str, messages: List[Dict[str, Any]]) -> Reply:
        request = self.build(system, messages)
        status, body = post_json(
            request["url"], request["payload"], request["headers"], timeout=self.timeout
        )

        # Newer OpenAI models replaced `max_tokens` with
        # `max_completion_tokens` and reject the old name outright.
        if status == 400 and "max_tokens" in request["payload"]:
            detail = (_error_detail(body) or "").lower()
            if "max_completion_tokens" in detail:
                request["payload"]["max_completion_tokens"] = request["payload"].pop(
                    "max_tokens"
                )
                status, body = post_json(
                    request["url"],
                    request["payload"],
                    request["headers"],
                    timeout=self.timeout,
                )

        if status >= 400:
            raise _http_error(status, body, self.name)
        return self.parse(body)


# ---------------------------------------------------------------------------
# llama.cpp (`llama-server`, OpenAI-compatible)


class LlamaCppProvider(OpenAIProvider):
    """llama.cpp's `llama-server` speaks the OpenAI chat-completions API.

    It needs no key (send one only if it was started with `--api-key`), and it
    answers with whatever model it loaded, so the model name is optional. For
    screenshots it must be started with a vision projector (`--mmproj`).
    """

    name = "llama.cpp"
    default_base_url = ""
    key_required = False
    model_optional = True


# ---------------------------------------------------------------------------
# On this device: llama.cpp in a container the plugin runs itself


class LocalProvider(LlamaCppProvider):
    """A vision model on the handheld, served by a container from local_llm.

    Same wire format as llama.cpp, on 127.0.0.1. Before each request it makes
    sure the container is up, starting it when needed.
    """

    name = "On-device model"

    def model(self) -> str:
        # llama-server answers with the one model it loaded.
        return ""

    def build(self, system: str, messages: List[Dict[str, Any]]) -> Dict[str, Any]:
        port = int(self.config.get("port", 8181))
        self.config = dict(self.config, base_url=f"http://127.0.0.1:{port}")
        return super().build(system, messages)

    def complete(self, system: str, messages: List[Dict[str, Any]]) -> Reply:
        local_llm.manager().ensure_ready(
            self.config.get("model", local_llm.DEFAULT_MODEL),
            int(self.config.get("port", 8181)),
            image=self.config.get("image", local_llm.DEFAULT_IMAGE),
            context=int(self.config.get("context", 8192)),
        )
        reply = super().complete(system, messages)
        reply.model = local_llm.find_model(
            self.config.get("model", local_llm.DEFAULT_MODEL)
        ).label
        return reply


# ---------------------------------------------------------------------------
# Ollama


class OllamaProvider(Provider):
    name = "Ollama"

    def build(self, system: str, messages: List[Dict[str, Any]]) -> Dict[str, Any]:
        base_url = self.config.get("base_url") or ""
        if not base_url:
            raise ConfigError(
                "No Ollama server URL set. Add one in the plugin's Settings section."
            )

        wire: List[Dict[str, Any]] = [{"role": "system", "content": system}]
        wire += [self._message(m) for m in messages]

        headers: Dict[str, str] = {}
        api_key = self.config.get("api_key")
        if api_key:
            # Only needed when Ollama sits behind an authenticating proxy.
            headers["authorization"] = f"Bearer {api_key}"

        return {
            "url": join_url(base_url, "/api/chat"),
            "headers": headers,
            "payload": {
                "model": self.model(),
                "messages": wire,
                "stream": False,
                "options": {"num_predict": int(self.config.get("max_tokens", 1024))},
            },
        }

    @staticmethod
    def _message(message: Dict[str, Any]) -> Dict[str, Any]:
        wire: Dict[str, Any] = {
            "role": message["role"],
            "content": message.get("text", ""),
        }
        image = message.get("image")
        if image:
            # Ollama takes bare base64 -- no data: URL wrapper, no media type.
            wire["images"] = [image["data"]]
        return wire

    def parse(self, body: Any) -> Reply:
        message = body.get("message") or {}
        text = (message.get("content") or "").strip()
        if not text and body.get("error"):
            raise ProviderError("Ollama returned an error.", detail=str(body["error"])[:400])
        return Reply(
            text=text,
            model=body.get("model", ""),
            provider=self.name,
            stop_reason=body.get("done_reason", "") or "",
            usage={
                "input_tokens": body.get("prompt_eval_count", 0),
                "output_tokens": body.get("eval_count", 0),
            },
        )


PROVIDERS = {
    "anthropic": AnthropicProvider,
    "openai": OpenAIProvider,
    "llamacpp": LlamaCppProvider,
    "local": LocalProvider,
    "ollama": OllamaProvider,
}


def build_provider(config: Dict[str, Any], timeout: float = 90.0) -> Provider:
    name = config.get("provider", "anthropic")
    if name == "claudecode":
        # Imported here: claude_code builds on this module.
        from .claude_code import ClaudeCodeProvider

        return ClaudeCodeProvider(config, timeout=timeout)
    cls = PROVIDERS.get(name)
    if cls is None:
        raise ConfigError(f"Unknown provider {name!r}.")
    return cls(config, timeout=timeout)
