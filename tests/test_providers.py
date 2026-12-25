"""Provider adapters.

These tests never hit the network: `build()` and `parse()` are pure, and the
few tests that exercise `complete()` monkeypatch the transport.
"""

import pytest

from decky_llm import providers
from decky_llm.errors import ConfigError, ProviderError, RefusalError
from decky_llm.providers import (
    AnthropicProvider,
    LlamaCppProvider,
    OllamaProvider,
    OpenAIProvider,
    build_provider,
)

IMAGE = {"media_type": "image/jpeg", "data": "QkFTRTY0"}


def user(text="What is this?", image=None):
    return [{"role": "user", "text": text, "image": image}]


class TestAnthropicRequest:
    def make(self, **overrides):
        config = {
            "api_key": "sk-ant-test",
            "base_url": "https://api.anthropic.com",
            "model": "claude-opus-5-5",
            "max_tokens": 4096,
            "thinking": False,
            "effort": "low",
            "server_side_fallbacks": True,
        }
        config.update(overrides)
        return AnthropicProvider(config).build("SYSTEM", user(image=IMAGE))

    def test_endpoint_and_auth_headers(self):
        request = self.make()
        assert request["url"] == "https://api.anthropic.com/v1/messages"
        assert request["headers"]["x-api-key"] == "sk-ant-test"
        assert request["headers"]["anthropic-version"] == "2023-06-01"

    def test_base_url_trailing_slash_does_not_double_up(self):
        request = self.make(base_url="https://proxy.example.com/")
        assert request["url"] == "https://proxy.example.com/v1/messages"

    def test_image_block_precedes_text(self):
        content = self.make()["payload"]["messages"][0]["content"]
        assert content[0]["type"] == "image"
        assert content[0]["source"] == {
            "type": "base64",
            "media_type": "image/jpeg",
            "data": "QkFTRTY0",
        }
        assert content[1]["type"] == "text"

    def test_text_only_turn_has_no_image_block(self):
        request = AnthropicProvider({"api_key": "k", "model": "claude-opus-5-5"}).build("SYSTEM", user())
        content = request["payload"]["messages"][0]["content"]
        assert [block["type"] for block in content] == ["text"]

    def test_never_sends_sampling_parameters(self):
        # The 4.7+ family rejects temperature / top_p / top_k with a 400.
        payload = self.make()["payload"]
        assert "temperature" not in payload
        assert "top_p" not in payload
        assert "top_k" not in payload

    def test_thinking_off_omits_the_field_rather_than_disabling(self):
        # Claude Opus 5.5 answers `{"type": "disabled"}` with a 400 at every
        # effort level, so "off" must mean "leave it out".
        assert "thinking" not in self.make()["payload"]

    def test_never_sends_disabled_thinking_at_any_effort(self):
        for effort in ("low", "medium", "high", "xhigh", "max"):
            for thinking in (False, True):
                payload = self.make(thinking=thinking, effort=effort)["payload"]
                assert payload.get("thinking", {}).get("type") != "disabled"

    def test_effort_defaults_to_low(self):
        request = AnthropicProvider({"api_key": "k", "model": "claude-opus-5-5"}).build(
            "SYSTEM", user()
        )
        assert request["payload"]["output_config"] == {"effort": "low"}

    def test_a_level_with_no_model_is_a_readable_config_error(self):
        with pytest.raises(ConfigError, match="Fast level"):
            AnthropicProvider({"api_key": "k", "model": "", "tier": "fast"}).build(
                "SYSTEM", user()
            )

    def test_haiku_gets_no_fallback_request(self):
        # Claude Haiku has no server-side fallback; asking for one would only
        # earn a 400 and a retry.
        request = self.make(model="claude-haiku-5-5", server_side_fallbacks=True)
        assert "fallbacks" not in request["payload"]
        assert "anthropic-beta" not in request["headers"]

    @pytest.mark.parametrize("model", ["claude-sonnet-5-5", "claude-opus-5-5"])
    def test_sonnet_and_opus_keep_the_fallback(self, model):
        request = self.make(model=model, server_side_fallbacks=True)
        assert request["payload"]["fallbacks"] == "default"

    def test_thinking_on_uses_adaptive(self):
        assert self.make(thinking=True)["payload"]["thinking"] == {"type": "adaptive"}

    def test_effort_lives_inside_output_config(self):
        payload = self.make(effort="high")["payload"]
        assert payload["output_config"] == {"effort": "high"}
        assert "effort" not in payload

    def test_fallbacks_carry_their_beta_header(self):
        request = self.make(server_side_fallbacks=True)
        assert request["payload"]["fallbacks"] == "default"
        assert request["headers"]["anthropic-beta"] == "server-side-fallback-2026-07-01"

    def test_fallbacks_can_be_turned_off_entirely(self):
        request = self.make(server_side_fallbacks=False)
        assert "fallbacks" not in request["payload"]
        assert "anthropic-beta" not in request["headers"]

    def test_missing_key_is_a_config_error_not_a_request(self, monkeypatch):
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        with pytest.raises(ConfigError, match="No Anthropic API key"):
            AnthropicProvider({"api_key": ""}).build("SYSTEM", user())


class TestAnthropicResponse:
    def test_joins_text_blocks(self):
        reply = AnthropicProvider({}).parse(
            {
                "model": "claude-opus-5-5",
                "stop_reason": "end_turn",
                "content": [
                    {"type": "text", "text": "That is "},
                    {"type": "text", "text": "Malenia."},
                ],
                "usage": {"input_tokens": 900, "output_tokens": 12},
            }
        )
        assert reply.text == "That is Malenia."
        assert reply.model == "claude-opus-5-5"
        assert reply.usage["output_tokens"] == 12

    def test_ignores_non_text_blocks(self):
        reply = AnthropicProvider({}).parse(
            {
                "content": [
                    {"type": "thinking", "thinking": ""},
                    {"type": "text", "text": "Answer."},
                ]
            }
        )
        assert reply.text == "Answer."

    def test_thinking_that_eats_the_whole_budget_is_a_readable_error(self):
        # Thinking counts toward max_tokens; if it uses all of it there is no
        # text block at all, and a blank reply would look like a bug.
        with pytest.raises(ProviderError, match="ran out of tokens"):
            AnthropicProvider({}).parse(
                {
                    "stop_reason": "max_tokens",
                    "content": [{"type": "thinking", "thinking": ""}],
                }
            )

    def test_truncated_reply_with_some_text_is_still_returned(self):
        reply = AnthropicProvider({}).parse(
            {
                "stop_reason": "max_tokens",
                "content": [{"type": "text", "text": "Partial answ"}],
            }
        )
        assert reply.text == "Partial answ"
        assert reply.stop_reason == "max_tokens"

    def test_refusal_raises_before_content_is_read(self):
        # On a refusal `content` is empty, so anything that indexed it would
        # blow up with an IndexError instead of a useful message.
        with pytest.raises(RefusalError) as excinfo:
            AnthropicProvider({}).parse(
                {
                    "stop_reason": "refusal",
                    "content": [],
                    "stop_details": {"category": "cyber", "explanation": "nope"},
                }
            )
        assert "cyber" in excinfo.value.message


class TestOpenAI:
    def make(self, **overrides):
        config = {"api_key": "sk-openai-test", "model": "gpt-4o", "max_tokens": 1024}
        config.update(overrides)
        return OpenAIProvider(config).build("SYSTEM", user(image=IMAGE))

    def test_endpoint_and_bearer_auth(self):
        request = self.make()
        assert request["url"] == "https://api.openai.com/v1/chat/completions"
        assert request["headers"]["authorization"] == "Bearer sk-openai-test"

    def test_system_prompt_becomes_the_first_message(self):
        messages = self.make()["payload"]["messages"]
        assert messages[0] == {"role": "system", "content": "SYSTEM"}

    def test_image_is_a_data_url(self):
        content = self.make()["payload"]["messages"][1]["content"]
        image = next(part for part in content if part["type"] == "image_url")
        assert image["image_url"]["url"] == "data:image/jpeg;base64,QkFTRTY0"

    def test_text_only_turn_uses_a_plain_string(self):
        request = OpenAIProvider({"api_key": "k", "model": "gpt-5-mini"}).build("SYSTEM", user("hi"))
        assert request["payload"]["messages"][1]["content"] == "hi"

    def test_parses_the_first_choice(self):
        reply = OpenAIProvider({}).parse(
            {
                "model": "gpt-4o",
                "choices": [
                    {"message": {"content": " Hello. "}, "finish_reason": "stop"}
                ],
                "usage": {"prompt_tokens": 5},
            }
        )
        assert reply.text == "Hello."
        assert reply.stop_reason == "stop"

    def test_empty_choices_is_an_error_not_an_empty_answer(self):
        with pytest.raises(ProviderError):
            OpenAIProvider({}).parse({"choices": []})


class TestLlamaCpp:
    def make(self, **overrides):
        config = {"base_url": "http://192.168.1.20:8080", "model": ""}
        config.update(overrides)
        return LlamaCppProvider(config).build("SYSTEM", user(image=IMAGE))

    def test_speaks_openai_chat_completions(self):
        request = self.make()
        assert request["url"] == "http://192.168.1.20:8080/v1/chat/completions"
        content = request["payload"]["messages"][1]["content"]
        assert content[1]["image_url"]["url"] == "data:image/jpeg;base64,QkFTRTY0"

    def test_needs_no_key_and_sends_none(self, monkeypatch):
        monkeypatch.setenv("OPENAI_API_KEY", "sk-should-not-leak")
        request = self.make()
        assert "authorization" not in request["headers"]

    def test_a_key_is_sent_when_set(self):
        request = self.make(api_key="local-secret")
        assert request["headers"]["authorization"] == "Bearer local-secret"

    def test_model_is_optional(self):
        assert "model" not in self.make()["payload"]
        assert self.make(model="qwen-vl")["payload"]["model"] == "qwen-vl"

    def test_needs_a_server_url(self):
        with pytest.raises(ConfigError, match="server URL"):
            self.make(base_url="")

    def test_is_registered(self):
        assert isinstance(build_provider({"provider": "llamacpp"}), LlamaCppProvider)


class TestOllama:
    def make(self, **overrides):
        config = {"base_url": "http://localhost:11434", "model": "llama3.2-vision"}
        config.update(overrides)
        return OllamaProvider(config).build("SYSTEM", user(image=IMAGE))

    def test_endpoint(self):
        assert self.make()["url"] == "http://localhost:11434/api/chat"

    def test_images_are_bare_base64_not_data_urls(self):
        message = self.make()["payload"]["messages"][1]
        assert message["images"] == ["QkFTRTY0"]
        assert "data:" not in message["images"][0]

    def test_streaming_is_off_because_the_transport_is_not_streaming(self):
        assert self.make()["payload"]["stream"] is False

    def test_no_auth_header_by_default(self):
        assert self.make()["headers"] == {}

    def test_api_key_is_used_when_behind_a_proxy(self):
        assert self.make(api_key="token")["headers"]["authorization"] == "Bearer token"

    def test_missing_url_is_a_config_error(self):
        with pytest.raises(ConfigError, match="No Ollama server URL"):
            OllamaProvider({"base_url": ""}).build("SYSTEM", user())

    def test_parses_the_message_content(self):
        reply = OllamaProvider({}).parse(
            {
                "model": "llama3.2-vision",
                "message": {"content": "A dragon."},
                "prompt_eval_count": 100,
                "eval_count": 8,
            }
        )
        assert reply.text == "A dragon."
        assert reply.usage == {"input_tokens": 100, "output_tokens": 8}

    def test_error_body_raises(self):
        with pytest.raises(ProviderError, match="Ollama returned an error"):
            OllamaProvider({}).parse({"error": "model not found"})


class TestErrorMapping:
    @pytest.mark.parametrize(
        "status,fragment,retryable",
        [
            (401, "not accepted", False),
            (404, "does not exist", False),
            (413, "too large", False),
            (429, "rate limiting", True),
            (529, "overloaded", True),
        ],
    )
    def test_status_becomes_actionable_advice(self, status, fragment, retryable):
        error = providers._http_error(status, {}, "Anthropic")
        assert fragment in error.message
        assert error.retryable is retryable
        assert error.status == status

    def test_provider_message_is_kept_as_detail(self):
        error = providers._http_error(
            400, {"error": {"message": "max_tokens: must be > 0"}}, "Anthropic"
        )
        assert error.detail == "max_tokens: must be > 0"


class TestCompleteRetries:
    """`complete()` papers over two known upstream quirks. Both are tested by
    recording the calls a fake transport receives."""

    def test_anthropic_retries_once_without_the_fallback_beta(self, monkeypatch):
        calls = []

        def fake_post(url, payload, headers, timeout=90.0, context=None):
            calls.append((dict(payload), dict(headers)))
            if len(calls) == 1:
                return 400, {"error": {"message": "unsupported beta: fallbacks"}}
            return 200, {"content": [{"type": "text", "text": "ok"}]}

        monkeypatch.setattr(providers, "post_json", fake_post)

        reply = AnthropicProvider(
            {"api_key": "k", "model": "claude-opus-5-5", "server_side_fallbacks": True}
        ).complete("SYSTEM", user())

        assert reply.text == "ok"
        assert len(calls) == 2
        assert "fallbacks" in calls[0][0]
        assert "fallbacks" not in calls[1][0], "the retry must drop the parameter"
        assert "anthropic-beta" not in calls[1][1], "and its header"

    def test_anthropic_does_not_retry_unrelated_400s(self, monkeypatch):
        calls = []

        def fake_post(url, payload, headers, timeout=90.0, context=None):
            calls.append(payload)
            return 400, {"error": {"message": "model: not found"}}

        monkeypatch.setattr(providers, "post_json", fake_post)

        with pytest.raises(ProviderError):
            AnthropicProvider({"api_key": "k", "model": "claude-opus-5-5"}).complete(
                "SYSTEM", user()
            )
        assert len(calls) == 1

    def test_openai_switches_to_max_completion_tokens_when_told_to(self, monkeypatch):
        calls = []

        def fake_post(url, payload, headers, timeout=90.0, context=None):
            calls.append(dict(payload))
            if len(calls) == 1:
                return 400, {
                    "error": {
                        "message": "Unsupported parameter 'max_tokens'; use "
                        "'max_completion_tokens' instead."
                    }
                }
            return 200, {"choices": [{"message": {"content": "ok"}}]}

        monkeypatch.setattr(providers, "post_json", fake_post)

        reply = OpenAIProvider({"api_key": "k", "model": "gpt-5-mini"}).complete(
            "SYSTEM", user()
        )

        assert reply.text == "ok"
        assert calls[1]["max_completion_tokens"] == 1024
        assert "max_tokens" not in calls[1]


class TestBuildProvider:
    @pytest.mark.parametrize(
        "name,cls",
        [
            ("anthropic", AnthropicProvider),
            ("openai", OpenAIProvider),
            ("ollama", OllamaProvider),
        ],
    )
    def test_dispatch(self, name, cls):
        assert isinstance(build_provider({"provider": name}), cls)

    def test_unknown_provider(self):
        with pytest.raises(ConfigError):
            build_provider({"provider": "gemini"})


class TestGuideLookups:
    """Claude's server-side web search / web fetch, limited to guide sites."""

    GUIDES = {
        "enabled": True,
        "sites": ["ign.com", "fandom.com"],
        "only_these_sites": False,
        "max_searches": 3,
        "max_fetches": 2,
    }
    BASE = {"api_key": "k", "model": "claude-haiku-5-5", "guides": GUIDES}

    def build(self, guides=None, **overrides):
        config = dict(self.BASE, guides=dict(self.GUIDES, **(guides or {})), **overrides)
        return AnthropicProvider(config).build("SYSTEM", user())

    def test_both_tools_with_caps_and_no_restriction_by_default(self):
        # The sites are a stated preference: the best walkthrough is often
        # on a site that isn't listed (on the device it was allthings.how).
        tools = {t["name"]: t for t in self.build()["payload"]["tools"]}
        assert tools["web_search"]["type"] == "web_search_20260318"
        assert tools["web_fetch"]["type"] == "web_fetch_20260318"
        assert "allowed_domains" not in tools["web_search"]
        assert "allowed_domains" not in tools["web_fetch"]
        assert tools["web_search"]["max_uses"] == 3
        assert tools["web_fetch"]["max_uses"] == 2
        assert tools["web_fetch"]["max_content_tokens"] == providers.GUIDE_PAGE_TOKENS
        assert tools["web_fetch"]["citations"] == {"enabled": True}

    def test_only_these_sites_restricts_both_tools(self):
        tools = self.build(guides={"only_these_sites": True})["payload"]["tools"]
        assert tools[0]["allowed_domains"] == ["ign.com", "fandom.com"]
        assert tools[1]["allowed_domains"] == ["ign.com", "fandom.com"]

    def test_off_means_no_tools(self):
        assert "tools" not in self.build(guides={"enabled": False})["payload"]

    def test_a_games_guide_site_is_added_unless_covered(self):
        only = {"only_these_sites": True}
        tools = self.build(guides=only, guide_extra_domain="game8.co")["payload"]["tools"]
        assert tools[0]["allowed_domains"] == ["ign.com", "fandom.com", "game8.co"]
        covered = self.build(guides=only, guide_extra_domain="control.fandom.com")["payload"]["tools"]
        assert covered[0]["allowed_domains"] == ["ign.com", "fandom.com"]

    def test_a_paused_turn_is_resumed_with_its_content_and_container(self, monkeypatch):
        calls = []
        paused_content = [
            {"type": "text", "text": "Checking the guide. "},
            {"type": "server_tool_use", "id": "srv_1", "name": "web_search", "input": {"query": "x"}},
        ]
        responses = [
            (200, {"stop_reason": "pause_turn", "content": paused_content, "container": {"id": "ctr_9"}}),
            (200, {
                "stop_reason": "end_turn",
                "model": "claude-haiku-5-5",
                "content": [
                    {"type": "web_fetch_tool_result", "content": {
                        "type": "web_fetch_result",
                        "url": "https://www.ign.com/wikis/control-resonant/Theater",
                        "content": {"type": "document", "title": "Theater - Control Resonant Wiki"},
                    }},
                    {"type": "text", "text": "Go to the projection booth.",
                     "citations": [{"type": "char_location", "document_title": "x"}]},
                ],
            }),
        ]

        def fake_post(url, payload, headers, timeout=90.0, context=None):
            calls.append({"messages": list(payload["messages"]), "container": payload.get("container")})
            return responses[len(calls) - 1]

        monkeypatch.setattr(providers, "post_json", fake_post)
        reply = AnthropicProvider(dict(self.BASE)).complete("SYSTEM", user())

        assert len(calls) == 2
        resumed = calls[1]["messages"]
        assert resumed[-1] == {"role": "assistant", "content": paused_content}, (
            "paused content goes back unchanged, with no extra user message"
        )
        assert calls[1]["container"] == "ctr_9"
        assert reply.text == "Checking the guide. Go to the projection booth."
        assert reply.sources == [
            {"url": "https://www.ign.com/wikis/control-resonant/Theater",
             "title": "Theater - Control Resonant Wiki"}
        ]

    def test_resumes_are_capped(self, monkeypatch):
        calls = []

        def fake_post(url, payload, headers, timeout=90.0, context=None):
            calls.append(1)
            return 200, {"stop_reason": "pause_turn", "content": [{"type": "text", "text": "."}]}

        monkeypatch.setattr(providers, "post_json", fake_post)
        AnthropicProvider(dict(self.BASE)).complete("SYSTEM", user())
        assert len(calls) == 1 + providers.MAX_PAUSE_RESUMES

    def test_cited_search_results_become_sources(self):
        reply = AnthropicProvider({}).parse({
            "stop_reason": "end_turn",
            "content": [
                {"type": "text", "text": "Use the fire weapon.", "citations": [
                    {"type": "web_search_result_location", "url": "https://control.fandom.com/wiki/Boss",
                     "title": "Boss | Control Wiki"},
                    {"type": "web_search_result_location", "url": "https://control.fandom.com/wiki/Boss",
                     "title": "duplicate"},
                ]},
            ],
        })
        assert reply.text == "Use the fire weapon."
        assert reply.sources == [{"url": "https://control.fandom.com/wiki/Boss", "title": "Boss | Control Wiki"}]
