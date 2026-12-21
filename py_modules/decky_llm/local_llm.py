"""Run a vision model on the handheld itself, in a llama.cpp container.

The "On this device" provider asks this module for a ready llama-server on
127.0.0.1. Everything here is about getting there without the user touching a
terminal:

* the container runtime is rootless **podman**, which Bazzite and recent SteamOS
  ship with;
* the image is llama.cpp's Vulkan server build, so the AMD iGPU does the work;
* `-hf <repo>` makes llama-server download the model *and* its vision
  projector on first start, into a cache folder that survives restarts;
* the server is published on 127.0.0.1 only -- nothing else on the network can
  reach it.

A first start can take many minutes (image pull, then a multi-GB download), so
`start()` never blocks: it kicks off a background thread and `status()` reports
the phase -- pulling, downloading (with bytes so far), loading, ready -- for the
Settings panel to poll. `ensure_ready()` is what a question calls: it starts
the server if needed, waits through a short load, and otherwise explains what
is still happening instead of hanging.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence

from .capture import host_env
from .errors import ConfigError
from .log import logger

CONTAINER_NAME = "decky-llm-local"
DEFAULT_IMAGE = "ghcr.io/ggml-org/llama.cpp:server-vulkan"
MODEL_LABEL = "decky-llm.model"
CONTAINER_PORT = 8080
CACHE_MOUNT = "/models"


@dataclass(frozen=True)
class LocalModel:
    id: str
    label: str
    repo: str
    #: Approximate download, model plus vision projector, for progress display.
    approx_gb: float
    notes: str
    recommended: bool = False


#: Vision models that fit next to a running game on a 24 GB handheld like the
#: ROG Ally X (Steam Deck: 16 GB, so stick to the smaller ones). All download
#: their vision projector automatically through `-hf`. Sizes are approximate.
CATALOG: List[LocalModel] = [
    LocalModel(
        id="gemma-4-e4b",
        label="Gemma 4 E4B",
        repo="ggml-org/gemma-4-E4B-it-GGUF",
        approx_gb=4.5,
        notes="Best all-rounder for a handheld: built for on-device use.",
        recommended=True,
    ),
    LocalModel(
        id="gemma-4-e2b",
        label="Gemma 4 E2B",
        repo="ggml-org/gemma-4-E2B-it-GGUF",
        approx_gb=3.0,
        notes="Lightest and fastest; rougher answers. Good on a Steam Deck.",
    ),
    LocalModel(
        id="gemma-3-4b",
        label="Gemma 3 4B",
        repo="ggml-org/gemma-3-4b-it-GGUF",
        approx_gb=3.4,
        notes="llama.cpp's own reference vision model; very well tested.",
    ),
    LocalModel(
        id="qwen2.5-vl-3b",
        label="Qwen2.5-VL 3B",
        repo="ggml-org/Qwen2.5-VL-3B-Instruct-GGUF",
        approx_gb=3.2,
        notes="Strong at reading on-screen text and menus.",
    ),
    LocalModel(
        id="qwen2.5-vl-7b",
        label="Qwen2.5-VL 7B",
        repo="ggml-org/Qwen2.5-VL-7B-Instruct-GGUF",
        approx_gb=6.1,
        notes="Smartest here, but slower and uses the most memory while gaming.",
    ),
]

DEFAULT_MODEL = next(model.id for model in CATALOG if model.recommended)


def find_model(model_id: str) -> LocalModel:
    for model in CATALOG:
        if model.id == model_id:
            return model
    raise ConfigError(
        f"Unknown local model {model_id!r}. Pick one in Settings.",
    )


def catalog_public() -> List[Dict[str, Any]]:
    return [
        {
            "id": m.id,
            "label": m.label,
            "approxGb": m.approx_gb,
            "notes": m.notes,
            "recommended": m.recommended,
        }
        for m in CATALOG
    ]


# ---------------------------------------------------------------------------
# environment


def podman_env(home: Optional[str] = None) -> Dict[str, str]:
    """Rootless podman needs HOME and XDG_RUNTIME_DIR, which Decky's backend
    environment may not carry."""
    env = host_env()
    if home:
        env["HOME"] = home
    runtime = env.get("XDG_RUNTIME_DIR")
    if not runtime or not os.path.isdir(runtime):
        candidate = f"/run/user/{os.getuid()}"
        if os.path.isdir(candidate):
            env["XDG_RUNTIME_DIR"] = candidate
    return env


def _default_run(cmd: Sequence[str], env: Dict[str, str], timeout: float) -> subprocess.CompletedProcess:
    logger.info("decky-llm: running %s", " ".join(cmd))
    return subprocess.run(
        list(cmd), env=host_env(env), capture_output=True, text=True, timeout=timeout, check=False
    )


def _default_health(url: str, timeout: float = 2.0) -> Optional[int]:
    """HTTP status of llama-server's /health, or None if nothing listens."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code  # 503 while the model loads
    except (urllib.error.URLError, OSError, TimeoutError):
        return None


#: Suffixes llama.cpp / Hugging Face downloads use while a file is incomplete.
PARTIAL_SUFFIXES = (".downloadinprogress", ".incomplete", ".part", ".tmp")


def model_files(cache_dir: str, model: "LocalModel") -> Dict[str, Any]:
    """What of `model` is in the cache: bytes so far, and whether complete.

    Matches on the repo name, which appears in the cache path under both
    naming schemes llama.cpp has used (`ggml-org_<repo>_<file>.gguf` and the
    Hugging Face `models--ggml-org--<repo>/...` layout).
    """
    fragment = model.repo.split("/", 1)[-1].lower()
    total, ggufs, partial = 0, 0, False
    if os.path.isdir(cache_dir):
        for root, _dirs, files in os.walk(cache_dir):
            for name in files:
                path = os.path.join(root, name)
                if fragment not in os.path.relpath(path, cache_dir).lower():
                    continue
                try:
                    total += os.path.getsize(path)
                except OSError:
                    continue
                lowered = name.lower()
                if lowered.endswith(PARTIAL_SUFFIXES):
                    partial = True
                elif lowered.endswith(".gguf"):
                    ggufs += 1
    # A vision model is two files: the weights and the projector.
    return {"bytes": total, "complete": ggufs >= 2 and not partial}


# ---------------------------------------------------------------------------
# manager


class LocalLLM:
    """Owns the one llama-server container this plugin runs."""

    def __init__(
        self,
        cache_dir: str,
        *,
        home: Optional[str] = None,
        run: Callable[..., subprocess.CompletedProcess] = _default_run,
        health: Callable[[str], Optional[int]] = _default_health,
        which: Callable[[str], Optional[str]] = shutil.which,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.cache_dir = cache_dir
        self.home = home
        self._run = run
        self._health = health
        self._which = which
        self._sleep = sleep
        self._lock = threading.Lock()
        self._worker: Optional[threading.Thread] = None
        #: What the background worker is doing, or the last error it hit.
        self._activity: Optional[str] = None
        self._error: Optional[str] = None

    # -- helpers ---------------------------------------------------------

    @property
    def runtime(self) -> Optional[str]:
        return self._which("podman")

    def _podman(self, *args: str, timeout: float = 30.0) -> subprocess.CompletedProcess:
        runtime = self.runtime
        if not runtime:
            raise ConfigError(
                "Running a model on this device needs podman, which was not found.",
                detail="Bazzite and SteamOS 3.5+ include podman.",
            )
        return self._run([runtime, *args], env=podman_env(self.home), timeout=timeout)

    def run_command(self, model: LocalModel, image: str, port: int, context: int) -> List[str]:
        """The `podman run` arguments, minus the binary. Pure, for testing."""
        return [
            "run",
            "--detach",
            "--replace",
            "--name", CONTAINER_NAME,
            "--label", f"{MODEL_LABEL}={model.id}",
            # The iGPU, for Vulkan. keep-groups keeps the user's video/render
            # groups inside a rootless container; label=disable lets SELinux
            # (Bazzite) allow both the device and the cache mount.
            "--device", "/dev/dri",
            "--group-add", "keep-groups",
            "--security-opt", "label=disable",
            # Loopback only: the model is for this handheld, not the network.
            "--publish", f"127.0.0.1:{port}:{CONTAINER_PORT}",
            "--env", f"LLAMA_CACHE={CACHE_MOUNT}",
            "--volume", f"{self.cache_dir}:{CACHE_MOUNT}",
            image,
            "-hf", model.repo,
            "--host", "0.0.0.0",
            "--port", str(CONTAINER_PORT),
            "--n-gpu-layers", "99",
            "--ctx-size", str(context),
        ]

    def _inspect(self) -> Optional[Dict[str, str]]:
        """`{"state", "model"}` of our container, or None if it does not exist."""
        if not self.runtime:
            return None
        result = self._podman(
            "inspect", "--format",
            "{{.State.Status}}|{{index .Config.Labels \"" + MODEL_LABEL + "\"}}",
            CONTAINER_NAME,
        )
        if result.returncode != 0:
            return None
        state, _, model = result.stdout.strip().partition("|")
        return {"state": state, "model": model}

    def _logs_tail(self, lines: int = 12) -> str:
        result = self._podman("logs", "--tail", str(lines), CONTAINER_NAME)
        return (result.stdout + result.stderr).strip()[-1500:]

    # -- public API ------------------------------------------------------

    def status(self, model_id: str, port: int) -> Dict[str, Any]:
        """Where the local model is, in one of these phases:

        ``unavailable`` (no podman) · ``stopped`` · ``pulling`` (image) ·
        ``downloading`` (model; with bytes so far) · ``loading`` · ``ready`` ·
        ``error`` (with the reason).
        """
        model = find_model(model_id)
        files = model_files(self.cache_dir, model)
        base = {
            "model": model.id,
            "label": model.label,
            "approxGb": model.approx_gb,
            "downloadedBytes": files["bytes"],
            "cached": files["complete"],
            "detail": None,
        }
        if not self.runtime:
            return {**base, "phase": "unavailable",
                    "detail": "podman was not found. Bazzite and SteamOS 3.5+ include it."}

        with self._lock:
            activity, error = self._activity, self._error
        if activity == "pulling":
            return {**base, "phase": "pulling"}
        if error:
            return {**base, "phase": "error", "detail": error}

        if activity == "starting":
            return {**base, "phase": "starting"}
        info = self._inspect()
        if info is None:
            return {**base, "phase": "stopped"}
        if info["state"] != "running":
            return {**base, "phase": "error",
                    "detail": f"The model container stopped ({info['state']}).\n{self._logs_tail()}"}
        if info["model"] != model.id:
            return {**base, "phase": "stopped",
                    "detail": f"Running a different model ({info['model']}); start to switch."}

        code = self._health(f"http://127.0.0.1:{port}/health")
        if code == 200:
            return {**base, "phase": "ready"}
        if code == 503:
            return {**base, "phase": "loading"}
        # Running but not listening yet: llama-server fetches the model before
        # it opens its port. With the files already cached that is a few
        # seconds of start-up, not a download.
        return {**base, "phase": "starting" if files["complete"] else "downloading"}

    def start(self, model_id: str, port: int, image: str = DEFAULT_IMAGE, context: int = 8192) -> None:
        """Start (or switch to) `model_id` in the background. Returns at once."""
        model = find_model(model_id)
        if not self.runtime:
            raise ConfigError(
                "Running a model on this device needs podman, which was not found.",
                detail="Bazzite and SteamOS 3.5+ include podman.",
            )
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                return
            self._error = None
            self._activity = "starting"
            self._worker = threading.Thread(
                target=self._start_worker, args=(model, port, image, context), daemon=True
            )
            self._worker.start()

    def _start_worker(self, model: LocalModel, port: int, image: str, context: int) -> None:
        try:
            os.makedirs(self.cache_dir, exist_ok=True)
            have_image = self._podman("image", "exists", image).returncode == 0
            if not have_image:
                with self._lock:
                    self._activity = "pulling"
                pulled = self._podman("pull", image, timeout=3600)
                if pulled.returncode != 0:
                    raise RuntimeError(f"Could not download the llama.cpp image.\n{pulled.stderr.strip()[-800:]}")
            with self._lock:
                self._activity = "starting"
            started = self._podman(*self.run_command(model, image, port, context), timeout=120)
            if started.returncode != 0:
                raise RuntimeError(f"Could not start the model container.\n{started.stderr.strip()[-800:]}")
            with self._lock:
                self._activity = None
        except Exception as exc:  # noqa: BLE001 - reported through status()
            logger.warning("decky-llm: local model start failed: %s", exc)
            with self._lock:
                self._activity = None
                self._error = str(exc)

    def stop(self) -> None:
        """Stop and remove the container. Downloaded models stay cached."""
        with self._lock:
            self._error = None
        if self.runtime:
            self._podman("rm", "--force", "--time", "5", CONTAINER_NAME, timeout=60)

    def ensure_ready(
        self,
        model_id: str,
        port: int,
        *,
        image: str = DEFAULT_IMAGE,
        context: int = 8192,
        wait: float = 45.0,
    ) -> None:
        """Make the server answer, or explain why it can't yet.

        Starts it when stopped; waits up to `wait` seconds through a short
        start-up or model load; gives up early -- with progress -- on the long
        first-time downloads rather than holding the question hostage.
        """
        deadline = time.monotonic() + wait
        started = False
        while True:
            status = self.status(model_id, port)
            phase = status["phase"]
            if phase == "ready":
                return
            if phase == "unavailable":
                raise ConfigError(status["detail"])
            if phase == "error":
                raise ConfigError(
                    "The local model could not start. See Settings → On this device.",
                    detail=status["detail"],
                )
            if phase == "stopped" and not started:
                self.start(model_id, port, image, context)
                started = True
            elif phase in ("pulling", "downloading"):
                raise ConfigError(describe_progress(status))
            if time.monotonic() >= deadline:
                raise ConfigError(
                    f"{status['label']} is still starting. Try again in a moment.",
                )
            self._sleep(1.0)


_MANAGER: Optional[LocalLLM] = None


def configure(cache_dir: str, home: Optional[str] = None) -> LocalLLM:
    """Create the process-wide manager. Called once from the plugin's `_main`."""
    global _MANAGER
    _MANAGER = LocalLLM(cache_dir, home=home)
    return _MANAGER


def manager() -> LocalLLM:
    if _MANAGER is None:
        raise ConfigError("The on-device model is not set up yet. Restart Decky.")
    return _MANAGER


def describe_progress(status: Dict[str, Any]) -> str:
    """A one-line, user-facing account of a long first start."""
    label = status["label"]
    if status["phase"] == "pulling":
        return (
            "Setting up the local model for the first time: downloading "
            "llama.cpp. This takes a few minutes; Settings shows progress."
        )
    done = status.get("downloadedBytes", 0) / 1e9
    return (
        f"Downloading {label}: {done:.1f} of about {status['approxGb']:.1f} GB. "
        "Ask again when it's done; Settings shows progress."
    )

