"""Grab the current frame.

There is no single screenshot API that works everywhere this plugin runs. A
Steam Deck in Game Mode, a ROG Ally X on Bazzite in Game Mode, and the same
device in Desktop Mode expose three different compositors. So instead of
betting on one mechanism, `capture()` walks an ordered list of strategies and
returns the first that produces a file.

Strategies, in the order `auto` tries them:

1. ``gamescopectl``    -- gamescope's own control binary (newer builds only).
2. ``gamescope-atom``  -- set the ``GAMESCOPECTRL_REQUEST_SCREENSHOT`` X11 root
                          property on gamescope's embedded X server. gamescope
                          writes ``/tmp/gamescope_<timestamp>.png``.
3. ``grim``            -- wlroots-style Wayland capture (Desktop Mode).
4. ``spectacle``       -- KDE's screenshot tool (Desktop Mode on SteamOS/Bazzite).
5. ``import``          -- ImageMagick against the X11 root window.

Both gamescope paths are version-sensitive: the control binary and the atom
name come from gamescope's source and have moved between releases. That is
exactly why the fallback chain and the "Test capture" button exist -- pin
``capture.strategy`` in settings once you know which one works on your device.
"""

from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

from .errors import CaptureError
from .log import logger

#: X11 root property gamescope watches for screenshot requests.
SCREENSHOT_ATOM = "GAMESCOPECTRL_REQUEST_SCREENSHOT"

#: Directories gamescope has been observed to drop screenshots into.
GAMESCOPE_OUTPUT_DIRS = ("/tmp",)

#: How long to wait for gamescope to actually write the file, in seconds.
GAMESCOPE_WAIT = 4.0

AUTO_ORDER = ("gamescopectl", "gamescope-atom", "grim", "spectacle", "import")

MEDIA_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


@dataclass
class Capture:
    """A screenshot on disk, ready to be encoded into a request."""

    path: str
    media_type: str
    strategy: str
    size_bytes: int
    #: Human-readable notes about what was tried; shown by "Test capture".
    notes: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# process helpers

#: Variables a bundled (PyInstaller) Decky Loader points at its own libraries.
_LIBRARY_VARS = ("LD_LIBRARY_PATH",)


def host_env(base: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """The environment to start *system* programs with.

    Decky Loader ships as a PyInstaller bundle, which points LD_LIBRARY_PATH
    at its own unpacked libraries -- including an older libstdc++. Every
    program the plugin starts inherits that, so a system binary built with a
    newer GCC dies at load time. Seen on a ROG Ally X with Bazzite:
    ``gamescopectl: symbol lookup error: undefined symbol:
    _ZNSt8__format15__do_vformat_to...`` (std::format, GCC 13+).

    PyInstaller keeps the original value in ``<VAR>_ORIG``; restore it when
    present, otherwise drop the bundle's own directories and keep the rest.
    """
    env = dict(os.environ if base is None else base)
    bundle = getattr(sys, "_MEIPASS", None)
    for var in _LIBRARY_VARS:
        original = env.pop(f"{var}_ORIG", None)
        if original is not None:
            if original:
                env[var] = original
            else:
                env.pop(var, None)
            continue
        current = env.get(var)
        if not current:
            continue
        kept = [
            part
            for part in current.split(os.pathsep)
            if part
            and "/_MEI" not in part
            and not (bundle and os.path.abspath(part).startswith(os.path.abspath(bundle)))
        ]
        if kept:
            env[var] = os.pathsep.join(kept)
        else:
            env.pop(var, None)
    return env


def _run(
    cmd: Sequence[str], env: Optional[Dict[str, str]] = None, timeout: float = 15.0
) -> subprocess.CompletedProcess:
    logger.info("decky-llm: running %s", " ".join(cmd))
    return subprocess.run(
        list(cmd),
        # Never let a system program inherit Decky's bundled libraries.
        env=host_env(env),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def have(binary: str) -> bool:
    return shutil.which(binary) is not None


# ---------------------------------------------------------------------------
# session discovery
#
# Decky runs plugin backends outside the graphical session, so DISPLAY /
# WAYLAND_DISPLAY / XAUTHORITY are usually unset. We reconstruct a plausible
# environment from what is on disk rather than guessing fixed values.


#: gamescope's own Wayland sockets are `gamescope-0`, `gamescope-1`, ...;
#: siblings like `gamescope-0-ei` and `gamescope-0.lock` are not.
_GAMESCOPE_SOCKET = re.compile(r"^gamescope-\d+$")


def _runtime_dir() -> Optional[str]:
    existing = os.environ.get("XDG_RUNTIME_DIR")
    if existing and os.path.isdir(existing):
        return existing
    candidate = f"/run/user/{os.getuid()}"
    return candidate if os.path.isdir(candidate) else None


def _gamescope_sockets(runtime_dir: Optional[str]) -> List[str]:
    if not runtime_dir or not os.path.isdir(runtime_dir):
        return []
    try:
        names = os.listdir(runtime_dir)
    except OSError:
        return []
    return sorted(name for name in names if _GAMESCOPE_SOCKET.match(name))


def _find_gamescope_runtime_dir(base: str = "/run/user") -> Optional[str]:
    """The runtime dir that holds a gamescope socket, from any user.

    Normally that is our own (`/run/user/<uid>`). When the backend runs as a
    different user than the gamescope session -- e.g. as root -- gamescope's
    socket lives in the session user's runtime dir instead.
    """
    own = _runtime_dir()
    if _gamescope_sockets(own):
        return own
    for candidate in sorted(glob.glob(os.path.join(base, "*"))):
        if _gamescope_sockets(candidate):
            return candidate
    return None


def _wayland_displays(runtime_dir: Optional[str]) -> List[str]:
    if not runtime_dir:
        return []
    names = [
        os.path.basename(path)
        for path in glob.glob(os.path.join(runtime_dir, "wayland-*"))
        if not path.endswith(".lock")
    ]
    return sorted(names)


def _x_displays() -> List[str]:
    displays = [
        ":" + os.path.basename(path)[1:]
        for path in glob.glob("/tmp/.X11-unix/X*")
        if os.path.basename(path)[1:].isdigit()
    ]
    return sorted(displays, key=lambda d: int(d[1:]))


def session_env(overrides: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """Build the environment screenshot tools need to reach the compositor."""
    env = host_env()
    overrides = overrides or {}

    runtime_dir = _runtime_dir()
    if not _gamescope_sockets(runtime_dir):
        runtime_dir = _find_gamescope_runtime_dir() or runtime_dir
    if runtime_dir:
        env["XDG_RUNTIME_DIR"] = runtime_dir

    # gamescopectl finds gamescope through this, not WAYLAND_DISPLAY. Decky's
    # backend environment does not carry it, and without it gamescopectl
    # fails with "Failed to open GAMESCOPE_WAYLAND_DISPLAY".
    if not env.get("GAMESCOPE_WAYLAND_DISPLAY"):
        sockets = _gamescope_sockets(runtime_dir)
        if sockets:
            env["GAMESCOPE_WAYLAND_DISPLAY"] = sockets[0]

    wayland = overrides.get("wayland_display") or env.get("WAYLAND_DISPLAY")
    if not wayland:
        candidates = _wayland_displays(runtime_dir)
        if candidates:
            wayland = candidates[0]
    if wayland:
        env["WAYLAND_DISPLAY"] = wayland

    display = overrides.get("display") or env.get("DISPLAY")
    if not display:
        candidates = _x_displays()
        if candidates:
            display = candidates[0]
    if display:
        env["DISPLAY"] = display

    if "XAUTHORITY" not in env:
        home = os.path.expanduser("~")
        xauth = os.path.join(home, ".Xauthority")
        if os.path.isfile(xauth):
            env["XAUTHORITY"] = xauth

    return env


def gamescope_display(env: Dict[str, str]) -> Optional[str]:
    """Return the X display that gamescope is driving, if we can find it.

    gamescope hosts its own X server, so the right display is the one whose
    root window carries a ``GAMESCOPECTRL_*`` property.
    """
    if not have("xprop"):
        return None

    preferred = env.get("DISPLAY")
    candidates = _x_displays()
    if preferred and preferred not in candidates:
        candidates.insert(0, preferred)
    elif preferred:
        candidates.remove(preferred)
        candidates.insert(0, preferred)

    for display in candidates:
        probe_env = dict(env)
        probe_env["DISPLAY"] = display
        try:
            result = _run(["xprop", "-root"], env=probe_env, timeout=5)
        except (OSError, subprocess.SubprocessError):
            continue
        if result.returncode == 0 and "GAMESCOPECTRL" in result.stdout:
            return display
    return None


# ---------------------------------------------------------------------------
# file helpers


def _newest_file_since(directories: Sequence[str], patterns: Sequence[str], since: float) -> Optional[str]:
    newest: Optional[str] = None
    newest_mtime = since
    for directory in directories:
        for pattern in patterns:
            for path in glob.glob(os.path.join(directory, pattern)):
                try:
                    mtime = os.path.getmtime(path)
                except OSError:
                    continue
                if mtime >= newest_mtime and os.path.getsize(path) > 0:
                    newest, newest_mtime = path, mtime
    return newest


def _wait_for_gamescope_output(since: float, timeout: float = GAMESCOPE_WAIT) -> Optional[str]:
    """Poll for a freshly written ``gamescope_*.png``.

    gamescope writes asynchronously, so the file appears a beat after the
    request. We also wait for its size to stop changing before claiming it.
    """
    deadline = time.monotonic() + timeout
    patterns = ("gamescope_*.png", "gamescope-*.png")
    while time.monotonic() < deadline:
        path = _newest_file_since(GAMESCOPE_OUTPUT_DIRS, patterns, since)
        if path:
            first = os.path.getsize(path)
            time.sleep(0.15)
            if os.path.getsize(path) == first:
                return path
        time.sleep(0.15)
    return None


# ---------------------------------------------------------------------------
# strategies
#
# Each returns the path of a raw capture, or raises CaptureError. Callers own
# post-processing (downscale / format conversion) and final placement.


def _wait_for_file(path: str, timeout: float = GAMESCOPE_WAIT) -> bool:
    """Wait for `path` to exist and stop growing: gamescope writes it after
    gamescopectl has already returned."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if os.path.exists(path):
            first = os.path.getsize(path)
            time.sleep(0.15)
            if first > 0 and os.path.getsize(path) == first:
                return True
        time.sleep(0.15)
    return False


def _strategy_gamescopectl(env: Dict[str, str], dest: str) -> str:
    if not have("gamescopectl"):
        raise CaptureError("gamescopectl is not installed.")
    if not env.get("GAMESCOPE_WAYLAND_DISPLAY"):
        raise CaptureError(
            "No gamescope session found (no gamescope-N socket in "
            f"{env.get('XDG_RUNTIME_DIR') or '/run/user/*'})."
        )
    # gamescope itself writes the file, so give it a path it can always write
    # to, then move it into place. Without a path, current gamescope (3.17)
    # reports success but writes nothing findable.
    target = f"/tmp/decky-llm-{os.getpid()}-{int(time.time() * 1000)}.png"
    since = time.time() - 1
    result = _run(["gamescopectl", "screenshot", target], env=env)
    if result.returncode != 0:
        raise CaptureError(
            "gamescopectl screenshot failed.",
            detail=(result.stderr or result.stdout or "").strip()[:400],
        )
    if _wait_for_file(target):
        shutil.move(target, dest)
        return dest
    # Older gamescope ignores the path and writes /tmp/gamescope_<time>.png.
    path = _wait_for_gamescope_output(since, timeout=1.0)
    if not path:
        raise CaptureError(
            "gamescopectl ran but no screenshot file appeared.",
            detail=(result.stderr or result.stdout or "").strip()[:400] or None,
        )
    return path


def _strategy_gamescope_atom(env: Dict[str, str], _dest: str) -> str:
    if not have("xprop"):
        raise CaptureError("xprop is not installed (package: xorg-xprop).")
    display = gamescope_display(env)
    if not display:
        raise CaptureError("Could not find a gamescope X display to talk to.")

    atom_env = dict(env)
    atom_env["DISPLAY"] = display
    since = time.time() - 1
    result = _run(
        [
            "xprop",
            "-display",
            display,
            "-root",
            "-f",
            SCREENSHOT_ATOM,
            "32c",
            "-set",
            SCREENSHOT_ATOM,
            "1",
        ],
        env=atom_env,
    )
    if result.returncode != 0:
        raise CaptureError(
            f"Setting the {SCREENSHOT_ATOM} property failed.",
            detail=(result.stderr or "").strip()[:400],
        )
    path = _wait_for_gamescope_output(since)
    if not path:
        raise CaptureError(
            "gamescope accepted the screenshot request but wrote no file. "
            "This gamescope build may use a different property name."
        )
    return path


def _strategy_grim(env: Dict[str, str], dest: str) -> str:
    if not have("grim"):
        raise CaptureError("grim is not installed.")
    if not env.get("WAYLAND_DISPLAY"):
        raise CaptureError("No Wayland display found for grim.")
    result = _run(["grim", dest], env=env)
    if result.returncode != 0 or not os.path.exists(dest):
        raise CaptureError(
            "grim failed.", detail=(result.stderr or "").strip()[:400]
        )
    return dest


def _strategy_spectacle(env: Dict[str, str], dest: str) -> str:
    if not have("spectacle"):
        raise CaptureError("spectacle is not installed.")
    result = _run(["spectacle", "-b", "-n", "-f", "-o", dest], env=env, timeout=25)
    if result.returncode != 0 or not os.path.exists(dest):
        raise CaptureError(
            "spectacle failed.", detail=(result.stderr or "").strip()[:400]
        )
    return dest


def _strategy_import(env: Dict[str, str], dest: str) -> str:
    if not have("import"):
        raise CaptureError("ImageMagick's `import` is not installed.")
    if not env.get("DISPLAY"):
        raise CaptureError("No X display found for import.")
    result = _run(["import", "-window", "root", dest], env=env)
    if result.returncode != 0 or not os.path.exists(dest):
        raise CaptureError(
            "import failed.", detail=(result.stderr or "").strip()[:400]
        )
    return dest


STRATEGIES = {
    "gamescopectl": _strategy_gamescopectl,
    "gamescope-atom": _strategy_gamescope_atom,
    "grim": _strategy_grim,
    "spectacle": _strategy_spectacle,
    "import": _strategy_import,
}


# ---------------------------------------------------------------------------
# post-processing


def _converter() -> Optional[List[str]]:
    """Return the argv prefix of an available image converter, if any."""
    for binary in ("magick", "convert", "ffmpeg"):
        if have(binary):
            return [binary]
    return None


def postprocess(
    source: str, dest_base: str, max_edge: int, fmt: str, quality: int
) -> str:
    """Downscale and re-encode `source`, returning the resulting path.

    Downscaling is about request size and transfer time on a handheld's Wi-Fi,
    not about token cost -- providers price images by dimensions, so a smaller
    image is genuinely cheaper too.

    With no converter installed this is a no-op: the original file is copied to
    its destination untouched. That is a soft degradation, not a failure.
    """
    converter = _converter()
    target_ext = ".jpg" if fmt == "jpeg" else ".png"
    dest = dest_base + target_ext

    if converter is None or (max_edge <= 0 and source.endswith(target_ext)):
        fallback = dest_base + os.path.splitext(source)[1]
        if os.path.abspath(source) != os.path.abspath(fallback):
            shutil.copy2(source, fallback)
        return fallback

    binary = converter[0]
    if binary in ("magick", "convert"):
        cmd = [binary, source]
        if max_edge > 0:
            # The trailing '>' means "only shrink, never enlarge".
            cmd += ["-resize", f"{max_edge}x{max_edge}>"]
        if fmt == "jpeg":
            cmd += ["-quality", str(quality)]
        cmd.append(dest)
    else:  # ffmpeg
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", source]
        if max_edge > 0:
            # -2 keeps the aspect ratio and forces an even dimension.
            cmd += [
                "-vf",
                f"scale='if(gt(iw,ih),min({max_edge},iw),-2)':"
                f"'if(gt(iw,ih),-2,min({max_edge},ih))'",
            ]
        if fmt == "jpeg":
            cmd += ["-q:v", "4"]
        cmd.append(dest)

    result = _run(cmd, timeout=30)
    if result.returncode != 0 or not os.path.exists(dest):
        logger.warning(
            "decky-llm: image conversion failed (%s); sending the original",
            (result.stderr or "").strip()[:200],
        )
        fallback = dest_base + os.path.splitext(source)[1]
        if os.path.abspath(source) != os.path.abspath(fallback):
            shutil.copy2(source, fallback)
        return fallback
    return dest


def media_type_for(path: str) -> str:
    return MEDIA_TYPES.get(os.path.splitext(path)[1].lower(), "image/png")


# ---------------------------------------------------------------------------
# public entry points


def capture(dest_dir: str, config: Optional[Dict] = None) -> Capture:
    """Take a screenshot and return it, post-processed and ready to send."""
    config = config or {}
    strategy = config.get("strategy", "auto")
    max_edge = int(config.get("max_edge", 1280))
    fmt = config.get("format", "jpeg")
    quality = int(config.get("jpeg_quality", 82))

    os.makedirs(dest_dir, exist_ok=True)
    env = session_env(
        {
            "display": config.get("display", ""),
            "wayland_display": config.get("wayland_display", ""),
        }
    )

    order = AUTO_ORDER if strategy == "auto" else (strategy,)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    raw_base = os.path.join(dest_dir, f"raw-{stamp}")
    notes: List[str] = []

    for name in order:
        handler = STRATEGIES.get(name)
        if handler is None:
            notes.append(f"{name}: unknown strategy")
            continue
        try:
            raw_path = handler(env, raw_base + ".png")
        except CaptureError as exc:
            # Keep the tool's own words: "failed." alone is not actionable.
            reason = exc.message
            if exc.detail:
                reason += f" ({exc.detail.splitlines()[0][:160]})"
            notes.append(f"{name}: {reason}")
            continue
        except (OSError, subprocess.SubprocessError) as exc:
            notes.append(f"{name}: {exc}")
            continue

        final = postprocess(
            raw_path, os.path.join(dest_dir, f"frame-{stamp}"), max_edge, fmt, quality
        )
        if os.path.abspath(raw_path) != os.path.abspath(final):
            try:
                os.unlink(raw_path)
            except OSError:
                pass

        notes.append(f"{name}: ok")
        return Capture(
            path=final,
            media_type=media_type_for(final),
            strategy=name,
            size_bytes=os.path.getsize(final),
            notes=notes,
        )

    raise CaptureError(
        "Could not take a screenshot with any available method. "
        "Open Settings -> Capture and run Test capture for details.",
        detail="; ".join(notes),
    )


def diagnostics(config: Optional[Dict] = None) -> Dict:
    """Report what the capture layer can see. Backs the "Test capture" button."""
    config = config or {}
    env = session_env(
        {
            "display": config.get("display", ""),
            "wayland_display": config.get("wayland_display", ""),
        }
    )
    return {
        "display": env.get("DISPLAY"),
        "wayland_display": env.get("WAYLAND_DISPLAY"),
        "xdg_runtime_dir": env.get("XDG_RUNTIME_DIR"),
        "gamescope_wayland_display": env.get("GAMESCOPE_WAYLAND_DISPLAY"),
        "x_displays": _x_displays(),
        "gamescope_display": gamescope_display(env),
        "binaries": {
            name: have(name)
            for name in (
                "gamescopectl",
                "xprop",
                "grim",
                "spectacle",
                "import",
                "magick",
                "convert",
                "ffmpeg",
            )
        },
        "converter": (_converter() or ["none"])[0],
    }
