"""The context block sent with each question: game, playtime, device, OS.

Regression for generic answers seen on a ROG Ally X: with only a screenshot,
Haiku described the picture ("a dim, empty theater") instead of the game's
quest on screen.
"""

import pytest

from decky_llm import chat as chat_mod
from decky_llm import context as ctx
from decky_llm.chat import ChatSession
from decky_llm.providers import Reply
from decky_llm.settings import DEFAULT_SYSTEM_PROMPT, PREVIOUS_DEFAULT_SYSTEM_PROMPTS, Settings


def write_dmi(tmp_path, vendor, product):
    dmi = tmp_path / "dmi"
    dmi.mkdir()
    (dmi / "sys_vendor").write_text(vendor + "\n")
    (dmi / "product_name").write_text(product + "\n")
    return str(dmi)


class TestDevice:
    def test_rog_ally_x_reads_as_people_say_it(self, tmp_path):
        dmi = write_dmi(tmp_path, "ASUSTeK COMPUTER INC.", "ROG Ally X RC72LA RC72LA_RC72LA")
        assert ctx.device_name.__wrapped__(dmi) == "ASUS ROG Ally X RC72LA"

    @pytest.mark.parametrize(
        "product,expected",
        [("Jupiter", "Valve Steam Deck (LCD)"), ("Galileo", "Valve Steam Deck OLED")],
    )
    def test_steam_deck_codenames_are_named(self, tmp_path, product, expected):
        assert ctx.device_name.__wrapped__(write_dmi(tmp_path, "Valve", product)) == expected

    def test_missing_firmware_info_is_not_an_error(self, tmp_path):
        assert ctx.device_name.__wrapped__(str(tmp_path / "nope")) == "unknown device"


class TestOs:
    def test_pretty_name_wins(self, tmp_path):
        release = tmp_path / "os-release"
        release.write_text('NAME="Bazzite"\nVERSION_ID=43\nPRETTY_NAME="Bazzite 43 (FROM Fedora Kinoite)"\n')
        assert ctx.os_name.__wrapped__(str(release)) == "Bazzite 43 (FROM Fedora Kinoite)"

    def test_falls_back_to_name_and_version(self, tmp_path):
        release = tmp_path / "os-release"
        release.write_text('NAME="SteamOS"\nVERSION_ID=3.8\n')
        assert ctx.os_name.__wrapped__(str(release)) == "SteamOS 3.8"


class TestDescribe:
    @pytest.fixture(autouse=True)
    def fixed_device(self, monkeypatch):
        monkeypatch.setattr(ctx, "device_name", lambda: "ASUS ROG Ally X RC72LA")
        monkeypatch.setattr(ctx, "os_name", lambda: "Bazzite 43")

    def test_a_steam_game_with_playtime(self):
        block = ctx.describe(
            {"name": "Destiny 2", "appid": 1085660, "playtimeMinutes": 4830, "steam": True},
            "Game Mode",
        )
        assert block.splitlines() == [
            "[Context from the plugin, not typed by the player]",
            "Game: Destiny 2 (Steam app 1085660)",
            "Player's total playtime in this game: 80 h",
            "Device: ASUS ROG Ally X RC72LA, Bazzite 43, Game Mode",
        ]

    def test_short_playtime_is_in_minutes(self):
        assert "12 min" in ctx.describe({"name": "Hades", "playtimeMinutes": 12})

    def test_a_non_steam_game(self):
        assert "Game: Celeste (non-Steam game)" in ctx.describe(
            {"name": "Celeste", "appid": 3141592653, "steam": False}
        )

    def test_no_game_says_so(self):
        assert "Game: unknown" in ctx.describe(None)

    @pytest.mark.parametrize(
        "junk",
        ["Destiny 2", {"name": ""}, {"name": 42}, {"appid": 1}, ["Destiny 2"]],
    )
    def test_malformed_game_info_is_ignored(self, junk):
        assert "Game: unknown" in ctx.describe(junk)

    def test_names_are_trimmed_and_capped(self):
        block = ctx.describe({"name": "  A\n\nvery   long " + "x" * 300})
        game_line = block.splitlines()[1]
        assert game_line.startswith("Game: A very long x")
        assert len(game_line) <= len("Game: ") + ctx.MAX_GAME_NAME


class FakeProvider:
    def __init__(self):
        self.calls = []

    def complete(self, system, messages):
        self.calls.append({"system": system, "messages": messages})
        return Reply(text="Answer.", model="fake-1", provider="Fake")


@pytest.fixture
def session(tmp_path, monkeypatch):
    settings = Settings(str(tmp_path / "settings"))
    settings.load()
    monkeypatch.setattr(ctx, "device_name", lambda: "ASUS ROG Ally X RC72LA")
    monkeypatch.setattr(ctx, "os_name", lambda: "Bazzite 43")
    monkeypatch.setattr(chat_mod.capture_mod, "_find_gamescope_runtime_dir", lambda: "/run/user/1000")
    return ChatSession(settings, str(tmp_path / "runtime"))


class TestChatContext:
    GAME = {"name": "Destiny 2", "appid": 1085660, "playtimeMinutes": 4830, "steam": True}

    def test_the_provider_gets_the_context_and_the_transcript_does_not(self, session, monkeypatch):
        provider = FakeProvider()
        monkeypatch.setattr(chat_mod, "build_provider", lambda *a, **k: provider)

        session.ask("What am I looking at?", "fast", self.GAME)

        sent = provider.calls[0]["messages"][-1]["text"]
        assert sent.startswith("[Context from the plugin")
        assert "Game: Destiny 2 (Steam app 1085660)" in sent
        assert "Game Mode" in sent
        assert sent.endswith("\n\nWhat am I looking at?")
        public = session.history()[0]
        assert public["text"] == "What am I looking at?"
        assert public["game"] == "Destiny 2"

    def test_context_can_be_turned_off(self, session, monkeypatch):
        provider = FakeProvider()
        monkeypatch.setattr(chat_mod, "build_provider", lambda *a, **k: provider)
        session.settings.update({"include_context": False})

        session.ask("What am I looking at?", "fast", self.GAME)

        assert provider.calls[0]["messages"][-1]["text"] == "What am I looking at?"


class TestPromptUpgrade:
    def test_the_old_built_in_prompt_is_replaced(self, tmp_path):
        import json

        directory = tmp_path / "settings"
        directory.mkdir()
        (directory / "settings.json").write_text(
            json.dumps({"system_prompt": PREVIOUS_DEFAULT_SYSTEM_PROMPTS[0]})
        )
        assert Settings(str(directory)).load()["system_prompt"] == DEFAULT_SYSTEM_PROMPT

    def test_an_edited_prompt_is_kept(self, tmp_path):
        import json

        directory = tmp_path / "settings"
        directory.mkdir()
        (directory / "settings.json").write_text(json.dumps({"system_prompt": "Be a pirate."}))
        assert Settings(str(directory)).load()["system_prompt"] == "Be a pirate."

    def test_the_new_prompt_asks_for_game_specific_answers(self):
        assert "context block" in DEFAULT_SYSTEM_PROMPT
        assert "what to do next" in DEFAULT_SYSTEM_PROMPT
