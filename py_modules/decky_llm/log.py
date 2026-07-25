"""Logger that prefers Decky's logger but degrades to stdlib logging.

Importing `decky` succeeds only inside Decky Loader. Off-device (tests, a REPL)
we fall back to a plain stdlib logger so the same modules stay importable.
"""

from __future__ import annotations

import logging
from typing import Any

_FALLBACK_CONFIGURED = False


def _fallback() -> logging.Logger:
    global _FALLBACK_CONFIGURED
    logger = logging.getLogger("decky-llm")
    if not _FALLBACK_CONFIGURED:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s %(levelname)s [decky-llm] %(message)s",
        )
        _FALLBACK_CONFIGURED = True
    return logger


def get_logger() -> Any:
    try:
        import decky  # type: ignore[import-not-found]

        return decky.logger
    except Exception:
        return _fallback()


logger = get_logger()
