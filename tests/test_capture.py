"""Capture layer.

Screenshotting is inherently environment-specific, so what is tested here is
the part that is *not*: strategy selection, fallback ordering, environment
reconstruction, and graceful behaviour when no image converter exists.
"""

import os
import subprocess

import pytest

from decky_llm import capture as capture_mod
from decky_llm.errors import CaptureError


class TestMediaType:
    @pytest.mark.parametrize(
        "name,expected",
        [
            ("frame.png", "image/png"),
            ("frame.jpg", "image/jpeg"),
            ("frame.JPEG", "image/jpeg"),
        ],
    )
    def test_known_extensions(self, name, expected):
        assert capture_mod.media_type_for(name) == expected

    def test_unknown_extension_falls_back_to_png(self):
        assert capture_mod.media_type_for("frame.tiff") == "image/png"


class TestSessionEnv:
    def test_explicit_overrides_win(self, monkeypatch):
        monkeypatch.setenv("DISPLAY", ":0")
        env = capture_mod.session_env({"display": ":9", "wayland_display": "wayland-3"})
        assert env["DISPLAY"] == ":9"
        assert env["WAYLAND_DISPLAY"] == "wayland-3"

    def test_existing_environment_is_kept_when_no_override(self, monkeypatch):
        monkeypatch.setenv("DISPLAY", ":2")
        assert capture_mod.session_env({})["DISPLAY"] == ":2"

    def test_discovers_a_wayland_socket_when_none_is_set(self, monkeypatch, tmp_path):
        monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
        runtime = tmp_path / "run"
        runtime.mkdir()
        (runtime / "wayland-1").touch()
        (runtime / "wayland-1.lock").touch()
        monkeypatch.setattr(capture_mod, "_runtime_dir", lambda: str(runtime))

        env = capture_mod.session_env({})

        # The .lock file is a sibling, not a socket -- it must not be chosen.
        assert env["WAYLAND_DISPLAY"] == "wayland-1"

    def test_no_wayland_socket_means_no_variable(self, monkeypatch, tmp_path):
        monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
        empty = tmp_path / "run"
        empty.mkdir()
        monkeypatch.setattr(capture_mod, "_runtime_dir", lambda: str(empty))
        monkeypatch.setattr(capture_mod, "_x_displays", lambda: [])

        env = capture_mod.session_env({})

        assert "WAYLAND_DISPLAY" not in env


class TestHostEnv:
    """Regression: Decky Loader is a PyInstaller bundle whose LD_LIBRARY_PATH
    points at its own old libstdc++. gamescopectl (built with GCC 16) then
    died with "symbol lookup error: undefined symbol: _ZNSt8__format15__do_
    vformat_to..." when started by the plugin, while working from a shell."""

    def test_restores_the_original_value_pyinstaller_saved(self):
        env = capture_mod.host_env(
            {"LD_LIBRARY_PATH": "/tmp/_MEIabc123", "LD_LIBRARY_PATH_ORIG": "/opt/mylibs", "X": "1"}
        )
        assert env["LD_LIBRARY_PATH"] == "/opt/mylibs"
        assert "LD_LIBRARY_PATH_ORIG" not in env
        assert env["X"] == "1"

    def test_an_empty_original_means_unset(self):
        env = capture_mod.host_env({"LD_LIBRARY_PATH": "/tmp/_MEIabc123", "LD_LIBRARY_PATH_ORIG": ""})
        assert "LD_LIBRARY_PATH" not in env

    def test_without_an_original_only_bundle_dirs_are_dropped(self):
        env = capture_mod.host_env({"LD_LIBRARY_PATH": "/tmp/_MEIxyz:/opt/keep"})
        assert env["LD_LIBRARY_PATH"] == "/opt/keep"

    def test_the_running_bundle_dir_is_dropped_wherever_it_lives(self, monkeypatch):
        monkeypatch.setattr(capture_mod.sys, "_MEIPASS", "/home/deck/homebrew/services/.bundle", raising=False)
        env = capture_mod.host_env({"LD_LIBRARY_PATH": "/home/deck/homebrew/services/.bundle/lib"})
        assert "LD_LIBRARY_PATH" not in env

    def test_a_normal_environment_is_untouched(self):
        assert capture_mod.host_env({"PATH": "/usr/bin", "HOME": "/home/deck"}) == {
            "PATH": "/usr/bin",
            "HOME": "/home/deck",
        }

    def test_every_program_started_by_run_gets_the_clean_environment(self, monkeypatch):
        monkeypatch.setenv("LD_LIBRARY_PATH", "/tmp/_MEIdecky")
        monkeypatch.delenv("LD_LIBRARY_PATH_ORIG", raising=False)
        seen = {}

        def fake_run(cmd, **kwargs):
            seen.update(kwargs)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        monkeypatch.setattr(capture_mod.subprocess, "run", fake_run)
        capture_mod._run(["magick", "a.png", "b.jpg"])  # no env passed, as postprocess does
        assert "LD_LIBRARY_PATH" not in seen["env"]

        capture_mod._run(["gamescopectl"], env={"LD_LIBRARY_PATH": "/tmp/_MEIdecky", "A": "b"})
        assert seen["env"] == {"A": "b"}


class TestGamescopeDiscovery:
    """Regression: on a ROG Ally X (Bazzite, gamescope 3.17) the backend had
    no GAMESCOPE_WAYLAND_DISPLAY, so gamescopectl failed with "Failed to open
    GAMESCOPE_WAYLAND_DISPLAY". The runtime dir holds `gamescope-0`, not any
    `wayland-*` socket."""

    def _runtime(self, tmp_path, *names):
        runtime = tmp_path / "run"
        runtime.mkdir(exist_ok=True)
        for name in names:
            (runtime / name).touch()
        return runtime

    def test_sets_gamescope_wayland_display_from_the_socket(self, monkeypatch, tmp_path):
        monkeypatch.delenv("GAMESCOPE_WAYLAND_DISPLAY", raising=False)
        runtime = self._runtime(
            tmp_path, "gamescope-0", "gamescope-0-ei", "gamescope-0-ei.lock", "gamescope-0.lock"
        )
        monkeypatch.setattr(capture_mod, "_runtime_dir", lambda: str(runtime))

        env = capture_mod.session_env({})

        assert env["GAMESCOPE_WAYLAND_DISPLAY"] == "gamescope-0"
        assert env["XDG_RUNTIME_DIR"] == str(runtime)

    def test_an_existing_value_is_kept(self, monkeypatch, tmp_path):
        monkeypatch.setenv("GAMESCOPE_WAYLAND_DISPLAY", "gamescope-1")
        runtime = self._runtime(tmp_path, "gamescope-0")
        monkeypatch.setattr(capture_mod, "_runtime_dir", lambda: str(runtime))
        assert capture_mod.session_env({})["GAMESCOPE_WAYLAND_DISPLAY"] == "gamescope-1"

    def test_finds_the_session_users_runtime_dir_when_ours_has_none(self, monkeypatch, tmp_path):
        # e.g. a backend running as root: /run/user/0 has no gamescope.
        base = tmp_path / "user"
        (base / "0").mkdir(parents=True)
        (base / "1000").mkdir()
        (base / "1000" / "gamescope-0").touch()
        monkeypatch.setattr(capture_mod, "_runtime_dir", lambda: str(base / "0"))

        assert capture_mod._find_gamescope_runtime_dir(str(base)) == str(base / "1000")

    def test_no_gamescope_anywhere_means_none(self, tmp_path, monkeypatch):
        base = tmp_path / "user"
        (base / "1000").mkdir(parents=True)
        monkeypatch.setattr(capture_mod, "_runtime_dir", lambda: str(base / "1000"))
        assert capture_mod._find_gamescope_runtime_dir(str(base)) is None


class TestGamescopectl:
    ENV = {"GAMESCOPE_WAYLAND_DISPLAY": "gamescope-0", "XDG_RUNTIME_DIR": "/run/user/1000"}

    @pytest.fixture(autouse=True)
    def installed(self, monkeypatch):
        monkeypatch.setattr(capture_mod, "have", lambda name: True)
        monkeypatch.setattr(capture_mod, "GAMESCOPE_WAIT", 0.5)

    def test_passes_an_explicit_path_and_moves_the_file_into_place(self, monkeypatch, tmp_path):
        seen = {}

        def fake_run(cmd, env=None, timeout=15.0):
            seen["cmd"], seen["env"] = cmd, env
            with open(cmd[2], "wb") as fh:  # gamescope writes the target
                fh.write(b"\x89PNG" + b"x" * 100)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        monkeypatch.setattr(capture_mod, "_run", fake_run)
        dest = str(tmp_path / "raw.png")

        assert capture_mod._strategy_gamescopectl(dict(self.ENV), dest) == dest
        assert seen["cmd"][:2] == ["gamescopectl", "screenshot"]
        assert seen["cmd"][2].startswith("/tmp/decky-llm-")
        assert not os.path.exists(seen["cmd"][2]), "moved, not copied"
        assert os.path.getsize(dest) == 104
        assert seen["env"]["GAMESCOPE_WAYLAND_DISPLAY"] == "gamescope-0"

    def test_without_a_gamescope_session_it_says_so(self, tmp_path):
        with pytest.raises(CaptureError, match="No gamescope session"):
            capture_mod._strategy_gamescopectl({}, str(tmp_path / "raw.png"))

    def test_a_failure_keeps_gamescopectls_own_words(self, monkeypatch, tmp_path):
        monkeypatch.setattr(
            capture_mod,
            "_run",
            lambda cmd, env=None, timeout=15.0: subprocess.CompletedProcess(
                cmd, 1, "", "Failed to open GAMESCOPE_WAYLAND_DISPLAY."
            ),
        )
        with pytest.raises(CaptureError) as info:
            capture_mod._strategy_gamescopectl(dict(self.ENV), str(tmp_path / "raw.png"))
        assert "Failed to open GAMESCOPE_WAYLAND_DISPLAY" in info.value.detail

    def test_success_with_no_file_is_an_error(self, monkeypatch, tmp_path):
        monkeypatch.setattr(
            capture_mod,
            "_run",
            lambda cmd, env=None, timeout=15.0: subprocess.CompletedProcess(cmd, 0, "", ""),
        )
        monkeypatch.setattr(capture_mod, "_wait_for_gamescope_output", lambda since, timeout=1.0: None)
        with pytest.raises(CaptureError, match="no screenshot file appeared"):
            capture_mod._strategy_gamescopectl(dict(self.ENV), str(tmp_path / "raw.png"))


class TestPostprocess:
    def test_without_a_converter_the_original_is_used_unchanged(
        self, monkeypatch, tmp_path
    ):
        # A missing ImageMagick/ffmpeg must degrade to "send it full size",
        # never to "fail the capture".
        monkeypatch.setattr(capture_mod, "_converter", lambda: None)
        source = tmp_path / "raw.png"
        source.write_bytes(b"\x89PNG fake")

        result = capture_mod.postprocess(
            str(source), str(tmp_path / "frame"), 1280, "jpeg", 82
        )

        assert result.endswith(".png"), "we cannot re-encode, so the format stands"
        assert os.path.exists(result)
        assert open(result, "rb").read() == b"\x89PNG fake"

    def test_failed_conversion_also_falls_back(self, monkeypatch, tmp_path):
        monkeypatch.setattr(capture_mod, "_converter", lambda: ["magick"])
        monkeypatch.setattr(
            capture_mod,
            "_run",
            lambda *a, **k: type("R", (), {"returncode": 1, "stderr": "boom"})(),
        )
        source = tmp_path / "raw.png"
        source.write_bytes(b"data")

        result = capture_mod.postprocess(
            str(source), str(tmp_path / "frame"), 1280, "jpeg", 82
        )

        assert os.path.exists(result)
        assert result.endswith(".png")

    def test_resize_only_shrinks(self, monkeypatch, tmp_path):
        commands = []

        def fake_run(cmd, **kwargs):
            commands.append(cmd)
            open(cmd[-1], "wb").write(b"converted")
            return type("R", (), {"returncode": 0, "stderr": ""})()

        monkeypatch.setattr(capture_mod, "_converter", lambda: ["magick"])
        monkeypatch.setattr(capture_mod, "_run", fake_run)
        source = tmp_path / "raw.png"
        source.write_bytes(b"data")

        capture_mod.postprocess(str(source), str(tmp_path / "frame"), 1280, "jpeg", 82)

        # The trailing '>' is what stops a 720p capture being upscaled to 1280.
        assert "1280x1280>" in commands[0]
        assert "-quality" in commands[0]


class TestStrategySelection:
    @pytest.fixture(autouse=True)
    def no_postprocessing(self, monkeypatch):
        monkeypatch.setattr(
            capture_mod, "postprocess", lambda src, base, *a, **k: src
        )

    def test_auto_falls_through_to_the_first_strategy_that_works(
        self, monkeypatch, tmp_path
    ):
        attempted = []

        def failing(name):
            def handler(env, dest):
                attempted.append(name)
                raise CaptureError(f"{name} unavailable")

            return handler

        def working(env, dest):
            attempted.append("grim")
            open(dest, "wb").write(b"image")
            return dest

        monkeypatch.setattr(
            capture_mod,
            "STRATEGIES",
            {
                "gamescopectl": failing("gamescopectl"),
                "gamescope-atom": failing("gamescope-atom"),
                "grim": working,
                "spectacle": failing("spectacle"),
                "import": failing("import"),
            },
        )

        shot = capture_mod.capture(str(tmp_path), {"strategy": "auto"})

        assert shot.strategy == "grim"
        assert attempted == ["gamescopectl", "gamescope-atom", "grim"]
        assert "spectacle" not in attempted, "must stop at the first success"

    def test_an_explicit_strategy_is_never_second_guessed(self, monkeypatch, tmp_path):
        attempted = []

        def handler(env, dest):
            attempted.append("grim")
            raise CaptureError("no wayland here")

        monkeypatch.setattr(capture_mod, "STRATEGIES", {"grim": handler})

        with pytest.raises(CaptureError):
            capture_mod.capture(str(tmp_path), {"strategy": "grim"})

        assert attempted == ["grim"], "a pinned strategy must not fall back"

    def test_total_failure_reports_what_was_tried(self, monkeypatch, tmp_path):
        def handler(env, dest):
            raise CaptureError("nope")

        monkeypatch.setattr(
            capture_mod, "STRATEGIES", {"grim": handler, "import": handler}
        )
        monkeypatch.setattr(capture_mod, "AUTO_ORDER", ("grim", "import"))

        with pytest.raises(CaptureError) as excinfo:
            capture_mod.capture(str(tmp_path), {"strategy": "auto"})

        assert "grim: nope" in excinfo.value.detail
        assert "import: nope" in excinfo.value.detail

    def test_total_failure_keeps_each_tools_own_error(self, monkeypatch, tmp_path):
        def handler(env, dest):
            raise CaptureError("gamescopectl screenshot failed.", detail="Failed to open GAMESCOPE_WAYLAND_DISPLAY.\nmore")

        monkeypatch.setitem(capture_mod.STRATEGIES, "gamescopectl", handler)
        with pytest.raises(CaptureError) as info:
            capture_mod.capture(str(tmp_path), {"strategy": "gamescopectl"})
        assert "Failed to open GAMESCOPE_WAYLAND_DISPLAY." in info.value.detail
        assert "more" not in info.value.detail, "first line only, to stay readable"

    def test_result_carries_usable_metadata(self, monkeypatch, tmp_path):
        def handler(env, dest):
            open(dest, "wb").write(b"0123456789")
            return dest

        monkeypatch.setattr(capture_mod, "STRATEGIES", {"grim": handler})

        shot = capture_mod.capture(str(tmp_path), {"strategy": "grim"})

        assert shot.size_bytes == 10
        assert shot.media_type == "image/png"
        assert os.path.exists(shot.path)
