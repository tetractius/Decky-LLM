"""Minimal JSON-over-HTTPS client built on the standard library.

Decky plugin backends run on the Decky Loader's Python with no virtualenv and
no install step, so the official `anthropic` / `openai` SDKs are not available
unless they are vendored into the plugin ZIP -- which would drag in httpx and
pydantic for a few hundred KB of actual work. Since this plugin also has to
speak to OpenAI and Ollama, one small shared transport is the simpler shape.

See docs/ARCHITECTURE.md for the trade-off and how to switch to the SDKs.
"""

from __future__ import annotations

import json
import os
import ssl
import urllib.error
import urllib.request
from typing import Any, Dict, Optional, Sequence, Tuple

from .errors import ProviderError
from .log import logger

USER_AGENT = "decky-llm/0.1 (+https://github.com/tetractius/Decky-LLM)"

#: Statuses worth retrying: rate limits, transient server faults, overload.
RETRYABLE_STATUSES = {408, 409, 429, 500, 502, 503, 504, 529}


#: Where Linux distributions keep the system's trusted root certificates.
CA_BUNDLE_CANDIDATES: Tuple[str, ...] = (
    "/etc/pki/tls/certs/ca-bundle.crt",  # Fedora, Bazzite, RHEL
    "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem",  # Fedora, newer layout
    "/etc/ssl/certs/ca-certificates.crt",  # Debian, Ubuntu, Arch, SteamOS
    "/etc/ssl/ca-bundle.pem",  # openSUSE
    "/etc/ssl/cert.pem",  # Alpine and others
)

_DEFAULT_CONTEXT: Optional[ssl.SSLContext] = None


def default_context(candidates: Sequence[str] = CA_BUNDLE_CANDIDATES) -> ssl.SSLContext:
    """A TLS context that trusts the system's root certificates.

    Decky Loader runs plugins on its own bundled Python, whose OpenSSL looks
    for certificates where the bundle was *built*. On a distro that keeps them
    elsewhere it finds none, and every HTTPS request fails with
    CERTIFICATE_VERIFY_FAILED -- seen on a ROG Ally X with Bazzite (Fedora
    layout: /etc/pki/tls/certs/ca-bundle.crt). When the default store comes
    up empty, load the first system bundle that exists, honouring
    SSL_CERT_FILE first. Adding the system's own roots never weakens
    verification.
    """
    context = ssl.create_default_context()
    if context.cert_store_stats().get("x509_ca", 0) > 0:
        return context
    for path in [os.environ.get("SSL_CERT_FILE") or "", *candidates]:
        if not path or not os.path.isfile(path):
            continue
        try:
            context.load_verify_locations(cafile=path)
        except (ssl.SSLError, OSError) as exc:
            logger.warning("decky-llm: could not load CA bundle %s: %s", path, exc)
            continue
        logger.info("decky-llm: using system CA bundle %s", path)
        break
    return context


def _shared_context() -> ssl.SSLContext:
    global _DEFAULT_CONTEXT
    if _DEFAULT_CONTEXT is None:
        _DEFAULT_CONTEXT = default_context()
    return _DEFAULT_CONTEXT


def post_json(
    url: str,
    payload: Dict[str, Any],
    headers: Dict[str, str],
    timeout: float = 90.0,
    context: Optional[ssl.SSLContext] = None,
) -> Tuple[int, Any]:
    """POST `payload` as JSON and return `(status, parsed_body)`.

    Non-2xx responses are returned rather than raised so the caller can map the
    provider's own error shape into a useful message. Only transport failures
    raise, since there is no body to interpret.
    """
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=body, method="POST")
    request.add_header("content-type", "application/json")
    request.add_header("accept", "application/json")
    request.add_header("user-agent", USER_AGENT)
    for key, value in headers.items():
        request.add_header(key, value)

    try:
        with urllib.request.urlopen(
            request, timeout=timeout, context=context or _shared_context()
        ) as response:
            return response.status, _decode(response.read())
    except urllib.error.HTTPError as exc:
        # HTTPError is itself a response object; the body holds the API's error.
        try:
            raw = exc.read()
        except Exception:  # pragma: no cover - depends on socket state
            raw = b""
        return exc.code, _decode(raw)
    except urllib.error.URLError as exc:
        raise ProviderError(
            f"Could not reach {_host(url)}.",
            detail=str(exc.reason),
            retryable=True,
        ) from exc
    except TimeoutError as exc:
        raise ProviderError(
            f"{_host(url)} did not respond in time.",
            detail=str(exc),
            retryable=True,
        ) from exc
    except OSError as exc:
        raise ProviderError(
            f"Network error talking to {_host(url)}.",
            detail=str(exc),
            retryable=True,
        ) from exc


def _decode(raw: bytes) -> Any:
    if not raw:
        return {}
    try:
        return json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {"_raw": raw.decode("utf-8", errors="replace")[:2000]}


def _host(url: str) -> str:
    try:
        from urllib.parse import urlparse

        return urlparse(url).netloc or url
    except Exception:  # pragma: no cover
        return url


def join_url(base: str, path: str) -> str:
    """Join a configured base URL with an API path, tolerating trailing slashes."""
    return base.rstrip("/") + "/" + path.lstrip("/")
