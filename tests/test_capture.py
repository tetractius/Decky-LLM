"""Capture layer.

Screenshotting is inherently environment-specific, so what is tested here is
the part that is *not*: strategy selection, fallback ordering, environment
reconstruction, and graceful behaviour when no image converter exists.
"""

import os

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

    def test_result_carries_usable_metadata(self, monkeypatch, tmp_path):
        def handler(env, dest):
            open(dest, "wb").write(b"0123456789")
            return dest

        monkeypatch.setattr(capture_mod, "STRATEGIES", {"grim": handler})

        shot = capture_mod.capture(str(tmp_path), {"strategy": "grim"})

        assert shot.size_bytes == 10
        assert shot.media_type == "image/png"
        assert os.path.exists(shot.path)
