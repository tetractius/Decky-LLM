"""Claude Code on this device, signed in with the player's own subscription.

The "Claude Code (your subscription)" provider runs the `claude` CLI in print
mode for each question, instead of calling the Anthropic API with a key:

    claude -p --output-format json --model haiku \
      --tools Read,WebSearch,WebFetch --allowedTools Read,WebSearch,WebFetch \
      --disallowedTools 'mcp__*' --permission-mode dontAsk ...

* The screenshot is a file; Claude Code opens it with its Read tool.
* Only Read, WebSearch and WebFetch exist for it. `--tools` does not cover the
  claude.ai connectors (Gmail, Drive, ...), so `mcp__*` is disallowed too: a
  game overlay has no business sending mail.
* ANTHROPIC_API_KEY / ANTHROPIC_AUTH_TOKEN are removed from its environment:
  in print mode either would win over the subscription login.
* Follow-ups resume the same Claude Code session (`--resume <id>`), so they
  keep the screenshot and whatever it already looked up.
* The plugin never reads, stores or passes on the Claude login. Signing in
  happens once, in Anthropic's own flow (`claude auth login`).

Verified by hand on a ROG Ally X (Bazzite) with a Max login: WebSearch and
WebFetch are available in print mode, and Haiku answered a screenshot question
with two searches and a page read in ~22 s.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from typing import Any, Dict, List, Optional

from .capture import host_env
from .errors import ConfigError, ProviderError
from .log import logger
from .providers import Provider, Reply, guide_domains

#: Where the installers put `claude`, for when Decky's PATH lacks ~/.local/bin.
SEARCH_PATHS = (
    "~/.local/bin/claude",
    "~/.claude/local/claude",
    "/usr/local/bin/claude",
    "/usr/bin/claude",
    "/home/linuxbrew/.linuxbrew/bin/claude",
)

INSTALL_HINT = (
    "Install it in Desktop Mode with `curl -fsSL https://claude.ai/install.sh | bash`, "
    "then sign in with `claude auth login`."
)
LOGIN_HINT = "Sign in again in a terminal with `claude auth login`, then retry."

#: Words in an error that mean the Claude login is missing or expired.
LOGIN_MARKERS = ("login", "log in", "logged in", "sign in", "signed in", "oauth", "time limit")

#: Added to the system prompt: answers are read on a small screen.
SCREEN_NOTE = (
    "You are answering inside a game overlay on a handheld. Keep the answer "
    "short -- a few sentences or a few bullets -- with no headings."
)

_HOME: Optional[str] = None


def configure(home: Optional[str]) -> None:
    """Remember the player's home directory. Called from the plugin's _main."""
    global _HOME
    _HOME = home


def _home() -> str:
    return _HOME or os.path.expanduser("~")


def find_claude(configured: str = "") -> Optional[str]:
    """The `claude` binary: the configured path, then PATH, then the usual
    install locations."""
    if configured:
        path = os.path.expanduser(configured)
        return path if os.path.isfile(path) and os.access(path, os.X_OK) else None
    found = shutil.which("claude")
    if found:
        return found
    for candidate in SEARCH_PATHS:
        path = candidate.replace("~", _home(), 1)
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def claude_env() -> Dict[str, str]:
    """Environment for `claude`: the system's libraries (not Decky's), the
    player's HOME, and no API credentials that would override the login."""
    env = host_env()
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        env.pop(var, None)
    env["HOME"] = _home()
    local_bin = os.path.join(_home(), ".local", "bin")
    if local_bin not in env.get("PATH", "").split(os.pathsep):
        env["PATH"] = os.pathsep.join(p for p in (local_bin, env.get("PATH", "")) if p)
    return env


def _workdir(preferred: Optional[str] = None) -> str:
    """A directory that exists to run `claude` in."""
    for candidate in (preferred, _home()):
        if candidate and os.path.isdir(candidate):
            return candidate
    import tempfile

    return tempfile.gettempdir()


def _run(cmd: List[str], prompt: Optional[str], cwd: str, timeout: float) -> subprocess.CompletedProcess:
    logger.info("decky-llm: running %s", " ".join(cmd[:3]) + " ...")
    return subprocess.run(
        cmd,
        input=prompt,
        capture_output=True,
        text=True,
        timeout=timeout,
        cwd=cwd,
        env=claude_env(),
        check=False,
    )


def status(configured: str = "") -> Dict[str, Any]:
    """Is Claude Code installed and signed in? Backs "Check Claude Code"."""
    path = find_claude(configured)
    if not path:
        return {"installed": False, "path": None, "version": "", "auth": "", "detail": INSTALL_HINT}
    try:
        version = _run([path, "--version"], None, _workdir(), 20).stdout.strip()
        auth = _run([path, "auth", "status", "--text"], None, _workdir(), 20)
        auth_text = (auth.stdout or auth.stderr).strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return {"installed": True, "path": path, "version": "", "auth": "", "detail": str(exc)}
    return {"installed": True, "path": path, "version": version, "auth": auth_text[:600], "detail": None}


def _parse_output(stdout: str) -> Optional[Dict[str, Any]]:
    text = (stdout or "").strip()
    if not text:
        return None
    for candidate in (text, text.splitlines()[-1]):
        try:
            data = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    return None


def _looks_like_login_problem(message: str) -> bool:
    lowered = message.lower()
    return any(marker in lowered for marker in LOGIN_MARKERS)


class ClaudeCodeProvider(Provider):
    name = "Claude Code"
    model_optional = True

    def __init__(self, config: Dict[str, Any], timeout: float = 90.0) -> None:
        super().__init__(config, timeout=max(timeout, float(config.get("timeout", 180))))

    # -- building -------------------------------------------------------

    def tools(self) -> Dict[str, str]:
        guides = self.config.get("guides") or {}
        if not guides.get("enabled"):
            return {"tools": "Read", "allowed": "Read"}
        allowed = "Read,WebSearch,WebFetch"
        if guides.get("only_these_sites"):
            # Claude Code's permission rules can pin page reads to sites; with
            # dontAsk, a read anywhere else is refused.
            sites = ",".join(f"WebFetch(domain:{d})" for d in guide_domains(self.config))
            allowed = f"Read,WebSearch,{sites}"
        return {"tools": "Read,WebSearch,WebFetch", "allowed": allowed}

    @staticmethod
    def _turn_prompt(message: Dict[str, Any]) -> str:
        text = message.get("text", "")
        path = message.get("image_path")
        if path:
            text = (
                f"Screenshot of the player's current frame: {path}\n"
                "Open it with the Read tool before answering.\n\n" + text
            )
        return text

    def prompt(self, messages: List[Dict[str, Any]], resume: Optional[str]) -> str:
        """With a session to resume, only the new question; otherwise the
        earlier turns as a short transcript, then the question."""
        latest = self._turn_prompt(messages[-1])
        if resume or len(messages) == 1:
            return latest
        lines = ["Earlier in this conversation:"]
        for message in messages[:-1]:
            speaker = "Player" if message.get("role") == "user" else "You"
            lines.append(f"{speaker}: {self._turn_prompt(message)}")
        return "\n\n".join(["\n".join(lines), "Now:", latest])

    def command(self, binary: str, system: str, messages: List[Dict[str, Any]], resume: Optional[str]) -> List[str]:
        tools = self.tools()
        cmd = [
            binary,
            "-p",
            "--output-format", "json",
            "--model", self.config.get("model") or "haiku",
            "--tools", tools["tools"],
            "--allowedTools", tools["allowed"],
            "--disallowedTools", "mcp__*",
            "--permission-mode", "dontAsk",
            "--max-turns", str(int(self.config.get("max_turns", 8))),
            "--append-system-prompt", "\n\n".join(p for p in (system, SCREEN_NOTE) if p),
        ]
        for directory in sorted({os.path.dirname(m["image_path"]) for m in messages if m.get("image_path")}):
            cmd += ["--add-dir", directory]
        if resume:
            cmd += ["--resume", resume]
        return cmd

    # -- running --------------------------------------------------------

    def complete(self, system: str, messages: List[Dict[str, Any]]) -> Reply:
        binary = find_claude(self.config.get("path", ""))
        if not binary:
            raise ConfigError("Claude Code is not installed on this device.", detail=INSTALL_HINT)

        resume = self.config.get("resume_session") or None
        try:
            data = self._ask(binary, system, messages, resume)
        except _SessionGone:
            logger.info("decky-llm: Claude Code session %s is gone; starting a new one", resume)
            data = self._ask(binary, system, messages, None)

        usage = data.get("usage") or {}
        return Reply(
            text=(data.get("result") or "").strip(),
            model=f"Claude Code · {self.config.get('model') or 'haiku'}",
            provider=self.name,
            stop_reason=str(data.get("stop_reason") or data.get("subtype") or ""),
            usage={
                "input_tokens": sum(
                    int(usage.get(k) or 0)
                    for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
                ),
                "output_tokens": int(usage.get("output_tokens") or 0),
            },
            session_id=str(data.get("session_id") or ""),
        )

    def _ask(self, binary: str, system: str, messages: List[Dict[str, Any]], resume: Optional[str]) -> Dict[str, Any]:
        images = [m["image_path"] for m in messages if m.get("image_path")]
        cwd = _workdir(os.path.dirname(images[-1]) if images else None)
        try:
            proc = _run(
                self.command(binary, system, messages, resume),
                self.prompt(messages, resume),
                cwd,
                self.timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise ProviderError(
                f"Claude Code did not answer within {int(self.timeout)} s.",
                detail="Raise the timeout in Settings, or turn lookups off for quicker answers.",
                retryable=True,
            ) from exc
        except OSError as exc:
            raise ConfigError("Could not start Claude Code.", detail=str(exc)) from exc

        data = _parse_output(proc.stdout)
        if data is None:
            message = (proc.stderr or proc.stdout or "").strip()
            if resume and "session" in message.lower():
                raise _SessionGone()
            if _looks_like_login_problem(message):
                raise ConfigError("Claude Code is not signed in.", detail=LOGIN_HINT)
            raise ProviderError(
                "Claude Code failed.",
                detail=message.splitlines()[0][:400] if message else f"exit code {proc.returncode}",
            )

        if data.get("is_error"):
            message = str(data.get("result") or data.get("subtype") or "unknown error")
            if resume and "no conversation found" in message.lower():
                raise _SessionGone()
            if _looks_like_login_problem(message):
                raise ConfigError("Your Claude login has expired or is missing.", detail=LOGIN_HINT)
            raise ProviderError("Claude Code couldn't answer.", detail=message[:400])
        if not (data.get("result") or "").strip():
            raise ProviderError(
                "Claude Code finished without an answer.",
                detail=f"stop: {data.get('subtype') or data.get('stop_reason')}; "
                "raise max steps in Settings if it ran out.",
            )
        return data


class _SessionGone(Exception):
    """The session to resume no longer exists; start a fresh one."""
