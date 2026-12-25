"""The Claude Code provider, against a stand-in `claude` that records how it
was called and answers like the real CLI's `--output-format json`.

The real command was checked by hand on a ROG Ally X with a Max login (tools
list and a screenshot question); these tests pin the plugin to that command.
"""

import json
import os
import sys

import pytest

from decky_llm import chat as chat_mod
from decky_llm import claude_code
from decky_llm.chat import ChatSession
from decky_llm.claude_code import ClaudeCodeProvider
from decky_llm.errors import ConfigError, ProviderError
from decky_llm.settings import Settings

FAKE = r'''#!PYTHON
import json, os, sys, time
args = sys.argv[1:]
mode = os.environ.get("FAKE_MODE", "ok")
if args[:1] == ["--version"]:
    print("2.1.360 (Claude Code)"); sys.exit(0)
if args[:2] == ["auth", "status"]:
    if os.environ.get("FAKE_MODE") == "signed_out":
        print("Not signed in"); sys.exit(1)
    print("Signed in with Claude Max\nSign-in ends: 2027-01-30"); sys.exit(0)
if args[:2] == ["auth", "login"]:
    print("Opening browser to sign in...", flush=True)
    print("If the browser didn't open, visit:", flush=True)
    print("https://claude.ai/oauth/authorize?code=true&state=abc", flush=True)
    if os.environ.get("FAKE_MODE") == "callback":
        print("Login successful.", flush=True); sys.exit(0)
    print("Paste code here if prompted > ", flush=True)
    got = sys.stdin.readline()
    with open(os.environ["FAKE_LOG"], "a") as fh:
        fh.write(json.dumps({"login_stdin": got}) + "\n")
    sys.exit(1)
stdin = sys.stdin.read()
with open(os.environ["FAKE_LOG"], "a") as fh:
    fh.write(json.dumps({"args": args, "stdin": stdin, "cwd": os.getcwd(),
                         "api_key": os.environ.get("ANTHROPIC_API_KEY"),
                         "home": os.environ.get("HOME")}) + "\n")
if mode == "sleep":
    time.sleep(5)
if mode == "gone" and "--resume" in args:
    print(json.dumps({"type": "result", "is_error": True, "result": "No conversation found with session ID: abc"}))
    sys.exit(1)
if mode == "login":
    print(json.dumps({"type": "result", "is_error": True, "result": "Login expired. Please run /login."}))
    sys.exit(1)
if mode == "garbage":
    print("Error: unknown option '--bogus'", file=sys.stderr); sys.exit(2)
print(json.dumps({
    "type": "result", "subtype": "success", "is_error": False,
    "result": "Shut down the six testing facilities. Sources: allthings.how",
    "session_id": "sess-123", "stop_reason": "end_turn",
    "usage": {"input_tokens": 8, "cache_read_input_tokens": 32271,
              "cache_creation_input_tokens": 12840, "output_tokens": 2176},
}))
'''


@pytest.fixture
def fake_claude(tmp_path, monkeypatch):
    binary = tmp_path / "bin" / "claude"
    binary.parent.mkdir()
    binary.write_text(FAKE.replace("#!PYTHON", f"#!{sys.executable}"))
    binary.chmod(0o755)
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-should-not-reach-claude")
    claude_code.configure(str(tmp_path / "home"))

    def calls():
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text().splitlines()]

    return {"path": str(binary), "calls": calls, "tmp": tmp_path}


def shot(tmp_path):
    frames = tmp_path / "frames"
    frames.mkdir(exist_ok=True)
    path = frames / "frame-1.jpg"
    path.write_bytes(b"\xff\xd8jpeg")
    return str(path)


def config(fake, **overrides):
    base = {
        "provider": "claudecode",
        "path": fake["path"],
        "model": "haiku",
        "max_turns": 8,
        "timeout": 60,
        "guides": {"enabled": True, "sites": ["ign.com", "fandom.com"], "only_these_sites": False},
    }
    base.update(overrides)
    return base


def arg(args, flag):
    return args[args.index(flag) + 1]


class TestCommand:
    def test_the_command_matches_what_was_verified_on_the_device(self, fake_claude):
        image = shot(fake_claude["tmp"])
        reply = ClaudeCodeProvider(config(fake_claude)).complete(
            "SYSTEM PROMPT",
            [{"role": "user", "text": "[Context]\nGame: Control Resonant\n\nWhat next?", "image_path": image}],
        )

        call = fake_claude["calls"]()[0]
        args = call["args"]
        assert args[0] == "-p"
        assert arg(args, "--output-format") == "json"
        assert arg(args, "--model") == "haiku"
        assert arg(args, "--tools") == "Read,WebSearch,WebFetch"
        assert arg(args, "--allowedTools") == "Read,WebSearch,WebFetch"
        assert arg(args, "--disallowedTools") == "mcp__*", "no claude.ai connectors (Gmail, Drive...)"
        assert arg(args, "--permission-mode") == "dontAsk"
        assert arg(args, "--max-turns") == "8"
        assert arg(args, "--add-dir") == os.path.dirname(image)
        assert arg(args, "--append-system-prompt").startswith("SYSTEM PROMPT")
        assert "--resume" not in args

        # The prompt goes in on stdin, not argv, with the screenshot path.
        assert "What next?" not in " ".join(args)
        assert f"Screenshot of the player's current frame: {image}" in call["stdin"]
        assert "Game: Control Resonant" in call["stdin"]
        assert call["cwd"] == os.path.dirname(image)

        # The subscription login must win: no API key in claude's environment.
        assert call["api_key"] is None
        assert call["home"] == str(fake_claude["tmp"] / "home")

        assert reply.text.startswith("Shut down the six testing facilities")
        assert reply.session_id == "sess-123"
        assert reply.model == "Claude Code · haiku"
        assert reply.usage == {"input_tokens": 8 + 32271 + 12840, "output_tokens": 2176}

    def test_lookups_off_means_read_only(self, fake_claude):
        ClaudeCodeProvider(config(fake_claude, guides={"enabled": False})).complete(
            "", [{"role": "user", "text": "Translate this."}]
        )
        args = fake_claude["calls"]()[0]["args"]
        assert arg(args, "--tools") == "Read"
        assert arg(args, "--allowedTools") == "Read"

    def test_only_these_sites_pins_page_reads(self, fake_claude):
        guides = {"enabled": True, "sites": ["ign.com", "fandom.com"], "only_these_sites": True}
        ClaudeCodeProvider(config(fake_claude, guides=guides)).complete(
            "", [{"role": "user", "text": "Where now?"}]
        )
        allowed = arg(fake_claude["calls"]()[0]["args"], "--allowedTools")
        assert allowed == "Read,WebSearch,WebFetch(domain:ign.com),WebFetch(domain:fandom.com)"

    def test_level_picks_the_model(self, fake_claude):
        ClaudeCodeProvider(config(fake_claude, model="opus")).complete("", [{"role": "user", "text": "Plan?"}])
        assert arg(fake_claude["calls"]()[0]["args"], "--model") == "opus"


class TestSessions:
    HISTORY = [
        {"role": "user", "text": "What is this?", "image_path": None},
        {"role": "assistant", "text": "A theater."},
        {"role": "user", "text": "And now?", "image_path": None},
    ]

    def test_a_follow_up_resumes_and_sends_only_the_new_question(self, fake_claude):
        ClaudeCodeProvider(config(fake_claude, resume_session="sess-123")).complete("", self.HISTORY)
        call = fake_claude["calls"]()[0]
        assert arg(call["args"], "--resume") == "sess-123"
        assert call["stdin"].strip() == "And now?"

    def test_without_a_session_earlier_turns_go_as_a_transcript(self, fake_claude):
        ClaudeCodeProvider(config(fake_claude)).complete("", self.HISTORY)
        stdin = fake_claude["calls"]()[0]["stdin"]
        assert "Player: What is this?" in stdin and "You: A theater." in stdin
        assert stdin.rstrip().endswith("And now?")

    def test_a_vanished_session_falls_back_to_a_fresh_one(self, fake_claude, monkeypatch):
        monkeypatch.setenv("FAKE_MODE", "gone")
        reply = ClaudeCodeProvider(config(fake_claude, resume_session="abc")).complete("", self.HISTORY)
        calls = fake_claude["calls"]()
        assert "--resume" in calls[0]["args"] and "--resume" not in calls[1]["args"]
        assert "Player: What is this?" in calls[1]["stdin"]
        assert reply.session_id == "sess-123"


class TestErrors:
    def test_not_installed_explains_how_to_install(self, fake_claude):
        with pytest.raises(ConfigError, match="not installed") as info:
            ClaudeCodeProvider(config(fake_claude, path="/nope/claude")).complete("", [{"role": "user", "text": "?"}])
        assert "claude.ai/install.sh" in info.value.detail

    def test_an_expired_login_says_how_to_sign_in(self, fake_claude, monkeypatch):
        monkeypatch.setenv("FAKE_MODE", "login")
        with pytest.raises(ConfigError, match="login") as info:
            ClaudeCodeProvider(config(fake_claude)).complete("", [{"role": "user", "text": "?"}])
        assert "claude auth login" in info.value.detail

    def test_a_cli_failure_keeps_its_message(self, fake_claude, monkeypatch):
        monkeypatch.setenv("FAKE_MODE", "garbage")
        with pytest.raises(ProviderError, match="Claude Code failed") as info:
            ClaudeCodeProvider(config(fake_claude)).complete("", [{"role": "user", "text": "?"}])
        assert "unknown option" in info.value.detail

    def test_a_slow_answer_times_out_readably(self, fake_claude, monkeypatch):
        monkeypatch.setenv("FAKE_MODE", "sleep")
        provider = ClaudeCodeProvider(config(fake_claude, timeout=1))
        provider.timeout = 1
        with pytest.raises(ProviderError, match="did not answer within 1 s"):
            provider.complete("", [{"role": "user", "text": "?"}])


class TestFindAndStatus:
    def test_finds_claude_in_local_bin_when_path_lacks_it(self, tmp_path, monkeypatch):
        home = tmp_path / "home"
        binary = home / ".local" / "bin" / "claude"
        binary.parent.mkdir(parents=True)
        binary.write_text("#!/bin/sh\n")
        binary.chmod(0o755)
        monkeypatch.setattr(claude_code.shutil, "which", lambda name: None)
        claude_code.configure(str(home))
        assert claude_code.find_claude() == str(binary)

    def test_status_reports_version_and_sign_in(self, fake_claude):
        result = claude_code.status(fake_claude["path"])
        assert result["installed"] is True
        assert "2.1.360" in result["version"]
        assert "Sign-in ends" in result["auth"]

    def test_status_without_claude(self, tmp_path):
        result = claude_code.status(str(tmp_path / "nope"))
        assert result["installed"] is False
        assert "install.sh" in result["detail"]


class TestChatIntegration:
    def test_follow_ups_resume_the_session_and_new_conversation_forgets_it(self, fake_claude, tmp_path, monkeypatch):
        settings = Settings(str(tmp_path / "settings"))
        settings.load()
        settings.update({"provider": "claudecode", "claudecode": {"path": fake_claude["path"]}})
        session = ChatSession(settings, str(tmp_path / "runtime"))
        monkeypatch.setattr(chat_mod.capture_mod, "_find_gamescope_runtime_dir", lambda: None)

        session.ask("What is this?", "fast", None)
        session.ask("And now?", "fast", None)
        session.reset()
        session.ask("Fresh start?", "fast", None)

        calls = fake_claude["calls"]()
        assert "--resume" not in calls[0]["args"]
        assert arg(calls[1]["args"], "--resume") == "sess-123"
        assert "--resume" not in calls[2]["args"]

    def test_a_quick_question_can_skip_lookups(self, fake_claude, tmp_path, monkeypatch):
        settings = Settings(str(tmp_path / "settings"))
        settings.load()
        settings.update({"provider": "claudecode", "claudecode": {"path": fake_claude["path"]}})
        session = ChatSession(settings, str(tmp_path / "runtime"))
        monkeypatch.setattr(chat_mod.capture_mod, "_find_gamescope_runtime_dir", lambda: None)

        session.ask("Translate the text on screen.", "fast", None, lookup=False)

        call = fake_claude["calls"]()[0]
        assert arg(call["args"], "--tools") == "Read"
        assert "Game guides" not in call["stdin"]


class TestSetupFromThePanel:
    def test_status_knows_signed_out_from_the_exit_code(self, fake_claude, monkeypatch):
        monkeypatch.setenv("FAKE_MODE", "signed_out")
        result = claude_code.status(fake_claude["path"])
        assert result["installed"] is True
        assert result["signedIn"] is False
        assert "claude auth login" in result["detail"]

    def test_signed_in(self, fake_claude):
        assert claude_code.status(fake_claude["path"])["signedIn"] is True

    def test_sign_in_returns_the_link_and_never_writes_to_claude(self, fake_claude):
        result = claude_code.login_start(fake_claude["path"], wait=10)
        try:
            assert result["url"] == "https://claude.ai/oauth/authorize?code=true&state=abc"
            assert result["running"] is True
        finally:
            claude_code.login_cancel()
        # Killed while waiting for a code: nothing was ever written to stdin.
        assert not any("login_stdin" in c and c["login_stdin"] for c in fake_claude["calls"]())

    def test_sign_in_completes_by_itself_via_the_callback(self, fake_claude, monkeypatch):
        import time

        monkeypatch.setenv("FAKE_MODE", "callback")
        claude_code.login_start(fake_claude["path"], wait=10)
        for _ in range(50):
            if not claude_code.LOGIN.snapshot()["running"]:
                break
            time.sleep(0.1)
        assert claude_code.LOGIN.snapshot()["ok"] is True

    def test_install_runs_the_official_command_in_the_background(self, fake_claude, monkeypatch, tmp_path):
        import time

        script = tmp_path / "fake-install.sh"
        script.write_text("echo 'Claude Code successfully installed!'\n")
        monkeypatch.setattr(claude_code, "INSTALL_COMMAND", f"bash {script}")
        monkeypatch.setattr(claude_code, "find_claude", lambda configured="": fake_claude["path"])
        claude_code.install()
        for _ in range(50):
            if not claude_code.INSTALLER.snapshot()["running"]:
                break
            time.sleep(0.1)
        state = claude_code.INSTALLER.snapshot()
        assert state["ok"] is True
        assert "successfully installed" in state["output"]

    def test_the_install_command_is_anthropics_own(self):
        assert claude_code.INSTALL_COMMAND == "curl -fsSL https://claude.ai/install.sh | bash"
