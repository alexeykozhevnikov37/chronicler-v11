# Tech stack
- Python >=3.11 (`tomllib` used), setuptools build, editable install in `.venv`.
- Runtime deps: pyyaml, anthropic (API key via `ANTHROPIC_API_KEY`), jsonschema, PySide6.
- Dev deps (`.[dev]`): pytest, pytest-xdist, pytest-qt.
- External: git CLI (called only via `gitops.py`).
- Config: `chronicler.toml` in the application folder (parent of `src/`, gitignored) or path in `CHRONICLER_CONFIG`; sections `[app]`, `[models]`, `[effort]`, `[limits]`.
- No linter/formatter/type checker is configured in `pyproject.toml`.
