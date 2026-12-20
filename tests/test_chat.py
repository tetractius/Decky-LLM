"""Conversation state.

The provider is always faked here -- these tests are about which turns get
kept, which get resent, and what the frontend is allowed to see.
"""

import pytest

from decky_llm import chat as chat_mod
from decky_llm.chat import ChatSession
from decky_llm.errors import ConfigError, ProviderError
from decky_llm.providers import Reply
from decky_llm.settings import Settings

IMAGE = {"media_type": "image/jpeg", "data": "QkFTRTY0"}


class FakeProvider:
    """Records what it was asked to send and replies with a canned answer."""

    def __init__(self, reply="Answer.", error=None):
        self.reply = reply
        self.error = error
        self.calls = []

    def complete(self, system, messages):
        self.calls.append({"system": system, "messages": messages})
        if self.error:
            raise self.error
        return Reply(text=self.reply, model="fake-1", provider="Fake")


@pytest.fixture
def session(tmp_path):
    settings = Settings(str(tmp_path / "settings"))
    settings.load()
    return ChatSession(settings, str(tmp_path / "runtime"))


@pytest.fixture
def use_provider(monkeypatch):
    def install(provider):
        monkeypatch.setattr(chat_mod, "build_provider", lambda *a, **k: provider)
        return provider

    return install


class TestAsk:
    def test_records_both_sides_of_the_exchange(self, session, use_provider):
        use_provider(FakeProvider("It is a dragon."))

        result = session.ask("What is this?")

        assert result["reply"] == "It is a dragon."
        assert [turn.role for turn in session.turns] == ["user", "assistant"]
        assert session.turns[1].text == "It is a dragon."

    def test_blank_question_is_rejected_before_any_request(self, session, use_provider):
        provider = use_provider(FakeProvider())
        with pytest.raises(ConfigError):
            session.ask("   ")
        assert provider.calls == []

    def test_a_failed_request_does_not_leave_a_dangling_user_turn(
        self, session, use_provider
    ):
        # Otherwise retrying after a rate limit would duplicate the question.
        use_provider(FakeProvider(error=ProviderError("rate limited")))

        with pytest.raises(ProviderError):
            session.ask("What is this?")

        assert session.turns == []

    def test_a_missing_api_key_leaves_the_transcript_untouched(
        self, session, monkeypatch
    ):
        # The provider is constructed before the turn is appended, so a config
        # error cannot leave a question sitting in the history with no answer.
        def boom(*args, **kwargs):
            raise ConfigError("No Anthropic API key set.")

        monkeypatch.setattr(chat_mod, "build_provider", boom)

        with pytest.raises(ConfigError):
            session.ask("What is this?")

        assert session.turns == []

    def test_system_prompt_is_passed_through(self, session, use_provider):
        provider = use_provider(FakeProvider())
        session.settings.update({"system_prompt": "BE BRIEF"})

        session.ask("hi")

        assert provider.calls[0]["system"] == "BE BRIEF"


class TestScreenshotAttachment:
    def _attach(self, session):
        session._image = IMAGE
        session.screenshot_path = "/tmp/frame.jpg"

    def test_image_rides_along_with_the_first_question(self, session, use_provider):
        provider = use_provider(FakeProvider())
        self._attach(session)

        session.ask("What is this?")

        assert provider.calls[0]["messages"][0]["image"] == IMAGE

    def test_follow_ups_do_not_resend_the_image_by_default(self, session, use_provider):
        provider = use_provider(FakeProvider())
        self._attach(session)

        session.ask("What is this?")
        session.ask("And how do I beat it?")

        sent = provider.calls[1]["messages"]
        with_image = [m for m in sent if m["image"]]
        assert len(with_image) == 1, "the original turn carries it, once"
        assert sent[-1]["image"] is None

    def test_resending_can_be_turned_on(self, session, use_provider):
        provider = use_provider(FakeProvider())
        session.settings.update({"resend_image_each_turn": True})
        self._attach(session)

        session.ask("What is this?")
        session.ask("And now?")

        assert provider.calls[1]["messages"][-1]["image"] == IMAGE

    def test_asking_without_a_screenshot_is_allowed(self, session, use_provider):
        provider = use_provider(FakeProvider())
        session.ask("Any general tips for this game?")
        assert provider.calls[0]["messages"][0]["image"] is None


    def test_a_new_capture_mid_conversation_goes_with_the_next_question(
        self, session, use_provider
    ):
        # Regression: "Capture again" used to be ignored once any earlier turn
        # carried an image, so Claude kept answering about the old frame.
        provider = use_provider(FakeProvider())
        self._attach(session)
        session.ask("What is this?")

        newer = {"media_type": "image/jpeg", "data": "TkVXRVI="}
        session._image = newer
        session._image_sent = False  # what take_screenshot() does
        session.ask("And this one?")

        assert provider.calls[1]["messages"][-1]["image"] == newer

    def test_a_new_capture_is_sent_once_not_on_every_follow_up(
        self, session, use_provider
    ):
        provider = use_provider(FakeProvider())
        self._attach(session)
        session.ask("What is this?")
        session.ask("Anything else?")
        assert provider.calls[1]["messages"][-1]["image"] is None

    def test_a_failed_request_keeps_the_screenshot_unsent(self, session, use_provider):
        use_provider(FakeProvider(error=ProviderError("Overloaded.")))
        self._attach(session)
        with pytest.raises(ProviderError):
            session.ask("What is this?")

        provider = use_provider(FakeProvider())
        session.ask("What is this?")
        assert provider.calls[0]["messages"][-1]["image"] == IMAGE


class TestCaptureAndAsk:
    def _fake_capture(self, session, monkeypatch, calls):
        def take():
            calls.append("capture")
            session._image = IMAGE
            session._image_sent = False
            return {"strategy": "fake", "sizeBytes": 10, "preview": None}

        monkeypatch.setattr(session, "take_screenshot", take)

    def test_captures_then_asks_with_the_fresh_frame(
        self, session, use_provider, monkeypatch
    ):
        provider = use_provider(FakeProvider("A dragon."))
        calls = []
        self._fake_capture(session, monkeypatch, calls)

        result = session.capture_and_ask("What am I looking at?")

        assert calls == ["capture"]
        assert provider.calls[0]["messages"][-1]["image"] == IMAGE
        assert result["reply"] == "A dragon."
        assert result["screenshot"]["strategy"] == "fake"

    def test_blank_question_costs_no_capture(self, session, use_provider, monkeypatch):
        use_provider(FakeProvider())
        calls = []
        self._fake_capture(session, monkeypatch, calls)
        with pytest.raises(ConfigError):
            session.capture_and_ask("   ")
        assert calls == []

    def test_a_failed_capture_asks_nothing(self, session, use_provider, monkeypatch):
        provider = use_provider(FakeProvider())

        def broken():
            raise ConfigError("No capture method worked.")

        monkeypatch.setattr(session, "take_screenshot", broken)
        with pytest.raises(ConfigError, match="capture"):
            session.capture_and_ask("What am I looking at?")
        assert provider.calls == []
        assert session.turns == []


class TestModelLevels:
    @pytest.fixture
    def capture_config(self, monkeypatch):
        seen = []

        def fake_build(config, timeout=90.0):
            seen.append(config)
            return FakeProvider()

        monkeypatch.setattr(chat_mod, "build_provider", fake_build)
        return seen

    def test_typed_questions_use_the_chat_level(self, session, capture_config):
        session.ask("Hard question")
        assert capture_config[0]["model"] == "claude-opus-5-5"

    def test_a_quick_question_brings_its_own_level(
        self, session, capture_config, monkeypatch
    ):
        monkeypatch.setattr(session, "take_screenshot", lambda: {"strategy": "fake"})
        result = session.capture_and_ask("What am I looking at?", "fast")
        assert capture_config[0]["model"] == "claude-haiku-5-5"
        assert result["tier"] == "fast"

    def test_the_transcript_names_the_model_that_answered(self, session, use_provider):
        use_provider(FakeProvider("Hi."))
        session.ask("Hello?")
        assert session.history()[1]["model"] == "fake-1"
        assert session.history()[0]["model"] == ""


class TestOneQuestionAtATime:
    def test_a_second_question_while_one_is_in_flight_is_refused(
        self, session, use_provider
    ):
        seen = {}

        class Reentrant(FakeProvider):
            def complete(inner, system, messages):
                seen["pending"] = session.pending
                with pytest.raises(ConfigError, match="Still answering"):
                    session.ask("Me too?")
                return super().complete(system, messages)

        provider = use_provider(Reentrant())
        session.ask("First?")

        assert seen["pending"] == "First?"
        assert len(provider.calls) == 1
        assert [turn.text for turn in session.turns] == ["First?", "Answer."]

    def test_pending_clears_after_success_and_failure(self, session, use_provider):
        use_provider(FakeProvider())
        session.ask("One?")
        assert session.pending is None

        use_provider(FakeProvider(error=ProviderError("Nope.")))
        with pytest.raises(ProviderError):
            session.ask("Two?")
        assert session.pending is None
        # And the lock was released, so the next question goes through.
        use_provider(FakeProvider())
        session.ask("Three?")


class TestHistoryWindow:
    def test_only_the_recent_window_is_resent(self, session, use_provider):
        provider = use_provider(FakeProvider())
        session.settings.update({"history_limit": 4})

        for i in range(5):
            session.ask(f"question {i}")

        # 4 turns of window, plus the freshly appended user turn.
        assert len(provider.calls[-1]["messages"]) <= 5

    def test_the_screenshot_turn_survives_falling_out_of_the_window(
        self, session, use_provider
    ):
        # Losing the image silently would make later answers subtly wrong,
        # which is worse than sending one extra message.
        provider = use_provider(FakeProvider())
        session.settings.update({"history_limit": 2})
        session._image = IMAGE

        for i in range(4):
            session.ask(f"question {i}")

        sent = provider.calls[-1]["messages"]
        assert any(m["image"] == IMAGE for m in sent)

    def test_the_latest_screenshot_is_the_one_kept(self, session, use_provider):
        provider = use_provider(FakeProvider())
        session.settings.update({"history_limit": 2})
        session._image = IMAGE
        session.ask("question 0")
        newer = {"media_type": "image/jpeg", "data": "TkVXRVI="}
        session._image, session._image_sent = newer, False
        for i in range(1, 4):
            session.ask(f"question {i}")

        sent = provider.calls[-1]["messages"]
        assert any(m["image"] == newer for m in sent)
        assert not any(m["image"] == IMAGE for m in sent)


class TestPreview:
    """The preview is a convenience, never a reason to flood the websocket."""

    def test_no_converter_means_no_preview(self, session, monkeypatch, tmp_path):
        monkeypatch.setattr(chat_mod.capture_mod, "_converter", lambda: None)
        frame = tmp_path / "frame.jpg"
        frame.write_bytes(b"x" * 100)

        assert session._preview_data_url(str(frame)) is None

    def test_an_oversized_thumbnail_is_dropped(self, session, monkeypatch, tmp_path):
        # This is what a failed conversion looks like: postprocess() falls back
        # to copying the original, which is far too big to inline.
        monkeypatch.setattr(chat_mod.capture_mod, "_converter", lambda: ["magick"])
        big = tmp_path / "preview.jpg"
        big.write_bytes(b"x" * (chat_mod.PREVIEW_MAX_BYTES + 1))
        monkeypatch.setattr(
            chat_mod.capture_mod, "postprocess", lambda *a, **k: str(big)
        )

        assert session._preview_data_url(str(big)) is None

    def test_a_small_thumbnail_becomes_a_data_url(self, session, monkeypatch, tmp_path):
        monkeypatch.setattr(chat_mod.capture_mod, "_converter", lambda: ["magick"])
        small = tmp_path / "preview.jpg"
        small.write_bytes(b"jpegbytes")
        monkeypatch.setattr(
            chat_mod.capture_mod, "postprocess", lambda *a, **k: str(small)
        )

        url = session._preview_data_url(str(small))

        assert url is not None
        assert url.startswith("data:image/jpeg;base64,")


class TestFrontendView:
    def test_history_never_exposes_base64(self, session, use_provider):
        import json

        use_provider(FakeProvider())
        session._image = IMAGE

        session.ask("What is this?")
        blob = json.dumps(session.history())

        assert "QkFTRTY0" not in blob
        assert session.history()[0]["hasImage"] is True
        assert session.history()[1]["hasImage"] is False

    def test_reset_clears_everything(self, session, use_provider):
        use_provider(FakeProvider())
        session._image = IMAGE
        session.screenshot_path = "/tmp/frame.jpg"
        session.ask("hi")

        session.reset()

        assert session.history() == []
        assert session.screenshot_path is None
        assert session._image is None
