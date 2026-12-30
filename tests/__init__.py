"""Tests. PLUGINS_VENV: the plugins' environment (plugins/.venv, made by uv sync --project plugins; tests needing
it skip without it)."""

import os
from pathlib import Path

PLUGINS_VENV = Path(os.environ.get('EDITOR_PLUGINS_VENV', Path(__file__).resolve().parent.parent / 'plugins' / '.venv'))
