"""The installer, run for real against a fake Decky home.

`install.sh` reads DECKY_HOME / SUDO / SYSTEMCTL / CURL from the environment so
it can run here: no sudo, `true` instead of systemctl, and a fake curl that
serves a test ZIP and records how it was called.
"""

import json
import os
import stat
import subprocess
import sys
import zipfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INSTALLER = os.path.join(ROOT, "install.sh")

FAKE_CURL = r'''#!/usr/bin/env python3
import json, os, shutil, sys
args = sys.argv[1:]
log = os.environ["FAKE_CURL_LOG"]
entry = {"args": args}
if "@-" in args:
    entry["stdin"] = sys.stdin.read()
with open(log, "a") as fh:
    fh.write(json.dumps(entry) + "\n")
if "-o" in args:
    target = args[args.index("-o") + 1]
    if target != "/dev/null":
        if os.environ.get("FAKE_CURL_FAIL"):
            sys.exit(22)
        shutil.copy(os.environ["FAKE_ZIP"], target)
if "-w" in args:
    sys.stdout.write(os.environ.get("FAKE_CODE", "200"))
'''


def make_zip(path, *, valid=True, version="9.9.9"):
    with zipfile.ZipFile(path, "w") as zf:
        if valid:
            zf.writestr("decky-llm/plugin.json", json.dumps({"name": "Decky LLM"}))
            zf.writestr("decky-llm/main.py", "class Plugin: pass\n")
        zf.writestr("decky-llm/package.json", json.dumps({"version": version}))
        zf.writestr("decky-llm/dist/index.js", "// bundle\n")
    return path


@pytest.fixture
def env(tmp_path):
    home = tmp_path / "homebrew"
    (home / "plugins").mkdir(parents=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    curl = bin_dir / "curl"
    curl.write_text(FAKE_CURL.replace("#!/usr/bin/env python3", f"#!{sys.executable}"))
    curl.chmod(0o755)
    return {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "DECKY_HOME": str(home),
        "SUDO": "",
        "SYSTEMCTL": "true",
        "CURL": str(curl),
        "FAKE_CURL_LOG": str(tmp_path / "curl.log"),
        "FAKE_ZIP": str(make_zip(tmp_path / "release.zip")),
        "DECKY_LLM_ALLOW_ROOT": "1",  # CI containers often run as root
    }


def run(env, *args, extra=None):
    merged = dict(env, **(extra or {}))
    return subprocess.run(
        ["bash", INSTALLER, *args],
        env=merged,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        start_new_session=True,  # no controlling terminal: no prompts
        timeout=60,
    )


def curl_calls(env):
    path = env["FAKE_CURL_LOG"]
    if not os.path.exists(path):
        return []
    with open(path) as fh:
        return [json.loads(line) for line in fh]


def plugin_dir(env):
    return os.path.join(env["DECKY_HOME"], "plugins", "decky-llm")


def settings_path(env):
    return os.path.join(env["DECKY_HOME"], "settings", "decky-llm", "settings.json")


class TestInstall:
    def test_downloads_the_latest_release_and_installs_it(self, env):
        result = run(env)
        assert result.returncode == 0, result.stderr
        assert os.path.isfile(os.path.join(plugin_dir(env), "main.py"))
        urls = [arg for call in curl_calls(env) for arg in call["args"] if arg.startswith("https://")]
        assert "https://github.com/tetractius/Decky-LLM/releases/latest/download/decky-llm.zip" in urls
        assert "9.9.9" in result.stdout

    def test_a_specific_version_can_be_pinned(self, env):
        run(env, "--version", "v0.2.0")
        urls = [arg for call in curl_calls(env) for arg in call["args"]]
        assert "https://github.com/tetractius/Decky-LLM/releases/download/v0.2.0/decky-llm.zip" in urls

    def test_installs_from_a_local_zip_without_downloading(self, env, tmp_path):
        local = make_zip(tmp_path / "local.zip", version="1.2.3")
        result = run(env, "--zip", str(local))
        assert result.returncode == 0, result.stderr
        assert curl_calls(env) == []
        assert "1.2.3" in result.stdout

    def test_reinstalling_replaces_the_old_files(self, env):
        os.makedirs(plugin_dir(env))
        stale = os.path.join(plugin_dir(env), "stale.py")
        open(stale, "w").close()
        assert run(env).returncode == 0
        assert not os.path.exists(stale)

    def test_without_provider_details_no_settings_are_written(self, env):
        assert run(env).returncode == 0
        assert not os.path.exists(settings_path(env))

    def test_a_zip_that_is_not_the_plugin_is_refused(self, env, tmp_path):
        bad = make_zip(tmp_path / "bad.zip", valid=False)
        result = run(env, "--zip", str(bad))
        assert result.returncode != 0
        assert "not a Decky LLM plugin" in result.stderr
        assert not os.path.exists(plugin_dir(env))

    def test_a_failed_download_explains_itself(self, env):
        result = run(env, extra={"FAKE_CURL_FAIL": "1"})
        assert result.returncode != 0
        assert "Download failed" in result.stderr
        assert "--zip" in result.stderr

    def test_missing_decky_points_at_the_decky_installer(self, env, tmp_path):
        result = run(env, extra={"DECKY_HOME": str(tmp_path / "nowhere")})
        assert result.returncode != 0
        assert "decky.xyz" in result.stderr
        assert "ujust install-decky" in result.stderr


class TestSetup:
    def test_writes_the_provider_and_key_privately(self, env):
        result = run(
            env,
            extra={"DECKY_LLM_PROVIDER": "anthropic", "DECKY_LLM_API_KEY": "sk-ant-SECRET123"},
        )
        assert result.returncode == 0, result.stderr
        with open(settings_path(env)) as fh:
            data = json.load(fh)
        assert data["provider"] == "anthropic"
        assert data["anthropic"]["api_key"] == "sk-ant-SECRET123"
        assert stat.S_IMODE(os.stat(settings_path(env)).st_mode) == 0o600
        assert stat.S_IMODE(os.stat(os.path.dirname(settings_path(env))).st_mode) == 0o700
        assert "Connection works" in result.stdout

    def test_the_key_never_appears_on_a_command_line(self, env):
        run(env, extra={"DECKY_LLM_PROVIDER": "anthropic", "DECKY_LLM_API_KEY": "sk-ant-SECRET123"})
        calls = curl_calls(env)
        assert any("sk-ant-SECRET123" in call.get("stdin", "") for call in calls), (
            "the key check should send the key through stdin"
        )
        assert not any("sk-ant-SECRET123" in " ".join(call["args"]) for call in calls)

    def test_a_rejected_key_is_a_warning_not_a_failure(self, env):
        result = run(
            env,
            extra={
                "DECKY_LLM_PROVIDER": "openai",
                "DECKY_LLM_API_KEY": "sk-wrong",
                "FAKE_CODE": "401",
            },
        )
        assert result.returncode == 0
        assert "not accepted" in result.stderr

    def test_existing_settings_are_kept(self, env):
        os.makedirs(os.path.dirname(settings_path(env)))
        with open(settings_path(env), "w") as fh:
            json.dump({"history_limit": 20, "anthropic": {"api_key": "old", "effort": "high"}}, fh)

        run(env, extra={"DECKY_LLM_PROVIDER": "anthropic", "DECKY_LLM_API_KEY": "new"})

        with open(settings_path(env)) as fh:
            data = json.load(fh)
        assert data["history_limit"] == 20
        assert data["anthropic"] == {"api_key": "new", "effort": "high"}

    def test_ollama_gets_its_url_and_model_on_every_level(self, env):
        run(
            env,
            extra={
                "DECKY_LLM_PROVIDER": "ollama",
                "DECKY_LLM_URL": "http://192.168.1.10:11434",
                "DECKY_LLM_MODEL": "qwen2.5vl",
            },
        )
        with open(settings_path(env)) as fh:
            data = json.load(fh)
        assert data["ollama"]["base_url"] == "http://192.168.1.10:11434"
        assert set(data["ollama"]["models"].values()) == {"qwen2.5vl"}
        urls = [arg for call in curl_calls(env) for arg in call["args"]]
        assert "http://192.168.1.10:11434/api/tags" in urls

    def test_the_on_device_model_can_be_chosen(self, env):
        result = run(env, extra={"DECKY_LLM_PROVIDER": "local", "PODMAN": "definitely-not-installed"})
        assert result.returncode == 0, result.stderr
        with open(settings_path(env)) as fh:
            assert json.load(fh)["provider"] == "local"
        assert "podman was not found" in result.stderr

    def test_settings_written_by_the_installer_load_in_the_plugin(self, env):
        from decky_llm.settings import Settings

        run(env, extra={"DECKY_LLM_PROVIDER": "llamacpp", "DECKY_LLM_URL": "http://box:8080"})
        settings = Settings(os.path.dirname(settings_path(env)))
        data = settings.load()
        assert data["provider"] == "llamacpp"
        assert data["llamacpp"]["base_url"] == "http://box:8080"
        assert settings.provider_config(tier="fast")["provider"] == "llamacpp"


class TestUninstall:
    def test_removes_the_plugin_but_keeps_keys_by_default(self, env):
        run(env, extra={"DECKY_LLM_PROVIDER": "anthropic", "DECKY_LLM_API_KEY": "k"})
        result = run(env, "--uninstall")
        assert result.returncode == 0, result.stderr
        assert not os.path.exists(plugin_dir(env))
        assert os.path.exists(settings_path(env))
        assert "--purge" in result.stdout

    def test_purge_also_removes_settings(self, env):
        run(env, extra={"DECKY_LLM_PROVIDER": "anthropic", "DECKY_LLM_API_KEY": "k"})
        assert run(env, "--uninstall", "--purge").returncode == 0
        assert not os.path.exists(os.path.dirname(settings_path(env)))
