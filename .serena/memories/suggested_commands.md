# Commands (Windows; shell is PowerShell/Git Bash)
- Setup: `python -m venv .venv; .venv\\Scripts\\activate; pip install -e ".[dev]"`
- Run app: `chronicler` or `python -m chronicler` (needs `ANTHROPIC_API_KEY`; PowerShell: `$env:ANTHROPIC_API_KEY="..."`).
- Tests: `python -m pytest tests -q` runs with git faked (FakeRepo). `python -m pytest tests -q --real-git` also runs the tests that use real git; run it before merging changes to `chronicler/gitops.py` or `tests/fake_repo.py`. UI tests run offscreen. Prefer running only the touched test files (`python -m pytest tests/test_x.py -q`) while iterating.
- Git Bash accepts POSIX syntax; PowerShell 5.1 has no `&&`.
