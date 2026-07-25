"""Make `py_modules/` importable so the backend can be tested off-device.

Decky Loader puts `<plugin>/py_modules` on `sys.path` at runtime. Tests do the
same thing here, which is what lets the whole backend be exercised on a normal
desktop with no Steam Deck and no `decky` module present.
"""

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY_MODULES = os.path.join(ROOT, "py_modules")

if PY_MODULES not in sys.path:
    sys.path.insert(0, PY_MODULES)


@pytest.fixture
def settings_dir(tmp_path):
    directory = tmp_path / "settings"
    directory.mkdir()
    return str(directory)


@pytest.fixture
def settings(settings_dir):
    from decky_llm.settings import Settings

    instance = Settings(settings_dir)
    instance.load()
    return instance
