"""Tests. PLUGINS_VENV: the plugins' venv (make test passes it; tests needing it skip without it)."""

import os
from pathlib import Path

PLUGINS_VENV = Path(os.environ.get('EDITOR_PLUGINS_VENV', Path(__file__).resolve().parent.parent / '.venv-plugins'))
