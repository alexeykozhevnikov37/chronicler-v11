# Task completion
1. Run affected tests: `python -m pytest tests/<file> -q`; run the whole `python -m pytest tests -q` before finishing a larger change; `--real-git` is needed before merging changes to `chronicler/gitops.py` or `tests/fake_repo.py`).
2. If behavior changed, the matching section of `docs/specs/chronicler-v11.md` is edited in the same commit.
3. Check no numeric literal caps were added outside `chronicler/config.py` (`Limits`), and no git calls outside `gitops.py`.
No lint/format/type-check step exists.
