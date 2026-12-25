"""Decky Loader entry point for Decky LLM.

This file is the only place that imports `decky`. It is a thin adapter: it
resolves Decky's directories, wires them into the backend package under
`py_modules/decky_llm/`, and wraps every callable in a uniform result envelope
so the frontend gets a readable error instead of an opaque RPC failure.
"""

from __future__ import annotations

import asyncio
import functools
import os
import shutil
import sys
from typing import Any, Callable, Dict

import decky

# Decky puts <plugin>/py_modules on sys.path for us, but be explicit so the
# plugin still imports when run outside the loader (e.g. a quick REPL check).
_PY_MODULES = os.path.join(os.path.dirname(os.path.realpath(__file__)), "py_modules")
if _PY_MODULES not in sys.path:
    sys.path.insert(0, _PY_MODULES)

from decky_llm import capture as capture_mod  # noqa: E402
from decky_llm import claude_code  # noqa: E402
from decky_llm import local_llm  # noqa: E402
from decky_llm.chat import ChatSession  # noqa: E402
from decky_llm.errors import DeckyLLMError  # noqa: E402
from decky_llm.http import join_url, post_json  # noqa: E402
from decky_llm.providers import build_provider  # noqa: E402
from decky_llm.settings import Settings  # noqa: E402


def _fallback_dir(*parts: str) -> str:
    return os.path.join(os.path.expanduser("~"), ".local", "share", "decky-llm", *parts)


def _settings_dir() -> str:
    return getattr(decky, "DECKY_PLUGIN_SETTINGS_DIR", None) or _fallback_dir("settings")


def _runtime_dir() -> str:
    return getattr(decky, "DECKY_PLUGIN_RUNTIME_DIR", None) or _fallback_dir("runtime")


def result(func: Callable) -> Callable:
    """Wrap a plugin method so it always resolves to a result envelope.

    Decky's RPC turns a raised exception into a generic failure with no message,
    which is useless in a UI. Returning ``{"ok": False, "error": {...}}`` lets
    the frontend show the user what actually went wrong.
    """

    @functools.wraps(func)
    async def wrapper(*args: Any, **kwargs: Any) -> Dict[str, Any]:
        try:
            data = await func(*args, **kwargs)
            return {"ok": True, "data": data}
        except DeckyLLMError as exc:
            decky.logger.warning("decky-llm: %s (%s)", exc.message, exc.detail)
            return {"ok": False, "error": exc.to_dict()}
        except Exception as exc:  # noqa: BLE001 - last line of defence
            decky.logger.exception("decky-llm: unhandled error in %s", func.__name__)
            return {
                "ok": False,
                "error": {
                    "code": "internal",
                    "message": "Something went wrong inside the plugin.",
                    "detail": f"{type(exc).__name__}: {exc}",
                },
            }

    return wrapper


async def off_thread(func: Callable, *args: Any) -> Any:
    """Run blocking work on a worker thread.

    The backend uses blocking `urllib` and `subprocess` calls. Decky runs every
    plugin on one shared event loop, so calling those directly from an `async
    def` would stall the loader -- and every other installed plugin -- for the
    length of the request. A question can take tens of seconds, so this matters.
    """
    return await asyncio.to_thread(func, *args)


class Plugin:
    # -- lifecycle ------------------------------------------------------

    async def _main(self) -> None:
        self.settings = Settings(_settings_dir())
        self.settings.load()
        # Persist immediately so a fresh install lands a well-formed file with
        # the right permissions rather than creating it on first write.
        self.settings.save()

        self.runtime_dir = _runtime_dir()
        os.makedirs(self.runtime_dir, exist_ok=True)
        self.chat = ChatSession(self.settings, self.runtime_dir)
        # Models for the on-device provider are cached next to captures, so
        # uninstalling removes them too.
        home = getattr(decky, "DECKY_USER_HOME", None) or os.path.expanduser("~")
        local_llm.configure(os.path.join(self.runtime_dir, "models"), home=home)
        claude_code.configure(home)

        decky.logger.info("decky-llm: ready (provider=%s)", self.settings.data["provider"])

    async def _unload(self) -> None:
        decky.logger.info("decky-llm: unloading")

    async def _uninstall(self) -> None:
        """Stop the on-device model and remove captures and downloaded models.
        Settings are left for Decky to clean up."""
        try:
            try:
                await off_thread(local_llm.manager().stop)
            except Exception:  # noqa: BLE001 - best effort; podman may be gone
                pass
            shutil.rmtree(_runtime_dir(), ignore_errors=True)
        finally:
            decky.logger.info("decky-llm: uninstalled")

    # -- settings -------------------------------------------------------

    @result
    async def get_settings(self) -> Dict[str, Any]:
        return self.settings.public()

    @result
    async def update_settings(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        return self.settings.update(patch)

    @result
    async def reset_settings(self) -> Dict[str, Any]:
        return self.settings.reset()

    # -- capture --------------------------------------------------------

    @result
    async def take_screenshot(self) -> Dict[str, Any]:
        return await off_thread(self.chat.take_screenshot)

    @result
    async def capture_diagnostics(self) -> Dict[str, Any]:
        return await off_thread(
            capture_mod.diagnostics, self.settings.data.get("capture", {})
        )

    # -- chat -----------------------------------------------------------

    @result
    async def ask(
        self,
        question: str,
        tier: str | None = None,
        game: Dict[str, Any] | None = None,
        lookup: bool | None = None,
    ) -> Dict[str, Any]:
        return await off_thread(self.chat.ask, question, tier, game, lookup)

    @result
    async def capture_and_ask(
        self,
        question: str,
        tier: str | None = None,
        game: Dict[str, Any] | None = None,
        lookup: bool | None = None,
    ) -> Dict[str, Any]:
        return await off_thread(self.chat.capture_and_ask, question, tier, game, lookup)

    @result
    async def claude_code_install(self) -> Dict[str, Any]:
        return claude_code.install()

    @result
    async def claude_code_login(self) -> Dict[str, Any]:
        return await off_thread(
            claude_code.login_start, self.settings.data.get("claudecode", {}).get("path", "")
        )

    @result
    async def claude_code_login_cancel(self) -> Dict[str, Any]:
        claude_code.login_cancel()
        return {"running": False}

    @result
    async def claude_code_status(self) -> Dict[str, Any]:
        return await off_thread(
            claude_code.status, self.settings.data.get("claudecode", {}).get("path", "")
        )

    @result
    async def get_history(self) -> Dict[str, Any]:
        return {
            "history": self.chat.history(),
            "hasScreenshot": self.chat.screenshot_path is not None,
            "pending": self.chat.pending,
        }

    @result
    async def reset_chat(self) -> Dict[str, Any]:
        self.chat.reset()
        return {"history": []}

    # -- provider helpers -----------------------------------------------

    @result
    async def test_provider(self, tier: str | None = None) -> Dict[str, Any]:
        """Send a tiny text-only request to prove the key and model work.

        Tests one model level -- the typed-question level unless `tier` says
        otherwise.
        """
        data = self.settings.data
        provider = build_provider(
            self.settings.provider_config(tier=tier),
            timeout=float(data.get("request_timeout", 90)),
        )
        reply = await off_thread(
            provider.complete,
            "Reply with exactly: ok",
            [{"role": "user", "text": "Say ok.", "image": None}],
        )
        return {"provider": reply.provider, "model": reply.model, "reply": reply.text}

    # -- on-device model -------------------------------------------------

    @result
    async def local_status(self) -> Dict[str, Any]:
        local = self.settings.data["local"]
        status = await off_thread(
            local_llm.manager().status, local["model"], local["port"]
        )
        return {**status, "catalog": local_llm.catalog_public()}

    @result
    async def local_start(self) -> Dict[str, Any]:
        local = self.settings.data["local"]
        local_llm.manager().start(
            local["model"], local["port"], local["image"], local["context"]
        )
        return await self.local_status.__wrapped__(self)

    @result
    async def local_stop(self) -> Dict[str, Any]:
        await off_thread(local_llm.manager().stop)
        return await self.local_status.__wrapped__(self)

    @result
    async def list_ollama_models(self) -> Dict[str, Any]:
        """Ask the configured Ollama server which models it has pulled."""
        base_url = self.settings.data.get("ollama", {}).get("base_url", "")
        if not base_url:
            return {"models": []}
        # /api/tags is a GET, but Ollama accepts a POST with an empty body and
        # this keeps us on the one transport helper.
        status, body = await off_thread(
            functools.partial(post_json, join_url(base_url, "/api/tags"), {}, {}, timeout=10)
        )
        if status >= 400 or not isinstance(body, dict):
            return {"models": []}
        return {
            "models": sorted(
                model.get("name", "")
                for model in body.get("models", [])
                if isinstance(model, dict) and model.get("name")
            )
        }
