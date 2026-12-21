"""The on-device model manager, with podman and HTTP faked out.

Nothing here starts a container: `LocalLLM` takes its process runner, health
probe and `which` as arguments, so these tests drive it through every phase
and assert on the exact podman commands it would run.
"""

import os
import subprocess
import time

import pytest

from decky_llm import local_llm
from decky_llm.errors import ConfigError
from decky_llm.local_llm import CATALOG, CONTAINER_NAME, LocalLLM, find_model


class FakePodman:
    """Records commands; answers `inspect` from `self.container`."""

    def __init__(self):
        self.calls = []
        self.container = None  # e.g. {"state": "running", "model": "gemma-4-e4b"}
        self.image_present = True
        self.fail = {}  # subcommand -> stderr

    def __call__(self, cmd, env, timeout):
        self.calls.append(list(cmd))
        sub = cmd[1]
        if sub in self.fail:
            return subprocess.CompletedProcess(cmd, 1, "", self.fail[sub])
        if sub == "inspect":
            if self.container is None:
                return subprocess.CompletedProcess(cmd, 125, "", "no such container")
            out = f"{self.container['state']}|{self.container['model']}"
            return subprocess.CompletedProcess(cmd, 0, out, "")
        if sub == "image":
            return subprocess.CompletedProcess(cmd, 0 if self.image_present else 1, "", "")
        if sub == "run":
            label = cmd[cmd.index("--label") + 1].split("=", 1)[1]
            self.container = {"state": "running", "model": label}
        if sub == "rm":
            self.container = None
        if sub == "logs":
            return subprocess.CompletedProcess(cmd, 0, "error: failed to load model", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def subcommands(self):
        return [call[1] for call in self.calls]


@pytest.fixture
def podman():
    return FakePodman()


@pytest.fixture
def health():
    state = {"code": None}

    def probe(url, timeout=2.0):
        state["url"] = url
        return state["code"]

    probe.state = state
    return probe


@pytest.fixture
def manager(tmp_path, podman, health):
    return LocalLLM(
        str(tmp_path / "models"),
        run=podman,
        health=health,
        which=lambda name: "/usr/bin/podman" if name == "podman" else None,
        sleep=lambda seconds: None,
    )


def wait_for_worker(manager):
    if manager._worker is not None:
        manager._worker.join(timeout=5)


def cache_model(tmp_path, model_id, partial=False):
    """Lay out cached files the way llama.cpp names them."""
    model = find_model(model_id)
    owner, repo = model.repo.split("/")
    cache = tmp_path / "models"
    cache.mkdir(exist_ok=True)
    (cache / f"{owner}_{repo}_model-Q4_K_M.gguf").write_bytes(b"x" * 1000)
    name = f"{owner}_{repo}_mmproj-F16.gguf" + (".downloadInProgress" if partial else "")
    (cache / name).write_bytes(b"x" * 500)


class TestPodmanEnv:
    def test_podman_does_not_inherit_deckys_bundled_libraries(self, monkeypatch):
        monkeypatch.setenv("LD_LIBRARY_PATH", "/tmp/_MEIdecky")
        monkeypatch.delenv("LD_LIBRARY_PATH_ORIG", raising=False)
        assert "LD_LIBRARY_PATH" not in local_llm.podman_env("/home/deck")


class TestCatalog:
    def test_has_one_recommended_default(self):
        recommended = [m for m in CATALOG if m.recommended]
        assert len(recommended) == 1
        assert local_llm.DEFAULT_MODEL == recommended[0].id == "gemma-4-e4b"

    def test_every_model_is_a_ggml_org_vision_repo(self):
        for model in CATALOG:
            assert model.repo.startswith("ggml-org/")
            assert model.repo.endswith("-GGUF")
            assert 0 < model.approx_gb < 8, "must fit next to a game on a handheld"

    def test_unknown_model_is_a_config_error(self):
        with pytest.raises(ConfigError, match="Unknown local model"):
            find_model("gpt-17")


class TestRunCommand:
    def test_publishes_on_loopback_only(self, manager):
        cmd = manager.run_command(find_model("gemma-3-4b"), "img", 8181, 8192)
        assert cmd[cmd.index("--publish") + 1] == "127.0.0.1:8181:8080"

    def test_uses_the_gpu_and_the_cache(self, manager):
        cmd = manager.run_command(find_model("gemma-3-4b"), "img", 8181, 4096)
        assert cmd[cmd.index("--device") + 1] == "/dev/dri"
        assert cmd[cmd.index("--group-add") + 1] == "keep-groups"
        assert cmd[cmd.index("--volume") + 1] == f"{manager.cache_dir}:/models"
        assert "LLAMA_CACHE=/models" in cmd
        assert cmd[cmd.index("--n-gpu-layers") + 1] == "99"
        assert cmd[cmd.index("--ctx-size") + 1] == "4096"

    def test_downloads_the_model_and_projector_with_hf(self, manager):
        cmd = manager.run_command(find_model("qwen2.5-vl-3b"), "img", 8181, 8192)
        assert cmd[cmd.index("-hf") + 1] == "ggml-org/Qwen2.5-VL-3B-Instruct-GGUF"
        assert cmd[cmd.index("--label") + 1] == "decky-llm.model=qwen2.5-vl-3b"
        # Image comes right before the server arguments.
        assert cmd[cmd.index("-hf") - 1] == "img"


class TestStatus:
    def test_no_podman_means_unavailable(self, tmp_path):
        manager = LocalLLM(str(tmp_path), which=lambda name: None)
        status = manager.status("gemma-4-e4b", 8181)
        assert status["phase"] == "unavailable"
        assert "podman" in status["detail"]

    def test_no_container_means_stopped(self, manager):
        assert manager.status("gemma-4-e4b", 8181)["phase"] == "stopped"

    def test_running_and_healthy_means_ready(self, manager, podman, health):
        podman.container = {"state": "running", "model": "gemma-4-e4b"}
        health.state["code"] = 200
        assert manager.status("gemma-4-e4b", 8181)["phase"] == "ready"
        assert health.state["url"] == "http://127.0.0.1:8181/health"

    def test_503_means_loading(self, manager, podman, health):
        podman.container = {"state": "running", "model": "gemma-4-e4b"}
        health.state["code"] = 503
        assert manager.status("gemma-4-e4b", 8181)["phase"] == "loading"

    def test_not_listening_without_files_means_downloading(
        self, manager, podman, tmp_path
    ):
        podman.container = {"state": "running", "model": "gemma-4-e4b"}
        cache_model(tmp_path, "gemma-4-e4b", partial=True)
        status = manager.status("gemma-4-e4b", 8181)
        assert status["phase"] == "downloading"
        assert status["downloadedBytes"] == 1500

    def test_not_listening_with_files_cached_means_starting(
        self, manager, podman, tmp_path
    ):
        podman.container = {"state": "running", "model": "gemma-4-e4b"}
        cache_model(tmp_path, "gemma-4-e4b")
        status = manager.status("gemma-4-e4b", 8181)
        assert status["phase"] == "starting"
        assert status["cached"] is True

    def test_other_models_files_do_not_count(self, manager, podman, tmp_path):
        cache_model(tmp_path, "qwen2.5-vl-7b")
        status = manager.status("gemma-4-e4b", 8181)
        assert status["downloadedBytes"] == 0
        assert status["cached"] is False

    def test_an_exited_container_reports_its_logs(self, manager, podman):
        podman.container = {"state": "exited", "model": "gemma-4-e4b"}
        status = manager.status("gemma-4-e4b", 8181)
        assert status["phase"] == "error"
        assert "failed to load model" in status["detail"]

    def test_a_different_running_model_needs_a_restart(self, manager, podman):
        podman.container = {"state": "running", "model": "gemma-3-4b"}
        status = manager.status("gemma-4-e4b", 8181)
        assert status["phase"] == "stopped"
        assert "gemma-3-4b" in status["detail"]


class TestStartStop:
    def test_start_skips_the_pull_when_the_image_is_there(self, manager, podman):
        manager.start("gemma-4-e4b", 8181)
        wait_for_worker(manager)
        assert podman.subcommands() == ["image", "run"]
        assert podman.container["model"] == "gemma-4-e4b"

    def test_start_pulls_a_missing_image_first(self, manager, podman):
        podman.image_present = False
        manager.start("gemma-4-e4b", 8181, image="ghcr.io/x/y:z")
        wait_for_worker(manager)
        assert podman.subcommands() == ["image", "pull", "run"]
        assert podman.calls[1][-1] == "ghcr.io/x/y:z"

    def test_a_failed_pull_shows_up_as_an_error(self, manager, podman):
        podman.image_present = False
        podman.fail["pull"] = "network unreachable"
        manager.start("gemma-4-e4b", 8181)
        wait_for_worker(manager)
        status = manager.status("gemma-4-e4b", 8181)
        assert status["phase"] == "error"
        assert "network unreachable" in status["detail"]

    def test_stop_removes_the_container_and_clears_errors(self, manager, podman):
        podman.fail["run"] = "boom"
        manager.start("gemma-4-e4b", 8181)
        wait_for_worker(manager)
        podman.fail.clear()
        manager.stop()
        assert ["rm", "--force", "--time", "5", CONTAINER_NAME] == podman.calls[-1][1:]
        assert manager.status("gemma-4-e4b", 8181)["phase"] == "stopped"

    def test_start_without_podman_explains(self, tmp_path):
        manager = LocalLLM(str(tmp_path), which=lambda name: None)
        with pytest.raises(ConfigError, match="podman"):
            manager.start("gemma-4-e4b", 8181)


class TestEnsureReady:
    def test_ready_returns_at_once(self, manager, podman, health):
        podman.container = {"state": "running", "model": "gemma-4-e4b"}
        health.state["code"] = 200
        manager.ensure_ready("gemma-4-e4b", 8181)
        assert "run" not in podman.subcommands()

    def test_stopped_with_a_cached_model_starts_and_waits(
        self, manager, podman, health, tmp_path
    ):
        cache_model(tmp_path, "gemma-4-e4b")
        polls = {"n": 0}

        def probe(url, timeout=2.0):
            polls["n"] += 1
            return 200 if polls["n"] >= 3 else 503

        manager._health = probe
        manager._sleep = lambda s: wait_for_worker(manager)
        manager.ensure_ready("gemma-4-e4b", 8181)
        assert "run" in podman.subcommands()

    def test_a_first_download_explains_instead_of_hanging(
        self, manager, podman, tmp_path
    ):
        cache_model(tmp_path, "gemma-4-e4b", partial=True)
        manager._sleep = lambda s: wait_for_worker(manager)
        started = time.monotonic()
        with pytest.raises(ConfigError, match="Downloading Gemma 4 E4B"):
            manager.ensure_ready("gemma-4-e4b", 8181, wait=30)
        assert time.monotonic() - started < 5

    def test_a_broken_start_surfaces_as_an_error(self, manager, podman):
        podman.fail["run"] = "no /dev/dri"
        manager._sleep = lambda s: wait_for_worker(manager)
        with pytest.raises(ConfigError, match="could not start") as info:
            manager.ensure_ready("gemma-4-e4b", 8181)
        assert "no /dev/dri" in info.value.detail

    def test_gives_up_after_the_wait(self, manager, podman, health):
        podman.container = {"state": "running", "model": "gemma-4-e4b"}
        health.state["code"] = 503  # loading forever
        with pytest.raises(ConfigError, match="still starting"):
            manager.ensure_ready("gemma-4-e4b", 8181, wait=0)


class TestProvider:
    def test_requests_go_to_loopback_after_ensure_ready(self, monkeypatch, manager, podman, health):
        from decky_llm import providers

        podman.container = {"state": "running", "model": "gemma-3-4b"}
        health.state["code"] = 200
        monkeypatch.setattr(local_llm, "_MANAGER", manager)
        sent = {}

        def fake_post(url, payload, headers, timeout=90.0, context=None):
            sent.update(url=url, payload=payload, headers=headers)
            return 200, {"choices": [{"message": {"content": "A golem."}}], "model": "x"}

        monkeypatch.setattr(providers, "post_json", fake_post)
        provider = providers.build_provider(
            {"provider": "local", "model": "gemma-3-4b", "port": 8181, "max_tokens": 512}
        )
        reply = provider.complete("SYSTEM", [{"role": "user", "text": "?", "image": None}])

        assert sent["url"] == "http://127.0.0.1:8181/v1/chat/completions"
        assert "model" not in sent["payload"]
        assert "authorization" not in sent["headers"]
        assert reply.text == "A golem."
        assert reply.model == "Gemma 3 4B"

    def test_settings_resolve_local_for_every_level(self, settings):
        settings.update({"provider": "local", "local": {"model": "qwen2.5-vl-3b"}})
        for tier in ("fast", "balanced", "best"):
            config = settings.provider_config(tier=tier)
            assert config["provider"] == "local"
            assert config["model"] == "qwen2.5-vl-3b"

    def test_settings_reject_an_unknown_local_model(self, settings):
        with pytest.raises(ConfigError, match="Unknown local model"):
            settings.update({"local": {"model": "gpt-17"}})

    def test_local_counts_as_configured(self, settings):
        assert settings.public()["_configured"]["local"] is True

    def test_public_settings_carry_the_display_name(self, settings):
        settings.update({"local": {"model": "qwen2.5-vl-7b"}})
        public = settings.public()
        assert public["_local_label"] == "Qwen2.5-VL 7B"
        assert "_local_label" not in settings.data, "display-only, never stored"
