"""The migration environment must import cleanly.

Regression cover for 2026-08-13. Commit 658638 removed the homelab inspector but
left ``import aios.homelab.models`` at the top of alembic/env.py, so every
migration run died before doing anything:

    ModuleNotFoundError: No module named 'aios.homelab'
    [entrypoint] WARNING: Migration failed — database may not be ready yet

The container start-up script logs that as a warning and carries on, so the app
came up healthy and nothing looked wrong for weeks. The next schema change would
have been the one to discover it.

Parsing the file rather than importing it: env.py runs migrations as a side
effect of import, which is not something a test should trigger.

Author: Leif Naess
"""

import ast
import importlib.util
import pathlib

import pytest

ENV_PY = pathlib.Path(__file__).resolve().parents[1] / "alembic" / "env.py"


def _imported_modules() -> list[str]:
    """Every top-level module alembic/env.py imports."""
    tree = ast.parse(ENV_PY.read_text())
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.append(node.module)
    return names


def test_env_py_exists() -> None:
    """Guards the path above against a repo layout change."""
    assert ENV_PY.is_file()


@pytest.mark.parametrize("module", [m for m in _imported_modules() if m.startswith("aios")])
def test_aios_imports_resolve(module: str) -> None:
    """Nothing in env.py points at a module that has been deleted."""
    try:
        found = importlib.util.find_spec(module) is not None
    except ModuleNotFoundError:
        # A missing PARENT package raises rather than returning None.
        found = False
    assert found, (
        f"alembic/env.py imports {module!r}, which does not exist — "
        "migrations will fail at start-up"
    )
