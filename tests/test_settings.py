import json
import os
import stat

import pytest

from decky_llm.errors import ConfigError
from decky_llm.settings import (
    DEFAULTS,
    Settings,
    mask_secret,
    validate,
)


class TestMasking:
    def test_empty_stays_empty(self):
        assert mask_secret("") == ""

    def test_short_secret_is_fully_masked(self):
        # Showing 3 of 4 characters of a 4-character secret would be silly.
        assert mask_secret("abcd") == "****"

    def test_keeps_last_four_characters(self):
        assert mask_secret("sk-ant-api03-SECRET1234") == "*" * 19 + "1234"


class TestLoad:
    def test_missing_file_yields_defaults(self, settings_dir):
        settings = Settings(settings_dir)
        data = settings.load()
        assert data["provider"] == DEFAULTS["provider"]
        assert data["anthropic"]["models"] == {
            "fast": "claude-haiku-5-5",
            "balanced": "claude-sonnet-5-5",
            "best": "claude-opus-5-5",
        }
        assert data["chat_tier"] == "best"
        assert all(q["tier"] == "fast" for q in data["quick_questions"])

    def test_stored_values_win_but_new_keys_are_filled_in(self, settings_dir):
        # Simulates upgrading the plugin: an old file that predates a setting.
        path = os.path.join(settings_dir, "settings.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"provider": "ollama", "anthropic": {"max_tokens": 777}}, handle)

        data = Settings(settings_dir).load()
        assert data["provider"] == "ollama"
        assert data["anthropic"]["max_tokens"] == 777
        # Not present in the stored file -- must come from defaults.
        assert data["anthropic"]["effort"] == DEFAULTS["anthropic"]["effort"]

    def test_corrupt_file_is_set_aside_not_lost(self, settings_dir):
        path = os.path.join(settings_dir, "settings.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("{ this is not json")

        data = Settings(settings_dir).load()

        assert data["provider"] == DEFAULTS["provider"]
        assert os.path.exists(path + ".corrupt"), "the bad file should be kept around"


class TestSave:
    def test_file_is_not_world_readable(self, settings):
        # The file holds API keys, so the permission bits are load-bearing.
        settings.save()
        mode = stat.S_IMODE(os.stat(settings.path).st_mode)
        assert mode == 0o600

    def test_directory_is_locked_down(self, settings):
        settings.save()
        mode = stat.S_IMODE(os.stat(settings.directory).st_mode)
        assert mode == 0o700

    def test_no_temp_files_are_left_behind(self, settings):
        settings.save()
        leftovers = [n for n in os.listdir(settings.directory) if n.startswith(".settings-")]
        assert leftovers == []


class TestUpdate:
    def test_stores_a_new_key_and_returns_it_masked(self, settings):
        public = settings.update({"anthropic": {"api_key": "sk-ant-REALKEY99"}})

        assert settings.data["anthropic"]["api_key"] == "sk-ant-REALKEY99"
        assert public["anthropic"]["api_key"].endswith("EY99")
        assert "REALKEY" not in public["anthropic"]["api_key"]

    def test_sending_the_mask_back_does_not_wipe_the_key(self, settings):
        settings.update({"anthropic": {"api_key": "sk-ant-REALKEY99"}})
        masked = settings.public()["anthropic"]["api_key"]

        # This is what the UI does when the user edits an unrelated field.
        settings.update({"anthropic": {"api_key": masked, "effort": "medium"}})

        assert settings.data["anthropic"]["api_key"] == "sk-ant-REALKEY99"

    def test_empty_string_leaves_the_key_alone(self, settings):
        settings.update({"anthropic": {"api_key": "sk-ant-REALKEY99"}})
        settings.update({"anthropic": {"api_key": ""}})
        assert settings.data["anthropic"]["api_key"] == "sk-ant-REALKEY99"

    def test_null_clears_the_key(self, settings):
        settings.update({"anthropic": {"api_key": "sk-ant-REALKEY99"}})
        settings.update({"anthropic": {"api_key": None}})
        assert settings.data["anthropic"]["api_key"] == ""

    def test_update_persists_across_instances(self, settings, settings_dir):
        settings.update({"provider": "openai"})
        assert Settings(settings_dir).load()["provider"] == "openai"

    def test_invalid_patch_is_rejected_and_nothing_changes(self, settings):
        with pytest.raises(ConfigError):
            settings.update({"provider": "gemini"})
        assert settings.data["provider"] == "anthropic"


class TestReset:
    def test_clears_secrets_and_restores_defaults(self, settings, settings_dir):
        settings.update({"provider": "openai", "openai": {"api_key": "sk-openai-XYZ1"}})

        settings.reset()

        assert settings.data["provider"] == DEFAULTS["provider"]
        assert settings.data["openai"]["api_key"] == ""
        # And it is gone from disk too, not just from memory.
        assert Settings(settings_dir).load()["openai"]["api_key"] == ""

    def test_does_not_mutate_the_defaults_table(self, settings):
        settings.reset()
        settings.update({"provider": "ollama"})
        assert DEFAULTS["provider"] == "anthropic"


class TestPublic:
    def test_never_leaks_a_secret(self, settings):
        settings.update(
            {
                "anthropic": {"api_key": "sk-ant-AAAA1111"},
                "openai": {"api_key": "sk-openai-BBBB2222"},
            }
        )
        blob = json.dumps(settings.public())
        assert "sk-ant-AAAA" not in blob
        assert "sk-openai-BBBB" not in blob

    def test_reports_which_providers_are_configured(self, settings):
        settings.update({"anthropic": {"api_key": "sk-ant-AAAA1111"}})
        configured = settings.public()["_configured"]
        assert configured["anthropic"] is True
        assert configured["openai"] is False
        # Ollama needs a URL rather than a key, and ships with a default.
        assert configured["ollama"] is True


class TestValidate:
    def test_accepts_the_defaults(self):
        validate(DEFAULTS)

    def test_rejects_unknown_provider(self):
        data = dict(DEFAULTS, provider="gemini")
        with pytest.raises(ConfigError, match="Unknown provider"):
            validate(data)

    def test_rejects_unknown_capture_strategy(self):
        data = dict(DEFAULTS, capture=dict(DEFAULTS["capture"], strategy="magic"))
        with pytest.raises(ConfigError, match="capture strategy"):
            validate(data)

    @pytest.mark.parametrize("thinking", [False, True])
    @pytest.mark.parametrize("effort", ["low", "medium", "high", "xhigh", "max"])
    def test_every_effort_is_valid_whatever_the_thinking_toggle(self, thinking, effort):
        # The plugin never sends disabled thinking any more, so there is no
        # effort/thinking combination for the API to reject.
        data = dict(
            DEFAULTS,
            anthropic=dict(DEFAULTS["anthropic"], thinking=thinking, effort=effort),
        )
        validate(data)

    def test_rejects_unknown_effort(self):
        data = dict(DEFAULTS, anthropic=dict(DEFAULTS["anthropic"], effort="turbo"))
        with pytest.raises(ConfigError, match="effort"):
            validate(data)

    def test_default_quick_questions_are_valid_and_present(self):
        validate(DEFAULTS)
        assert len(DEFAULTS["quick_questions"]) >= 1
        assert DEFAULTS["quick_close_menu"] is True

    @pytest.mark.parametrize(
        "bad",
        [
            "What is this?",
            [1, 2],
            [{"question": "q", "tier": "fast"}] * 9,
            [{"question": "x" * 201, "tier": "fast"}],
            [{"question": "q", "tier": "turbo"}],
            [{"tier": "fast"}],
        ],
    )
    def test_rejects_bad_quick_questions(self, bad):
        with pytest.raises(ConfigError):
            validate(dict(DEFAULTS, quick_questions=bad))

    def test_quick_questions_can_be_emptied(self):
        validate(dict(DEFAULTS, quick_questions=[]))

    @pytest.mark.parametrize("bad", [0, -1, "twelve", None])
    def test_rejects_nonsense_history_limit(self, bad):
        with pytest.raises(ConfigError):
            validate(dict(DEFAULTS, history_limit=bad))


class TestModelLevels:
    def test_each_level_resolves_to_its_model(self, settings):
        for tier, model in [
            ("fast", "claude-haiku-5-5"),
            ("balanced", "claude-sonnet-5-5"),
            ("best", "claude-opus-5-5"),
        ]:
            config = settings.provider_config(tier=tier)
            assert config["model"] == model
            assert config["tier"] == tier

    def test_no_level_means_the_typed_question_level(self, settings):
        settings.update({"chat_tier": "balanced"})
        assert settings.provider_config()["model"] == "claude-sonnet-5-5"

    def test_levels_follow_the_active_provider(self, settings):
        settings.update(
            {"provider": "ollama", "ollama": {"models": {"fast": "moondream"}}}
        )
        assert settings.provider_config(tier="fast")["model"] == "moondream"
        assert settings.provider_config(tier="best")["model"] == "llama3.2-vision"

    def test_unknown_level_is_rejected(self, settings):
        with pytest.raises(ConfigError, match="model level"):
            settings.provider_config(tier="turbo")
        with pytest.raises(ConfigError, match="model level"):
            settings.update({"chat_tier": "turbo"})

    def test_llamacpp_is_a_provider_and_keyless(self, settings):
        public = settings.update({"provider": "llamacpp"})
        assert public["provider"] == "llamacpp"
        assert public["_configured"]["llamacpp"] is True  # has a default URL


class TestOlderShapes:
    """Files written before model levels existed still load."""

    def test_string_quick_questions_become_fast_level_entries(self, settings_dir):
        path = os.path.join(settings_dir, "settings.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"quick_questions": ["What is this?"]}, handle)
        data = Settings(settings_dir).load()
        assert data["quick_questions"] == [{"question": "What is this?", "tier": "fast", "lookup": True}]

    def test_a_single_model_is_used_on_every_level(self, settings_dir):
        path = os.path.join(settings_dir, "settings.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"openai": {"model": "gpt-4o"}}, handle)
        data = Settings(settings_dir).load()
        assert data["openai"]["models"] == {
            "fast": "gpt-4o",
            "balanced": "gpt-4o",
            "best": "gpt-4o",
        }
        assert "model" not in data["openai"]


class TestGuideSettings:
    def test_defaults_are_valid_and_prefer_rather_than_restrict(self):
        validate(DEFAULTS)
        guides = DEFAULTS["guides"]
        assert guides["enabled"] is True
        assert guides["only_these_sites"] is False
        assert "ign.com" in guides["sites"]
        assert DEFAULTS["game_guides"] == {}

    @pytest.mark.parametrize(
        "bad",
        [[], ["https://ign.com"], ["ign.com/wikis"], ["ign"], [42], ["x.com"] * 65],
    )
    def test_guide_sites_must_be_plain_hostnames(self, bad):
        data = dict(DEFAULTS, guides=dict(DEFAULTS["guides"], sites=bad))
        with pytest.raises(ConfigError):
            validate(data)

    def test_a_game_guide_must_be_a_link(self):
        with pytest.raises(ConfigError, match="not a web link"):
            validate(dict(DEFAULTS, game_guides={"Control Resonant": "ign wiki"}))
        validate(dict(DEFAULTS, game_guides={"Control Resonant": "https://www.ign.com/wikis/control-resonant"}))
        validate(dict(DEFAULTS, game_guides={"Control Resonant": ""}))

    @pytest.mark.parametrize("bad", [0, 11, "3"])
    def test_lookup_caps_are_bounded(self, bad):
        data = dict(DEFAULTS, guides=dict(DEFAULTS["guides"], max_searches=bad))
        with pytest.raises(ConfigError):
            validate(data)

    def test_the_older_anthropic_guide_fields_move_to_guides(self, settings_dir):
        path = os.path.join(settings_dir, "settings.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(
                {"anthropic": {"guide_lookups": False, "guide_domains": ["ign.com"], "guide_max_searches": 5}},
                handle,
            )
        data = Settings(settings_dir).load()
        assert data["guides"]["enabled"] is False
        assert data["guides"]["sites"] == ["ign.com"]
        assert data["guides"]["max_searches"] == 5
        assert "guide_lookups" not in data["anthropic"]

    def test_guides_reach_claude_providers_only(self, settings):
        assert settings.provider_config("anthropic")["guides"]["enabled"] is True
        assert settings.provider_config("claudecode")["guides"]["enabled"] is True
        assert settings.provider_config("ollama")["guides"]["enabled"] is False


class TestQuickQuestionLookup:
    def test_translate_skips_lookups_by_default(self):
        flags = {q["question"]: q["lookup"] for q in DEFAULTS["quick_questions"]}
        assert flags["Translate the text on screen."] is False
        assert flags["How do I beat this?"] is True

    def test_older_presets_default_to_lookups_on(self, settings_dir):
        path = os.path.join(settings_dir, "settings.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"quick_questions": [{"question": "Where now?", "tier": "fast"}]}, handle)
        assert Settings(settings_dir).load()["quick_questions"][0]["lookup"] is True

    def test_lookup_must_be_on_or_off(self):
        with pytest.raises(ConfigError):
            validate(dict(DEFAULTS, quick_questions=[{"question": "q", "tier": "fast", "lookup": "yes"}]))


class TestClaudeCodeSettings:
    def test_defaults(self):
        validate(DEFAULTS)
        assert DEFAULTS["claudecode"]["models"] == {"fast": "haiku", "balanced": "sonnet", "best": "opus"}

    def test_levels_resolve_to_claude_code_aliases(self, settings):
        settings.update({"provider": "claudecode"})
        assert settings.provider_config(tier="fast")["model"] == "haiku"
        assert settings.provider_config(tier="best")["model"] == "opus"
        assert settings.public()["_configured"]["claudecode"] is True

    @pytest.mark.parametrize("field,bad", [("max_turns", 0), ("max_turns", 31), ("timeout", 10), ("path", 3)])
    def test_bounds(self, field, bad):
        data = dict(DEFAULTS, claudecode=dict(DEFAULTS["claudecode"], **{field: bad}))
        with pytest.raises(ConfigError):
            validate(data)
