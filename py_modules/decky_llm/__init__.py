"""Decky LLM backend package.

Everything in this package is deliberately free of hard dependencies on the
`decky` module and on any third-party library, for two reasons:

1.  Decky plugins run on the Decky Loader's own Python interpreter. There is no
    virtualenv and no pip install step, so only the standard library is
    guaranteed to be available. Provider calls therefore use `urllib.request`
    rather than the `anthropic` / `openai` SDKs.
2.  Keeping `decky` out of the import path means these modules can be imported
    and unit-tested on a normal desktop with plain `pytest`.

`main.py` at the plugin root is the only file that talks to `decky` directly.
"""

__version__ = "0.1.0"
